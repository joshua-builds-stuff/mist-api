#!/usr/bin/env python3
"""Review generated Mist Python source offline without importing or running it."""

from __future__ import annotations

import argparse
import ast
import json
import sys
import warnings
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

if __package__:
    from . import query_spec as query
    from .request_schema import BodyCheck, MESSAGES as BODY_MESSAGES
else:
    import query_spec as query
    from request_schema import BodyCheck, MESSAGES as BODY_MESSAGES

MAX_BYTES = 512 * 1024
SLOT = "{}"
MESSAGES = {
    **BODY_MESSAGES,
    "no-calls": "No supported Mist request found. Review SDK calls and wrappers manually.",
    "dynamic-call": "Resolve method, path or unpacked arguments before relying on this check.",
    "path": "No matching API path. Check the path and API version.",
    "method": "This HTTP method is absent from the matching path.",
    "deprecated": "Choose a replacement for the deprecated operation.",
    "pagination": "Check all pages and the response shape. Prefer paginate for page/limit arrays.",
    "page-mode": "paginate requires page/limit and a JSON array of objects. Check the response shape.",
    "arguments": "Check request keywords. MistClient uses json_body and Requests uses json.",
    "required-query": "A required query parameter is missing.",
    "unknown-query": "Check an undocumented query parameter.",
    "dynamic-query": "Review computed query parameters.",
    "missing-body": "This operation requires a request body.",
    "unexpected-body": "No documented JSON request schema. Check the content type and body.",
    "credentials": "Remove literal credentials and use an external secret source.",
    "exposure": "Check for credentials in output or logs.",
    "retries": "Disable automatic retries of writes. Verify uncertain outcomes first.",
    "write": "Review preview, exact target confirmation, narrow payload, verification and recovery.",
    "transport": "Review direct HTTP authentication, destination, redirects, limits and retry policy.",
    "timeout": "Set an explicit bounded timeout.",
    "tls": "Use HTTPS and certificate verification.",
    "sdk": "Check SDK methods and SDK version against the verified operation.",
    "limit": "Analysis limit reached. Review smaller sections separately.",
}


@dataclass(frozen=True, order=True)
class Finding:
    line: int
    code: str
    message: str


def _literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _path(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.JoinedStr):
        return "".join(
            _literal(x) if isinstance(x, ast.Constant) else SLOT for x in node.values
        )
    return _literal(node)


def _match(paths: dict, path: str) -> str | None:
    if any(segment in {"", ".", ".."} for segment in path.split("/")[1:]) or any(
        char in path for char in "?#\\"
    ):
        return None
    if path in paths:
        return path
    parts = path.split("/")
    candidates = []
    for template in paths:
        segments = template.split("/")
        if len(segments) != len(parts):
            continue
        if all(
            p == t or (p and t.startswith("{") and t.endswith("}"))
            for p, t in zip(parts, segments, strict=True)
        ):
            candidates.append(template)
    if len(candidates) == 1:
        return candidates[0]
    return None


def _is_secret(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return query._is_sensitive_name(node.id)
    if isinstance(node, ast.Attribute):
        return query._is_sensitive_name(node.attr)
    if isinstance(node, ast.Subscript):
        return query._is_sensitive_name(_literal(node.slice) or "")
    if (
        isinstance(node, ast.Call)
        and node.args
        and isinstance(node.func, ast.Attribute)
    ):
        return node.func.attr in {"getenv", "get"} and query._is_sensitive_name(
            _literal(node.args[0]) or ""
        )
    return False


class Review(ast.NodeVisitor):
    def __init__(self, spec: dict[str, Any]):
        self.spec = spec
        self.findings: set[Finding] = set()
        self.calls = 0
        self.bindings: dict[str, ast.expr | None] = {}
        self.http = {"requests"}
        self.http_functions: dict[str, str] = {}
        self.session_types = set()
        self.constructors = {"MistClient"}
        self.change_types = {"FieldChange"}
        self.sdk = {"mistapi"}

    def note(self, line: int, code: str) -> None:
        self.findings.add(Finding(line, code, MESSAGES[code]))

    def resolve(self, node):
        if isinstance(node, ast.Name):
            value = self.bindings.get(node.id)
            if value is not None and value.lineno < node.lineno:
                return value
        return node

    def _scope(self, node):
        # Only simple, unique assignments directly in this function/module.
        previous = self.bindings
        self.bindings = {}
        stores = Counter(
            x.id
            for x in ast.walk(node)
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)
        )
        for stmt in node.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = (
                    stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                )
                for target in targets:
                    if isinstance(target, ast.Name) and stores[target.id] == 1:
                        self.bindings[target.id] = stmt.value
        self.generic_visit(node)
        self.bindings = previous

    visit_Module = visit_FunctionDef = visit_AsyncFunctionDef = _scope

    def visit_Import(self, node):
        for alias in node.names:
            if alias.name == "requests":
                self.http.add(alias.asname or alias.name)
            if alias.name == "mistapi":
                self.sdk.add(alias.asname or alias.name)

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name == "MistClient":
                self.constructors.add(alias.asname or alias.name)
            if alias.name == "FieldChange":
                self.change_types.add(alias.asname or alias.name)
            if node.module == "requests":
                if alias.name in (*query.METHODS, "request"):
                    self.http_functions[alias.asname or alias.name] = alias.name
                if alias.name == "Session":
                    self.session_types.add(alias.asname or alias.name)
        if node.module and node.module.split(".")[0] == "mistapi":
            self.note(node.lineno, "sdk")

    def _credential(self, name: str, value) -> None:
        if query._is_sensitive_name(name) and _literal(self.resolve(value)):
            self.note(value.lineno, "credentials")

    def visit_Assign(self, node):
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._credential(target.id, node.value)
            elif isinstance(target, ast.Subscript):
                self._credential(_literal(target.slice) or "", node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name):
            self._credential(node.target.id, node.value)
        self.generic_visit(node)

    def visit_Dict(self, node):
        for key, value in zip(node.keys, node.values, strict=True):
            self._credential(_literal(key) or "", value)
        self.generic_visit(node)

    def _is_http(self, obj):
        obj = self.resolve(obj)
        if isinstance(obj, ast.Name):
            return obj.id in self.http
        if isinstance(obj, ast.Call):
            func = obj.func
            if isinstance(func, ast.Name):
                return func.id in self.session_types
            return (
                isinstance(func, ast.Attribute)
                and func.attr == "Session"
                and isinstance(func.value, ast.Name)
                and func.value.id in self.http
            )
        return False

    def visit_With(self, node):
        previous = self.bindings.copy()
        for item in node.items:
            if isinstance(item.optional_vars, ast.Name) and self._is_http(
                item.context_expr
            ):
                self.bindings[item.optional_vars.id] = item.context_expr
        self.generic_visit(node)
        self.bindings = previous

    def visit_Call(self, node: ast.Call):
        self.generic_visit(node)
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        root = func
        while isinstance(root, ast.Attribute):
            root = root.value
        owner = getattr(root, "id", "")
        kw = {k.arg: self.resolve(k.value) for k in node.keywords}
        for key, val in kw.items():
            self._credential(key or "", val)
        if owner in self.sdk:
            self.note(node.lineno, "sdk")
            return
        if name in {"getenv", "get"} and len(node.args) >= 2:
            self._credential(_literal(node.args[0]) or "", node.args[1])
        if name in {"print", "debug", "info", "warning", "error", "exception"}:
            if any(
                _is_secret(x)
                for arg in [*node.args, *kw.values()]
                for x in ast.walk(arg)
            ):
                self.note(node.lineno, "exposure")
        if name in self.constructors:
            if node.args and _literal(self.resolve(node.args[0])):
                self.note(node.lineno, "credentials")
            retry = kw.get("retry_unsafe_methods")
            if retry and not (isinstance(retry, ast.Constant) and retry.value is False):
                self.note(node.lineno, "retries")
            return
        if name == "Retry" and "allowed_methods" in kw:
            allowed = kw["allowed_methods"]
            if (
                not isinstance(allowed, (ast.List, ast.Tuple, ast.Set))
                or not allowed.elts
                or any(
                    (_literal(x) or "").upper() not in {"GET", "HEAD", "OPTIONS"}
                    for x in allowed.elts
                )
            ):
                self.note(node.lineno, "retries")
        change = name in self.change_types
        if change:
            direct = False
        elif isinstance(func, ast.Attribute):
            direct = self._is_http(func.value) and name in (*query.METHODS, "request")
        elif name in self.http_functions:
            direct = True
            name = self.http_functions[name]
        else:
            return
        if not (direct or change) and name not in {
            "request_json",
            "request",
            "paginate",
        }:
            return
        self.calls += 1
        if self.calls > 200:
            self.note(node.lineno, "limit")
            return
        if (direct and "json_body" in kw) or (
            not direct and {"json", "data"} & kw.keys()
        ):
            self.note(node.lineno, "arguments")
        if None in kw or any(isinstance(x, ast.Starred) for x in node.args):
            self.note(node.lineno, "dynamic-call")

        def arg(index, key):
            return (
                self.resolve(node.args[index])
                if len(node.args) > index
                else kw.get(key)
            )

        if change:
            method = "PUT"
            path = _path(arg(0, "path"))
        elif name in {"request_json", "request"}:
            method = _literal(arg(0, "method"))
            path = _path(arg(1, "url" if direct else "path"))
        else:
            method = "GET" if name == "paginate" else name
            path = _path(arg(0, "url" if direct else "path"))
        if method and method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            self.note(node.lineno, "write")
        if direct:
            self.note(node.lineno, "transport")
            if "timeout" not in kw or (
                isinstance(kw["timeout"], ast.Constant) and not kw["timeout"].value
            ):
                self.note(node.lineno, "timeout")
            if isinstance(kw.get("verify"), ast.Constant) and not kw["verify"].value:
                self.note(node.lineno, "tls")
            if path:
                url = urlsplit(path)
                if url.scheme != "https":
                    self.note(node.lineno, "tls")
                if url.username or url.password:
                    self.note(node.lineno, "credentials")
                if url.query:
                    self.note(node.lineno, "dynamic-query")
                path = url.path
        elif path:
            if not path.startswith("/") or path.startswith("/api/v1/"):
                self.note(node.lineno, "path")
                return
            path = "/api/v1" + path
        if not method or not path:
            self.note(node.lineno, "dynamic-call")
            return
        template = _match(self.spec["paths"], path)
        if not template:
            self.note(node.lineno, "dynamic-call" if SLOT in path else "path")
            return
        item = query._resolve_object_ref(self.spec, self.spec["paths"][template])
        if method.lower() not in query.METHODS or method.lower() not in item:
            self.note(node.lineno, "method")
            return
        op = query._resolve_object_ref(self.spec, item[method.lower()])
        if change:
            # FieldChange reads before and after the PUT. The desired value
            # arrives separately, so only check the supplied field name here.
            if "get" not in item:
                self.note(node.lineno, "method")
            elif query._resolve_object_ref(self.spec, item["get"]).get("deprecated"):
                self.note(node.lineno, "deprecated")
            key = arg(1, "field")
            if not _literal(key):
                self.note(node.lineno, "dynamic-body")
            else:
                value = ast.copy_location(
                    ast.Name(id="<dynamic>", ctx=ast.Load()), node
                )
                kw["json_body"] = ast.copy_location(
                    ast.Dict(keys=[key], values=[value]), node
                )
        if op.get("deprecated"):
            self.note(node.lineno, "deprecated")
        self._parameters(
            node.lineno, item, op, kw.get("params"), name == "paginate", method.upper()
        )
        self._body(node.lineno, op, kw.get("json" if direct else "json_body"))

    def _parameters(self, line, item, op, params, paginate, method):
        fields = {
            p["name"]: p
            for p in query._merged_parameters(self.spec, item, op)
            if p.get("in") == "query" and p.get("name")
        }
        if method == "GET" and "page" in fields and not paginate:
            self.note(line, "pagination")
        if paginate and (
            not {"page", "limit"}.issubset(fields) or not self._array_response(op)
        ):
            self.note(line, "page-mode")
        given = {"page", "limit"} if paginate else set()
        if params is not None:
            if not isinstance(params, ast.Dict) or any(
                _literal(k) is None for k in params.keys
            ):
                self.note(line, "dynamic-query")
                return
            for k in params.keys:
                name = _literal(k)
                given.add(name)
                if name not in fields:
                    self.note(k.lineno, "unknown-query")
                elif fields[name].get("deprecated"):
                    self.note(k.lineno, "deprecated-field")
        if any(p.get("required") and k not in given for k, p in fields.items()):
            self.note(line, "required-query")

    def _array_response(self, op):
        response = query._resolve_object_ref(
            self.spec, op.get("responses", {}).get("200")
        )
        schema = (
            response.get("content", {}).get("application/json", {}).get("schema", {})
        )
        return BodyCheck(self.spec, self.resolve).is_object_array(schema)

    def _body(self, line, op, value):
        body = query._resolve_object_ref(self.spec, op.get("requestBody", {}))
        if value is None or (isinstance(value, ast.Constant) and value.value is None):
            if body.get("required"):
                self.note(line, "missing-body")
            return
        schema = body.get("content", {}).get("application/json", {}).get("schema")
        if not isinstance(schema, dict):
            self.note(line, "unexpected-body")
            return
        for location, code in BodyCheck(self.spec, self.resolve).check(value, schema):
            self.note(location, code)


def review(source: str, spec: dict[str, Any]) -> list[Finding]:
    visitor = Review(spec)
    # Parser warnings can quote a source line containing private data.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(source)
    visitor.visit(tree)
    if not visitor.calls:
        visitor.note(1, "no-calls")
    return sorted(visitor.findings)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="UTF-8 Python source, up to 512 KiB")
    parser.add_argument("--spec", help="Absolute external Mist OpenAPI cache path")
    parser.add_argument(
        "--json", action="store_true", help="Emit a JSON array of review findings"
    )
    args = parser.parse_args(argv)
    try:
        spec = query.load_spec(query._resolve_spec_path(args.spec))
    except query.QueryError:
        print(
            "Cannot load cached Mist OpenAPI. Check --spec or run refresh_openapi.py.",
            file=sys.stderr,
        )
        return 2
    try:
        if not args.source.is_file():
            raise ValueError
        with args.source.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError
        results = review(raw.decode("utf-8-sig"), spec)
    except SyntaxError as exc:
        print(f"Invalid Python syntax at line {exc.lineno}.", file=sys.stderr)
        return 2
    except (
        ValueError,
        OSError,
        RecursionError,
        TypeError,
        AttributeError,
        query.QueryError,
    ):
        print(
            "Cannot analyze source or schema. Check input format and size.",
            file=sys.stderr,
        )
        return 2
    if args.json:
        print(json.dumps([asdict(x) for x in results], sort_keys=True))
    elif results:
        for item in results:
            print(f"line {item.line} [{item.code}] {item.message}")
    else:
        print(
            "No findings in supported static checks. Verify runtime behavior separately."
        )
    return 1 if results else 0


if __name__ == "__main__":
    raise SystemExit(main())
