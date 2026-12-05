# grok-workflow-runner

**Define small automations in YAML that chain plain Python steps with Grok LLM steps, with variables, templating, `foreach` loops, conditional steps, retries with backoff, and a dry-run that shows exactly what would be sent before anything is called.**

No shell commands, no `eval`. Steps are either built-in Python functions, your own importable Python function (`module:function`), or a Grok chat call.

```yaml
name: meeting-action-items
inputs:
  notes_path: examples/notes.txt
  out_dir: out
vars:
  team: Platform team
steps:
  - id: notes
    uses: read_file
    with: { path: "{{ inputs.notes_path }}" }

  - id: actions
    llm:
      system: You extract action items from meeting notes. Never invent owners or dates.
      prompt: |
        Notes from the {{ vars.team }} meeting:
        {{ steps.notes.output }}
        Return JSON: {"actions": [{"owner": str, "task": str, "due": str or null}]}
      json: true
      expect_keys: [actions]      # retry if the JSON lacks these keys
    retries: 2
    retry_delay: 2                # 2s, then 4s (exponential backoff)

  - id: save_json
    uses: write_json
    with:
      path: "{{ inputs.out_dir }}/actions.json"
      data: "{{ steps.actions.output.actions }}"

outputs:
  action_count: "{{ steps.actions.output.actions | length }}"
```

## Features

- **Two step kinds**: `uses:` (Python) and `llm:` (Grok). Each step's result is available as `{{ steps.<id>.output }}`.
- **Safe templating**: `{{ inputs.x }}`, `{{ vars.y }}`, `{{ steps.id.output.key.0 }}`, `{{ item }}` and filters `json`, `upper`, `lower`, `trim`, `length`, `first`, `last`, `lines`, `join:', '`, `default:'n/a'`. Only dictionary keys and list indexes are resolved.
- **Structured LLM output**: `json: true` enables JSON mode, and `expect_keys` validates the result (a failure counts as a retryable error).
- **`foreach`** over any list, **`when`** conditions, **`continue_on_error`**.
- **Retries** with exponential backoff for any step (`retries`, `retry_delay`).
- **Static validation** before running: unknown steps or keys, duplicate ids, and references to steps that have not run yet are all caught.
- **Dry-run**: renders every step with placeholders such as `<steps.notes.output>`, makes **no** LLM calls and **no** writes.
- Full run record as JSON (`--output-json`) with status, attempts, rendered inputs and timings per step.

## Quick start

```bash
git clone https://github.com/lowemalone141-afk/grok-workflow-runner
cd grok-workflow-runner
pip install -e .

# Works without an API key (pure Python steps)
grok-flow run examples/offline-text-stats.yaml

# See what an LLM workflow would do without calling anything
grok-flow run examples/meeting-actions.yaml --dry-run

# Run it for real
export XAI_API_KEY="your-xai-key"
grok-flow run examples/meeting-actions.yaml -i out_dir=out
```

Real output of the offline example:

```
✓ lines (split_lines) in 1 attempt(s)
✓ counts (word_count) over 3 item(s)
✓ longest (set) in 1 attempt(s)
{
  "lines": 3,
  "words_per_line": [4, 6, 4],
  "first_line_upper": "GROK WORKFLOWS ARE YAML."
}
```

Dry-run excerpt for `meeting-actions.yaml`:

```
[dry-run] notes (read_file)
[dry-run] actions (llm)
[dry-run] save_json (write_json) (side effect, skipped)
## actions (llm)
{
  "system": "You extract action items from meeting notes. Never invent owners or dates.",
  "prompt": "Notes from the Platform team meeting:\n<steps.notes.output>\n\nReturn JSON: ...",
  "json": true,
  "expect_keys": ["actions"]
}
```

## Step reference

| Key | Meaning |
|---|---|
| `id` | Unique step id (letters, digits, `_`, `-`) |
| `uses` | Built-in name or `package.module:function` (called with `with` as keyword args) |
| `with` | Arguments (templated) |
| `llm` | `prompt` (required), `system`, `json`, `expect_keys`, `temperature`, `model`, `max_tokens` |
| `foreach` | Template that renders to a list; the step runs once per `{{ item }}`, and its output is a list |
| `when` | Template; the step is skipped when it renders falsy (`""`, `false`, `0`, `no`, empty) |
| `retries` / `retry_delay` | 0–10 retries; delay doubles after each attempt |
| `continue_on_error` | Keep going if this step fails |

**Built-ins:** `read_file`, `write_file`, `read_json`, `write_json`, `list_files`, `regex_extract`, `split_lines`, `join`, `set`, `json_parse`, `word_count`. None of them spawn processes.

## CLI

```
grok-flow validate WORKFLOW.yaml
grok-flow run WORKFLOW.yaml [-i key=value ...] [--dry-run] [--output-json run.json] [-q]
```

Exit codes: `0` success, `1` a step failed, `2` invalid workflow.

## Python API

```python
from workflow_runner import Runner, load_workflow

result = Runner().run(load_workflow("examples/meeting-actions.yaml"), {"out_dir": "out"})
print(result.ok, result.outputs)
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `XAI_API_KEY` | (needed for `llm` steps) | xAI API key, read from the environment only |
| `GROK_MODEL` | `grok-4` | Default model (override per step with `llm.model`) |
| `XAI_BASE_URL` | `https://api.x.ai/v1` | API endpoint |

## Running tests

```bash
pip install -e ".[dev]"
pytest -q
```

Grok is stubbed with a fake transport and sleeps are injected, so the suite is fast and needs no key.

## Built with the xAI Grok API

`llm` steps call Grok through the OpenAI-compatible chat completions API at `https://api.x.ai/v1`.

## License

MIT © 2026 Lowe Malone
