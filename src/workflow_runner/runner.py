"""Execute (or dry-run) a validated workflow."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .grok_client import GrokClient, GrokError, extract_json
from .steps import SIDE_EFFECTS, resolve_callable
from .templating import Unresolved, render
from .workflow import validate_workflow


class StepFailed(RuntimeError):
    pass


@dataclass
class StepRecord:
    id: str
    kind: str
    status: str  # ok | skipped | failed | planned
    attempts: int = 0
    output: Any = None
    error: str | None = None
    rendered: Any = None
    seconds: float = 0.0


@dataclass
class RunResult:
    name: str
    ok: bool
    steps: list[StepRecord] = field(default_factory=list)
    outputs: dict = field(default_factory=dict)
    dry_run: bool = False


def _truthy(v: Any) -> bool:
    if isinstance(v, Unresolved):
        return True
    if isinstance(v, str):
        return v.strip().lower() not in ("", "false", "0", "no", "none", "null")
    return bool(v)


class Runner:
    def __init__(
        self,
        client: GrokClient | None = None,
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self._client = client
        self.sleep = sleep
        self.log = log or (lambda msg: None)

    @property
    def client(self) -> GrokClient:
        if self._client is None:
            self._client = GrokClient()
        return self._client

    def _llm(self, spec: dict) -> Any:
        messages = []
        if spec.get("system"):
            messages.append({"role": "system", "content": str(spec["system"])})
        messages.append({"role": "user", "content": str(spec["prompt"])})
        extra = {"max_tokens": spec["max_tokens"]} if spec.get("max_tokens") else {}
        if spec.get("model"):
            extra["model"] = spec["model"]
        temp = float(spec.get("temperature", 0.2))
        if spec.get("json") or spec.get("expect_keys"):
            out = extract_json(self.client.chat(messages, temperature=temp, json_mode=True, **extra))
            missing = [k for k in spec.get("expect_keys", []) if not isinstance(out, dict) or k not in out]
            if missing:
                raise StepFailed(f"LLM JSON missing keys {missing}")
            return out
        return self.client.chat(messages, temperature=temp, **extra).strip()

    def _execute_once(self, step: dict, ctx: dict, item: Any = None) -> tuple[Any, Any]:
        local = dict(ctx, item=item) if item is not None else ctx
        if "llm" in step:
            spec = render(step["llm"], local)
            return self._llm(spec), spec
        args = render(step.get("with", {}), local)
        return resolve_callable(step["uses"])(**args), args

    def _with_retries(self, step: dict, ctx: dict, item: Any = None) -> tuple[Any, Any, int]:
        retries, delay = int(step.get("retries", 0)), float(step.get("retry_delay", 1.0))
        last: Exception | None = None
        for attempt in range(1, retries + 2):
            try:
                out, rendered = self._execute_once(step, ctx, item)
                return out, rendered, attempt
            except (GrokError, StepFailed, OSError, ValueError, KeyError, TypeError) as exc:
                last = exc
                self.log(f"  ! {step['id']} attempt {attempt} failed: {exc}")
                if attempt <= retries:
                    self.sleep(delay * (2 ** (attempt - 1)))
        raise StepFailed(f"{step['id']}: {last}") from last

    def run(self, workflow: dict, inputs: dict | None = None, dry_run: bool = False) -> RunResult:
        wf = validate_workflow(workflow)
        ctx: dict[str, Any] = {"inputs": {**wf["inputs"], **(inputs or {})}, "vars": {}, "steps": {}}
        ctx["vars"] = render(wf["vars"], ctx, lenient=dry_run)
        result = RunResult(name=wf["name"], ok=True, dry_run=dry_run)
        for step in wf["steps"]:
            sid = step["id"]
            kind = "llm" if "llm" in step else step["uses"]
            rec = StepRecord(id=sid, kind=kind, status="planned")
            result.steps.append(rec)
            if dry_run:
                rec.rendered = render(step.get("llm") or step.get("with", {}), dict(ctx, item=Unresolved("item")), lenient=True)
                note = " (side effect, skipped)" if kind in SIDE_EFFECTS else ""
                self.log(f"[dry-run] {sid} ({kind}){note}")
                ctx["steps"][sid] = {"output": Unresolved(f"steps.{sid}.output")}
                continue
            if "when" in step and not _truthy(render(step["when"], ctx)):
                rec.status = "skipped"
                ctx["steps"][sid] = {"output": None, "skipped": True}
                self.log(f"- {sid} skipped (when is false)")
                continue
            t0 = time.monotonic()
            try:
                if "foreach" in step:
                    items = render(step["foreach"], ctx)
                    if not isinstance(items, list):
                        raise StepFailed(f"{sid}: foreach must render to a list, got {type(items).__name__}")
                    outs, attempts = [], 0
                    for it in items:
                        out, rec.rendered, a = self._with_retries(step, ctx, it)
                        outs.append(out)
                        attempts += a
                    rec.output, rec.attempts = outs, attempts
                    self.log(f"✓ {sid} ({kind}) over {len(items)} item(s)")
                else:
                    rec.output, rec.rendered, rec.attempts = self._with_retries(step, ctx)
                    self.log(f"✓ {sid} ({kind}) in {rec.attempts} attempt(s)")
                rec.status = "ok"
            except StepFailed as exc:
                rec.status, rec.error = "failed", str(exc)
                self.log(f"✗ {sid} failed: {exc}")
                if not step.get("continue_on_error"):
                    result.ok = False
                    rec.seconds = time.monotonic() - t0
                    break
            rec.seconds = time.monotonic() - t0
            ctx["steps"][sid] = {"output": rec.output, "error": rec.error}
        if result.ok and "outputs" in wf:
            result.outputs = render(wf["outputs"], ctx, lenient=dry_run)
        return result
