"""A tiny, safe template language: ``{{ path.to.value | filter }}``.

No eval, no attribute access on arbitrary objects: only dict keys and list
indexes are resolved. If a string is exactly one placeholder, the raw value is
returned (so lists/dicts pass between steps unchanged).
"""
from __future__ import annotations

import json
import re
from typing import Any

PLACEHOLDER = re.compile(r"\{\{\s*(.*?)\s*\}\}")


class TemplateError(ValueError):
    pass


class Unresolved:
    """Marker used in dry-run for values that do not exist yet."""

    def __init__(self, expr: str) -> None:
        self.expr = expr

    def __str__(self) -> str:
        return f"<{self.expr}>"

    __repr__ = __str__


def _filter(value: Any, name: str) -> Any:
    name, _, arg = name.partition(":")
    name, arg = name.strip(), arg.strip()
    if isinstance(value, Unresolved):
        return value
    if name == "json":
        return json.dumps(value, ensure_ascii=False, indent=2)
    if name == "upper":
        return str(value).upper()
    if name == "lower":
        return str(value).lower()
    if name == "trim":
        return str(value).strip()
    if name == "length":
        return len(value)
    if name == "first":
        return value[0]
    if name == "last":
        return value[-1]
    if name == "lines":
        return [ln for ln in str(value).splitlines() if ln.strip()]
    if name == "join":
        return (arg.strip("'\"") if arg else "\n").join(map(str, value))
    if name == "default":
        return value if value not in (None, "", [], {}) else arg.strip("'\"")
    raise TemplateError(f"unknown filter {name!r}")


def resolve(expr: str, context: dict, lenient: bool = False) -> Any:
    parts = [p for p in expr.split("|")]
    path = parts[0].strip()
    if not re.fullmatch(r"[A-Za-z_][\w]*(\.[\w-]+)*", path):
        raise TemplateError(f"invalid expression {path!r}")
    cur: Any = context
    for key in path.split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        elif isinstance(cur, list) and key.lstrip("-").isdigit() and -len(cur) <= int(key) < len(cur):
            cur = cur[int(key)]
        elif isinstance(cur, Unresolved):
            break
        elif lenient:
            cur = Unresolved(path)
            break
        else:
            raise TemplateError(f"cannot resolve {path!r} (missing {key!r})")
    for f in parts[1:]:
        cur = _filter(cur, f)
    return cur


def render(value: Any, context: dict, lenient: bool = False) -> Any:
    """Render templates inside strings, lists and dicts (recursively)."""
    if isinstance(value, str):
        m = PLACEHOLDER.fullmatch(value.strip())
        if m:
            return resolve(m.group(1), context, lenient)

        def sub(match: re.Match) -> str:
            v = resolve(match.group(1), context, lenient)
            return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)

        return PLACEHOLDER.sub(sub, value)
    if isinstance(value, list):
        return [render(v, context, lenient) for v in value]
    if isinstance(value, dict):
        return {k: render(v, context, lenient) for k, v in value.items()}
    return value


def references(value: Any) -> set[str]:
    """All step ids referenced as ``steps.<id>`` anywhere in value."""
    found: set[str] = set()
    if isinstance(value, str):
        for m in PLACEHOLDER.finditer(value):
            path = m.group(1).split("|")[0].strip().split(".")
            if len(path) >= 2 and path[0] == "steps":
                found.add(path[1])
    elif isinstance(value, list):
        for v in value:
            found |= references(v)
    elif isinstance(value, dict):
        for v in value.values():
            found |= references(v)
    return found
