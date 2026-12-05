"""Built-in Python steps. None of them spawn processes or run shell commands."""
from __future__ import annotations

import importlib
import json
import re
from pathlib import Path
from typing import Any, Callable


def read_file(path: str, encoding: str = "utf-8") -> str:
    return Path(path).read_text(encoding=encoding)


def write_file(path: str, content: Any, encoding: str = "utf-8") -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2), encoding=encoding)
    return str(p)


def read_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: str, data: Any) -> str:
    return write_file(path, json.dumps(data, ensure_ascii=False, indent=2))


def list_files(directory: str, pattern: str = "*") -> list[str]:
    return sorted(str(p) for p in Path(directory).glob(pattern) if p.is_file())


def regex_extract(text: str, pattern: str, all: bool = False, group: int = 0) -> Any:  # noqa: A002
    if all:
        return [m.group(group) for m in re.finditer(pattern, text)]
    m = re.search(pattern, text)
    return m.group(group) if m else None


def split_lines(text: str, skip_empty: bool = True) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip() or not skip_empty]


def join(items: list, separator: str = "\n") -> str:
    return separator.join(map(str, items))


def set_value(value: Any) -> Any:
    return value


def json_parse(text: str) -> Any:
    return json.loads(text)


def word_count(text: str) -> int:
    return len(text.split())


BUILTINS: dict[str, Callable[..., Any]] = {
    "read_file": read_file,
    "write_file": write_file,
    "read_json": read_json,
    "write_json": write_json,
    "list_files": list_files,
    "regex_extract": regex_extract,
    "split_lines": split_lines,
    "join": join,
    "set": set_value,
    "json_parse": json_parse,
    "word_count": word_count,
}

SIDE_EFFECTS = {"write_file", "write_json"}


def resolve_callable(uses: str) -> Callable[..., Any]:
    """``uses`` is either a builtin name or ``package.module:function``."""
    if uses in BUILTINS:
        return BUILTINS[uses]
    if ":" not in uses:
        raise ValueError(f"unknown step {uses!r}; builtins: {sorted(BUILTINS)}; or use 'module:function'")
    mod, _, fn = uses.partition(":")
    obj = getattr(importlib.import_module(mod), fn, None)
    if not callable(obj):
        raise ValueError(f"{uses!r} is not a callable")
    return obj
