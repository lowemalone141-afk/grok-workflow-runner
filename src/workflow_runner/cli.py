from __future__ import annotations

import argparse
import json
import sys

import yaml

from .grok_client import GrokError
from .runner import Runner
from .templating import TemplateError, Unresolved
from .workflow import WorkflowError, load_workflow


def _parse_inputs(pairs: list[str]) -> dict:
    out = {}
    for p in pairs:
        if "=" not in p:
            raise SystemExit(f"--input expects key=value, got {p!r}")
        k, v = p.split("=", 1)
        try:
            out[k] = yaml.safe_load(v)
        except yaml.YAMLError:
            out[k] = v
    return out


def _jsonable(o):
    return str(o) if isinstance(o, Unresolved) else repr(o)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="grok-flow", description="Run YAML workflows mixing Python and Grok steps.")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a workflow")
    r.add_argument("workflow")
    r.add_argument("-i", "--input", action="append", default=[], help="override an input: key=value (repeatable)")
    r.add_argument("--dry-run", action="store_true", help="validate and show the rendered plan; no LLM calls, no writes")
    r.add_argument("--output-json", help="save the full run record as JSON")
    r.add_argument("-q", "--quiet", action="store_true")
    v = sub.add_parser("validate", help="statically validate a workflow file")
    v.add_argument("workflow")
    a = p.parse_args(argv)

    try:
        wf = load_workflow(a.workflow)
    except WorkflowError as exc:
        print("invalid workflow:\n  - " + "\n  - ".join(exc.errors), file=sys.stderr)
        return 2
    except (OSError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if a.cmd == "validate":
        print(f"OK: {wf['name']} ({len(wf['steps'])} steps)")
        return 0

    log = (lambda m: None) if a.quiet else (lambda m: print(m, file=sys.stderr))
    try:
        res = Runner(log=log).run(wf, _parse_inputs(a.input), dry_run=a.dry_run)
    except (TemplateError, GrokError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if a.dry_run:
        for s in res.steps:
            print(f"## {s.id} ({s.kind})")
            print(json.dumps(s.rendered, indent=2, ensure_ascii=False, default=_jsonable))
    elif res.outputs:
        print(json.dumps(res.outputs, indent=2, ensure_ascii=False, default=_jsonable))
    if a.output_json:
        with open(a.output_json, "w", encoding="utf-8") as fh:
            json.dump({"name": res.name, "ok": res.ok, "dry_run": res.dry_run, "outputs": res.outputs,
                       "steps": [s.__dict__ for s in res.steps]}, fh, indent=2, ensure_ascii=False, default=_jsonable)
    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
