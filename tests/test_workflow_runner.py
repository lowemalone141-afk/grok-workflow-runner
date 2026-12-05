import json
from pathlib import Path

import pytest
import yaml

from workflow_runner import cli
from workflow_runner.grok_client import GrokClient, fake_transport
from workflow_runner.runner import Runner
from workflow_runner.workflow import WorkflowError, validate_workflow

ROOT = Path(__file__).resolve().parent.parent


def test_validation_catches_problems():
    with pytest.raises(WorkflowError) as e:
        validate_workflow({"steps": [
            {"id": "a", "uses": "shell", "with": {"cmd": "rm -rf /"}},
            {"id": "a", "llm": {"prompt": "x"}, "uses": "set"},
            {"id": "b", "llm": {"text": "x"}},
            {"id": "c", "uses": "set", "with": {"value": "{{ steps.d.output }}"}},
            {"id": "d", "uses": "set", "retries": 99, "bogus": 1},
        ]})
    msgs = "\n".join(e.value.errors)
    for needle in ["unknown step 'shell'", "duplicate id", "exactly one of", "needs a 'prompt'",
                   "steps.d which does not run before it", "retries", "unknown keys"]:
        assert needle in msgs


def test_python_steps_foreach_when_outputs():
    wf = yaml.safe_load((ROOT / "examples" / "offline-text-stats.yaml").read_text())
    res = Runner().run(wf)
    assert res.ok
    assert res.outputs == {"lines": 3, "words_per_line": [4, 6, 4], "first_line_upper": "GROK WORKFLOWS ARE YAML."}


def test_when_false_skips():
    wf = {"steps": [{"id": "a", "uses": "set", "with": {"value": ""}},
                    {"id": "b", "uses": "set", "when": "{{ steps.a.output }}", "with": {"value": 1}}]}
    res = Runner().run(wf)
    assert [s.status for s in res.steps] == ["ok", "skipped"]


def test_llm_step_with_json_and_retry():
    t = fake_transport(['{"wrong": 1}', '{"actions": [{"owner": "Sara"}]}'])
    sleeps = []
    wf = {"vars": {"who": "team"}, "steps": [
        {"id": "x", "llm": {"system": "sys", "prompt": "for {{ vars.who }}", "expect_keys": ["actions"]}, "retries": 2, "retry_delay": 0.5},
        {"id": "n", "uses": "set", "with": {"value": "{{ steps.x.output.actions | length }}"}},
    ]}
    res = Runner(GrokClient(api_key="k", transport=t), sleep=sleeps.append).run(wf)
    assert res.ok and res.steps[0].attempts == 2 and res.steps[1].output == 1
    assert sleeps == [0.5]
    assert t.calls[0]["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "for team"}]
    assert t.calls[0]["response_format"] == {"type": "json_object"}


def test_retries_exhausted_stops_run():
    t = fake_transport(['{"nope": 1}'])
    wf = {"steps": [{"id": "x", "llm": {"prompt": "p", "expect_keys": ["k"]}, "retries": 1, "retry_delay": 1},
                    {"id": "y", "uses": "set", "with": {"value": 1}}]}
    sleeps = []
    res = Runner(GrokClient(api_key="k", transport=t), sleep=sleeps.append).run(wf)
    assert not res.ok and res.steps[0].status == "failed" and len(res.steps) == 1
    assert sleeps == [1.0] and len(t.calls) == 2


def test_continue_on_error():
    wf = {"steps": [{"id": "x", "uses": "read_file", "with": {"path": "/does/not/exist"}, "continue_on_error": True},
                    {"id": "y", "uses": "set", "with": {"value": "ok"}}]}
    res = Runner().run(wf)
    assert res.ok and res.steps[0].status == "failed" and res.steps[1].output == "ok"


def test_dry_run_makes_no_calls_and_no_writes(tmp_path):
    def boom(*a):
        raise AssertionError("network used in dry-run")

    wf = yaml.safe_load((ROOT / "examples" / "meeting-actions.yaml").read_text())
    res = Runner(GrokClient(api_key="k", transport=boom)).run(wf, {"out_dir": str(tmp_path / "out")}, dry_run=True)
    assert res.ok and all(s.status == "planned" for s in res.steps)
    assert not (tmp_path / "out").exists()
    assert "<steps.notes.output>" in str(res.steps[1].rendered["prompt"])


def test_custom_python_callable(tmp_path):
    wf = {"steps": [{"id": "j", "uses": "json:dumps", "with": {"obj": [1, 2]}}]}
    assert Runner().run(wf).steps[0].output == "[1, 2]"


def test_full_example_with_fake_grok(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    t = fake_transport(['{"actions": [{"owner": "Sara", "task": "migrate db", "due": "Friday"}, {"owner": "Omar", "task": "on-call doc", "due": null}]}',
                        "## Sara\n- [ ] migrate db\n## Omar\n- [ ] on-call doc"])
    wf = yaml.safe_load((ROOT / "examples" / "meeting-actions.yaml").read_text())
    res = Runner(GrokClient(api_key="k", transport=t)).run(wf, {"out_dir": str(tmp_path)})
    assert res.ok and res.outputs["action_count"] == 2
    assert json.loads((tmp_path / "actions.json").read_text())[0]["owner"] == "Sara"
    assert (tmp_path / "checklist.md").read_text().startswith("## Sara")
    assert "Sarah will migrate" in t.calls[0]["messages"][1]["content"]


def test_cli_validate_and_dry_run(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert cli.main(["validate", "examples/meeting-actions.yaml"]) == 0
    assert cli.main(["run", "examples/meeting-actions.yaml", "--dry-run", "-q"]) == 0
    out = capsys.readouterr().out
    assert "## actions (llm)" in out and "<steps.actions.output>" in out


def test_cli_run_offline(capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(ROOT)
    rec = tmp_path / "run.json"
    assert cli.main(["run", "examples/offline-text-stats.yaml", "-q", "-i", "text=one two", "--output-json", str(rec)]) == 0
    assert json.loads(capsys.readouterr().out)["words_per_line"] == [2]
    assert json.loads(rec.read_text())["ok"] is True


def test_cli_invalid(tmp_path, capsys):
    f = tmp_path / "w.yaml"
    f.write_text("steps: []\n")
    assert cli.main(["validate", str(f)]) == 2
