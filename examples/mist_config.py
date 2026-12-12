"""Pure helpers for comparing selected JSON fields and tracing configuration."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class _Missing(Enum):
    ABSENT = "absent"


MISSING = _Missing.ABSENT
Field = str | tuple[str, ...]


def _parts(key: Field) -> tuple[str, ...]:
    parts = (key,) if isinstance(key, str) else key
    if (
        not isinstance(parts, tuple)
        or not parts
        or not all(isinstance(part, str) and part for part in parts)
    ):
        raise ValueError("Use a nonempty field name or tuple of names")
    return parts


def _lookup(document: Mapping[str, Any], key: Field) -> Any:
    value = document
    for part in _parts(key):
        if not isinstance(value, Mapping):
            raise ValueError("Cannot infer inheritance through a non-object parent")
        if part not in value:
            return MISSING
        value = value[part]
    return value


def changed_fields(
    before: Mapping[str, Any], after: Mapping[str, Any], *, fields: Iterable[Field]
) -> tuple[Field, ...]:
    """Compare an explicit selection. Return names only, never a write payload."""
    if isinstance(fields, str):
        raise ValueError("Pass a collection of fields")

    def canonical(value: Any) -> str | None:
        if value is MISSING:
            return None
        return json.dumps(value, sort_keys=True, allow_nan=False)

    return tuple(
        key
        for key in fields
        if canonical(_lookup(before, key)) != canonical(_lookup(after, key))
    )


@dataclass(frozen=True)
class ResolvedField:
    value: Any = field(repr=False)
    source: str | None
    enabled: bool | None
    enabled_source: str | None

    @property
    def active_value(self) -> Any:
        """No usable value when the gate is off or its state is unknown."""
        return self.value if self.enabled is True else MISSING


def resolve_field(
    key: Field,
    *,
    layers: Iterable[tuple[str, Mapping[str, Any]]],
    enabled_by: Field | None = None,
) -> ResolvedField:
    """Look up independently inherited fields in verified highest-first order.

    Only absent keys fall through. A present null is explicit. Without a gate
    the field is treated as unconditional. No device or template precedence is
    inferred here. Pass only layers known to apply to the target.
    """
    ordered = list(layers)
    names: set[str] = set()
    for name, document in ordered:
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Each layer needs a distinct, nonempty label")
        if not isinstance(document, Mapping):
            raise ValueError("Expected an object for each configuration layer")
        names.add(name)

    def first(path: Field) -> tuple[Any, str | None]:
        _parts(path)
        for name, document in ordered:
            value = _lookup(document, path)
            if value is not MISSING:
                return value, name
        return MISSING, None

    value, source = first(key)
    gate, gate_source = first(enabled_by) if enabled_by is not None else (True, None)
    return ResolvedField(
        value, source, gate if isinstance(gate, bool) else None, gate_source
    )
