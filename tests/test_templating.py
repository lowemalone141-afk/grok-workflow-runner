import pytest

from workflow_runner.templating import TemplateError, Unresolved, references, render

CTX = {"inputs": {"name": "Ada", "items": ["a", "b"]}, "steps": {"s1": {"output": {"n": 3, "list": [1, 2]}}}}


def test_whole_placeholder_returns_raw_value():
    assert render("{{ steps.s1.output.list }}", CTX) == [1, 2]
    assert render("{{ inputs.items.1 }}", CTX) == "b"


def test_interpolation_and_filters():
    assert render("Hi {{ inputs.name | upper }}!", CTX) == "Hi ADA!"
    assert render("{{ inputs.items | join:', ' }}", CTX) == "a, b"
    assert render("{{ steps.s1.output.list | length }}", CTX) == 2
    assert render("x={{ steps.s1.output }}", CTX) == 'x={"n": 3, "list": [1, 2]}'
    assert render("{{ inputs.missing_ok | default:'none' }}", {"inputs": {"missing_ok": ""}}) == "none"


def test_nested_structures():
    assert render({"a": ["{{ inputs.name }}", 1]}, CTX) == {"a": ["Ada", 1]}


def test_errors():
    with pytest.raises(TemplateError):
        render("{{ inputs.nope }}", CTX)
    with pytest.raises(TemplateError):
        render("{{ __import__('os') }}", CTX)
    with pytest.raises(TemplateError):
        render("{{ inputs.name | explode }}", CTX)


def test_lenient_mode_gives_placeholders():
    v = render("{{ steps.later.output }}", CTX, lenient=True)
    assert isinstance(v, Unresolved) and str(v) == "<steps.later.output>"


def test_references():
    assert references({"p": "{{ steps.a.output }} and {{ steps.b.output.x | json }}", "q": ["{{ inputs.z }}"]}) == {"a", "b"}
