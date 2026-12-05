"""Loading and static validation of workflow YAML files."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .steps import BUILTINS
from .templating import references

STEP_KEYS = {"id", "uses", "with", "llm", "retries", "retry_delay", "when", "foreach", "description", "continue_on_error"}
LLM_KEYS = {"prompt", "system", "json", "temperature", "model", "expect_keys", "max_tokens"}


class WorkflowError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def load_workflow(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return validate_workflow(data)


def validate_workflow(wf: Any) -> dict:
    errors: list[str] = []
    if not isinstance(wf, dict):
        raise WorkflowError(["workflow must be a mapping"])
    steps = wf.get("steps")
    if not isinstance(steps, list) or not steps:
        raise WorkflowError(["workflow needs a non-empty 'steps' list"])
    for key in ("inputs", "vars"):
        if key in wf and not isinstance(wf[key], dict):
            errors.append(f"'{key}' must be a mapping")
    seen: list[str] = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            errors.append(f"step {i}: must be a mapping")
            continue
        sid = step.get("id")
        label = f"step {sid or i}"
        if not sid or not isinstance(sid, str) or not sid.replace("_", "").replace("-", "").isalnum():
            errors.append(f"{label}: needs an 'id' made of letters, digits, '_' or '-'")
        elif sid in seen:
            errors.append(f"{label}: duplicate id")
        unknown = set(step) - STEP_KEYS
        if unknown:
            errors.append(f"{label}: unknown keys {sorted(unknown)}")
        has_uses, has_llm = "uses" in step, "llm" in step
        if has_uses == has_llm:
            errors.append(f"{label}: needs exactly one of 'uses' (Python step) or 'llm' (Grok step)")
        if has_uses:
            uses = step["uses"]
            if not isinstance(uses, str) or (uses not in BUILTINS and ":" not in uses):
                errors.append(f"{label}: unknown step {uses!r}; builtins: {sorted(BUILTINS)}")
            if "with" in step and not isinstance(step["with"], dict):
                errors.append(f"{label}: 'with' must be a mapping")
        if has_llm:
            llm = step["llm"]
            if not isinstance(llm, dict) or "prompt" not in llm:
                errors.append(f"{label}: 'llm' needs a 'prompt'")
            elif set(llm) - LLM_KEYS:
                errors.append(f"{label}: unknown llm keys {sorted(set(llm) - LLM_KEYS)}")
        r = step.get("retries", 0)
        if not isinstance(r, int) or not 0 <= r <= 10:
            errors.append(f"{label}: retries must be an integer 0-10")
        for ref in sorted(references({k: v for k, v in step.items() if k != "id"})):
            if ref not in seen:
                errors.append(f"{label}: references steps.{ref} which does not run before it")
        if sid:
            seen.append(sid)
    if errors:
        raise WorkflowError(errors)
    wf.setdefault("name", "workflow")
    wf.setdefault("inputs", {})
    wf.setdefault("vars", {})
    return wf
