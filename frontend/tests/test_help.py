"""Task 10.2 tests: the in-app `help` text.

The workbook's test: "read the help in the terminal and try every example
it shows". Every example is tried: its expected target must pass the reply
checks against the menu the prompt would send, and get an order (not "no
valid order") from the real engine, through the whole ordering prompt. With
a Groq key, the live test also checks the LLM reads each one that way."""

import json
import os
import re

import pytest

from combobite import engine, llm, parser_tests, prompt, reply
from combobite.helptext import EXAMPLES, REQUESTS, help_lines, not_an_order_lines
from combobite.questions import ScriptedIO
from combobite.session import Session
from combobite.target import Target

from chain_menus import CHAINS, ROOT

NAMES = [c.name for c in CHAINS]
needs_engine = pytest.mark.skipif(not any(p.is_file() for p in engine.engine_candidates()),
                                  reason="the C++ engine isn't built")


def full(target):
    return Target.from_dict({"format_version": 1, **target}).to_dict()


# --------------------------------------------------------------- the text -

def test_the_help_says_what_to_type_shows_examples_and_how_to_quit():
    lines = help_lines(NAMES)
    text = "\n".join(lines)
    assert "Type what you want the way you'd say it to a friend" in text
    assert 5 <= len(REQUESTS) <= 6  # the workbook asks for 5-6 examples
    for request in REQUESTS:
        assert f"  {request}" in lines
    assert "  quit     leave (or press Ctrl+Z then Enter; Ctrl+D on Mac and Linux)" in lines
    assert "  help     show this again" in lines and any(l.startswith("  chains ") for l in lines)
    assert "Chains: Burger King, McDonald's, Taco Bell and Wendy's." in lines


def test_every_help_line_fits_80_columns():
    assert all(len(line) <= 80 for line in help_lines(NAMES) + not_an_order_lines())


def test_the_examples_match_the_readme():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = readme.split("### Example requests", 1)[1].split("```", 2)[1]
    assert [line for line in block.strip().splitlines()] == REQUESTS


def test_a_line_that_isnt_an_order_shows_three_examples():
    assert not_an_order_lines() == ["I couldn't find an order in that. Try something like:"] + [
        f"  {r}" for r in REQUESTS[:3]]


def test_the_examples_each_show_something_different():
    targets = [full(t) for _, t in EXAMPLES]
    assert len({json.dumps(t, sort_keys=True) for t in targets}) == len(targets)
    assert {t["chain"] for t in targets} == {c.id for c in CHAINS}  # every chain
    assert any(t["goal"] == "most_calories" for t in targets)  # a budget only
    assert any(t["min_calories"] for t in targets) and any(t["max_calories"] for t in targets)
    assert any(any(i.get("size") for i in t["items"]) for t in targets)  # a size


# --------------------------------------------------- trying every example -

@pytest.mark.parametrize("request_text, target", EXAMPLES, ids=[f"example{i}" for i in range(1, len(EXAMPLES) + 1)])
def test_every_example_passes_the_reply_checks(request_text, target):
    built = prompt.build_prompt(request_text, CHAINS)
    assert target["chain"] in built.menus  # the chain's menu goes in the prompt
    found = reply.check_reply(json.dumps({"target": full(target)}), request=request_text, chains=CHAINS,
                              menus_sent=built.menus)
    assert found.ok and found.fixes == [] and found.target.to_dict() == full(target)


@needs_engine
@pytest.mark.parametrize("request_text, target", EXAMPLES, ids=[f"example{i}" for i in range(1, len(EXAMPLES) + 1)])
def test_every_example_gets_an_order_in_the_ordering_prompt(request_text, target):
    io = ScriptedIO([request_text, "quit"])
    client = llm.ScriptedClient([json.dumps({"target": full(target)})])
    Session(engine.start_up(), io, make_client=lambda: client).run()
    told = io.transcript
    assert "Looking for: " in told and "Order this:" in told and "Total: $" in told
    assert "Nothing on this menu" not in told and "Why this order:" in told


LIVE = os.environ.get("COMBOBITE_LIVE_LLM") and os.environ.get("GROQ_API_KEY")


@pytest.mark.skipif(not LIVE, reason="set GROQ_API_KEY and COMBOBITE_LIVE_LLM=1 to try the examples with Groq")
@pytest.mark.parametrize("request_text, target", EXAMPLES, ids=[f"example{i}" for i in range(1, len(EXAMPLES) + 1)])
def test_live_the_llm_reads_every_example(request_text, target):
    result = reply.interpret(request_text, engine.start_up().chains, llm.client_from_env())
    got = {"target": result.target.to_dict()} if result.target else result.error.to_dict()
    assert parser_tests.compare({"target": target}, got) == []
