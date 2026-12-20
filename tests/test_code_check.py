import pytest

from relyassist.code_check import Call, incompatible_keywords, inspect_answer


def block(body):
    return "说明\n~~~python\n" + body + "\n~~~"


def test_line_alias_and_constructor_mismatch(tmp_path):
    flag = tmp_path / "flag"
    scan = inspect_answer(
        block(
            "from langgraph.graph import StateGraph as SG\n"
            f"open({str(flag)!r}, 'w').close()\n"
            "graph = SG(State,\n    context_schema=Ctx, input_schema=Schema)"
        )
    )
    assert not flag.exists()
    assert scan.has_code
    assert scan.calls == [Call("StateGraph.__init__", 5, ("context_schema", "input_schema"))]
    c = scan.calls[0]
    old = "StateGraph.__init__(self, state_schema=None, config_schema=None, *, input=None)"
    assert incompatible_keywords(c, old) == ("context_schema", "input_schema")
    new = "StateGraph.__init__(self, state_schema, context_schema=None, *, input_schema=None, **kwargs)"
    assert incompatible_keywords(c, new) == ()


def test_module_import_forms_and_separate_scopes():
    scan = inspect_answer(
        block(
            "import langgraph.graph as g\n"
            "from langgraph import types as t\n"
            "import langgraph.types\n"
            "g.StateGraph(State, config_schema=Ctx)\n"
            "t.Send(node='review', arg=val)\n"
            "langgraph.types.interrupt(value=True)"
        )
        + "\n"
        + block("g.StateGraph(State, config_schema=Ctx)")
    )
    assert [c.symbol for c in scan.calls] == ["StateGraph.__init__", "Send.__init__", "interrupt"]
    assert scan.skipped == ["unresolved"]


@pytest.mark.parametrize(
    "prefix",
    [
        "from other import StateGraph",
        "from .langgraph.graph import StateGraph",
        "from langgraph.graph import *",
        "from langgraph.graph import StateGraph\nStateGraph = replacement",
        "from langgraph.graph import StateGraph\ndef f(StateGraph): pass",
        "from langgraph.graph import StateGraph\nclass StateGraph: pass",
        "from langgraph.graph import StateGraph\nStateGraph.__init__ = replacement",
        "if cond:\n    from langgraph.graph import StateGraph",
        "from langgraph.graph import StateGraph\nfrom x import *",
    ],
)
def test_shadowed_or_untrusted(prefix):
    scan = inspect_answer(block(prefix + "\nStateGraph(state_schema=State)"))
    assert not scan.calls and scan.skipped


def test_malformed_dynamic_and_non_python_examples():
    assert not inspect_answer("StateGraph(context_schema=Ctx)").has_code
    assert not inspect_answer("~~~json\n{}\n~~~").has_code
    assert inspect_answer("~~~py\nunfinished").skipped == ["unclosed_fence"]
    assert inspect_answer(block("def broken(")).skipped == ["parse_error"]
    scan = inspect_answer(
        block("from langgraph.types import interrupt\ninterrupt(value=1, **opts)")
    )
    assert not scan.calls and scan.skipped == ["dynamic_arguments"]


def test_ambiguous_signature_does_not_reject():
    call = Call("interrupt", 2, ("value", "other"))
    assert incompatible_keywords(call, "interrupt(value, /, *, other=None)") == ("value",)
    assert incompatible_keywords(call, "interrupt(value, *, other=...)") == ()
    assert incompatible_keywords(call, "interrupt(value, **kwargs)") is None
    assert incompatible_keywords(call, "interrupt(value, *, opt=func())") is None
    assert incompatible_keywords(call, "interrupt(value, *args)") == ("other",)
    assert incompatible_keywords(call, "another(value)") is None
    assert incompatible_keywords(call, "interrupt(??)") is None
    assert incompatible_keywords(call, None) is None
    assert incompatible_keywords(call, "interrupt(value) -> (text)") is None


def test_common_markdown_fence_and_unbound_positionals():
    scan = inspect_answer(
        "```python\nfrom langgraph.graph import StateGraph\n"
        "StateGraph(State, context_schema=Ctx)\n```"
    )
    assert scan.calls == [Call("StateGraph.__init__", 3, ("context_schema",))]
    assert incompatible_keywords(scan.calls[0], "StateGraph.__init__(state_schema)") is None
