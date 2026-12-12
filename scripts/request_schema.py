"""Bounded checks for literal Python JSON bodies against local OpenAPI schemas."""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import Any

if __package__:
    from . import query_spec as query
else:
    import query_spec as query

Schema = dict[str, Any]
Issue = tuple[int, str]
MESSAGES = {
    "dynamic-body": "Check dynamic JSON against the request schema.",
    "schema-review": "Check unresolved, alternative or unsupported schema constraints.",
    "unknown-field": "Check an undocumented JSON field against the request schema.",
    "missing-field": "A required writable field is missing.",
    "read-only": "Remove a read-only field from the request.",
    "deprecated-field": "Check the replacement for a deprecated field.",
    "body-type": "The JSON value has the wrong type.",
    "body-choice": "The literal value is outside the documented choices.",
    "body-range": "The literal value exceeds a documented size or numeric bound.",
}


class BodyCheck:
    """Follow local refs and conjunctions without expanding an entire model."""

    def __init__(self, spec: Schema, resolve: Callable[[ast.expr], ast.expr]):
        self.spec = spec
        self.resolve = resolve
        self.remaining = 2500

    def _charge(self, depth: int) -> None:
        self.remaining -= 1
        if self.remaining < 0 or depth > 40:
            raise query.QueryError("Request schema traversal limit")

    def _flatten(self, schema: Schema, depth: int) -> list[Schema]:
        self._charge(depth)
        if not isinstance(schema, dict):
            raise query.QueryError("Unsupported schema")
        parts = [schema]
        if "$ref" in schema:
            ref = schema["$ref"]
            if not isinstance(ref, str):
                raise query.QueryError("Invalid reference")
            parts.extend(
                self._flatten(query._resolve_pointer(self.spec, ref), depth + 1)
            )
        for part in schema.get("allOf", []):
            parts.extend(self._flatten(part, depth + 1))
        return parts

    def check(self, node: ast.expr, schema: Schema) -> list[Issue]:
        try:
            return self._check(self.resolve(node), self._flatten(schema, 0), 0)
        except (query.QueryError, TypeError, AttributeError, RecursionError):
            return [(node.lineno, "schema-review")]

    def is_object_array(self, schema: Schema) -> bool:
        """MistClient.paginate requires a bare array with object items."""
        try:
            parts = self._flatten(schema, 0)
            if not any(p.get("type") == "array" for p in parts):
                return False
            return any(
                self._object_items(part["items"], 1)
                for part in parts
                if "items" in part
            )
        except (query.QueryError, TypeError, AttributeError):
            return False

    def _object_items(self, schema: Schema, depth: int) -> bool:
        for part in self._flatten(schema, depth):
            if part.get("type") == "object" or "properties" in part:
                return True
            for key in ("oneOf", "anyOf"):
                options = part.get(key)
                if options and all(self._object_items(s, depth + 1) for s in options):
                    return True
        return False

    def _check(self, node: ast.expr, parts: list[Schema], depth: int) -> list[Issue]:
        self._charge(depth)
        line = node.lineno
        issues: list[Issue] = []
        for i, part in enumerate(parts):
            for op in ("oneOf", "anyOf"):
                if op not in part:
                    continue
                base = [*parts]
                base[i] = {k: v for k, v in part.items() if k != op}
                results = [
                    self._check(
                        node, base + self._flatten(option, depth + 1), depth + 1
                    )
                    for option in part[op]
                ]
                if results.count([]) == 1 or (op == "anyOf" and [] in results):
                    return []
                # No provable match, or multiple oneOf branches. Never pick one.
                return [(line, "schema-review")]

        if any(p.get("readOnly") for p in parts):
            issues.append((line, "read-only"))
        if any(p.get("deprecated") for p in parts):
            issues.append((line, "deprecated-field"))
        if any(
            set(p).intersection({"not", "if", "patternProperties", "dependentRequired"})
            for p in parts
        ):
            issues.append((line, "schema-review"))
        if isinstance(node, ast.Constant):
            kind = {
                str: "string",
                bool: "boolean",
                int: "integer",
                float: "number",
                type(None): "null",
            }.get(type(node.value))

            def equal(choice):
                return (
                    isinstance(node.value, bool) == isinstance(choice, bool)
                    and node.value == choice
                )

            for p in parts:
                if ("enum" in p and not any(map(equal, p["enum"]))) or (
                    "const" in p and not equal(p["const"])
                ):
                    issues.append((line, "body-choice"))
                if kind in {"number", "integer"} and not (
                    p.get("minimum", node.value)
                    <= node.value
                    <= p.get("maximum", node.value)
                ):
                    issues.append((line, "body-range"))
                if kind == "string" and not (
                    p.get("minLength", 0)
                    <= len(node.value)
                    <= p.get("maxLength", len(node.value))
                ):
                    issues.append((line, "body-range"))
        elif isinstance(node, ast.Dict):
            kind = "object"
        elif isinstance(node, (ast.List, ast.Tuple)):
            kind = "array"
        else:
            return [*issues, (line, "dynamic-body")]

        for p in parts:
            types = p.get("type")
            if types is None:
                continue
            allowed = types if isinstance(types, list) else [types]
            if kind == "integer" and "number" in allowed:
                continue
            if kind == "null" and p.get("nullable"):
                continue
            if kind not in allowed:
                return [*issues, (line, "body-type")]

        if isinstance(node, (ast.List, ast.Tuple)):
            for p in parts:
                if "items" in p:
                    items = self._flatten(p["items"], depth + 1)
                    for element in node.elts:
                        issues.extend(
                            self._check(self.resolve(element), items, depth + 1)
                        )
        elif isinstance(node, ast.Dict):
            properties: dict[str, list[Schema]] = {}
            required = set()
            for p in parts:
                required.update(p.get("required", []))
                for name, sub in p.get("properties", {}).items():
                    properties.setdefault(name, []).append(sub)
            extra = [
                p["additionalProperties"] for p in parts if "additionalProperties" in p
            ]
            supplied = set()
            dynamic = False
            for key, value in zip(node.keys, node.values, strict=True):
                if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                    issues.append((line, "dynamic-body"))
                    dynamic = True
                    continue
                supplied.add(key.value)
                subs = properties.get(key.value)
                if not subs:
                    if False in extra or (not extra and properties):
                        issues.append((key.lineno, "unknown-field"))
                    subs = [p for p in extra if isinstance(p, dict)]
                if subs:
                    child = [s for sub in subs for s in self._flatten(sub, depth + 1)]
                    issues.extend(self._check(self.resolve(value), child, depth + 1))
            if not dynamic:
                for name in required - supplied:
                    if not any(
                        s.get("readOnly")
                        for sub in properties.get(name, [])
                        for s in self._flatten(sub, depth + 1)
                    ):
                        issues.append((line, "missing-field"))
                        break
        return issues
