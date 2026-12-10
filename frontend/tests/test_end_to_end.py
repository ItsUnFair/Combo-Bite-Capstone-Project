"""Task 4.3: whole sessions, from the greeting to "quit", on every chain and
every kind of request the workbook names: items, budget only, calories,
impossible, and offline (step-by-step questions instead of the LLM).

Nothing is faked but the LLM and the keyboard: real startup, real reply
checks, the real C++ engine, the real display and the real console (what's
checked is the screen, prompts and typed answers included). The LLM's replies are written the way Groq
writes them, so these run without a key or the network. They're skipped when
the engine isn't built.
"""

import json
import re

import pytest

from combobite import engine, llm
from combobite.questions import ConsoleIO
from combobite.session import Session

needs_engine = pytest.mark.skipif(
    not any(p.is_file() for p in engine.engine_candidates()), reason="the C++ engine isn't built")


def target(chain, items=(), goal="cheapest", max_price=None, min_cal=None, max_cal=None, unsupported=()):
    return json.dumps({"target": {"format_version": 1, "chain": chain, "goal": goal, "max_price_cents": max_price,
                                  "min_calories": min_cal, "max_calories": max_cal, "items": list(items),
                                  "unsupported": list(unsupported)}})


def item(item_id, quantity=1, size=None):
    return {"item": item_id, "quantity": quantity, "size": size, "add_ons": []}


def category(name, quantity=1):
    return {"category": name, "quantity": quantity, "size": None, "add_ons": []}


# Per chain: (request, the LLM's reply, the offline answers to the four
# questions: chain, food, budget, calories).
SESSIONS = {
    "mcdonalds": {
        "items": ("two cheeseburgers and a large fries at mcdonalds",
                  target("mcdonalds", [item("cheeseburger", 2), item("fries", size="large")]),
                  ["2", "2 cheeseburgers, large fries", "", ""]),
        "budget only": ("what can I get for $8 at mcdonalds", target("mcdonalds", goal="most_calories", max_price=800),
                        ["2", "", "8", ""]),
        "calories": ("a big mac and fries under 900 calories at mcdonalds",
                     target("mcdonalds", [item("big_mac"), item("fries")], max_cal=900),
                     ["2", "big mac, fries", "", "under 900"]),
        "impossible": ("1500 calories for $5 at mcdonalds", target("mcdonalds", min_cal=1500, max_price=500),
                       ["2", "", "5", "at least 1500"]),
    },
    "burger_king": {
        "items": ("a Whopper meal from BK", target("burger_king", [item("whopper"), category("side"), category("drink")]),
                  ["1", "whopper, fries, coke", "", ""]),
        "budget only": ("what can i get for 6 bucks at bk", target("burger_king", goal="most_calories", max_price=600),
                        ["1", "", "6", ""]),
        "calories": ("at least 1000 calories under $9 at burger king",
                     target("burger_king", min_cal=1000, max_price=900), ["1", "", "9", "at least 1000"]),
        "impossible": ("2000 calories for $3 at bk", target("burger_king", min_cal=2000, max_price=300),
                       ["1", "", "3", "at least 2000"]),
    },
    "taco_bell": {
        "items": ("a crunchwrap supreme and a baja blast at taco bell",
                  target("taco_bell", [item("crunchwrap_supreme"), category("drink")]),
                  ["3", "crunchwrap supreme, drink", "", ""]),
        "budget only": ("what can I get for $8 at Taco Bell", target("taco_bell", goal="most_calories", max_price=800),
                        ["3", "", "8", ""]),
        "calories": ("two tacos, 700 to 900 calories, at taco bell",
                     target("taco_bell", [category("taco", 2)], min_cal=700, max_cal=900),
                     ["3", "2 tacos", "", "700-900"]),
        "impossible": ("3000 calories for $4 at taco bell", target("taco_bell", min_cal=3000, max_price=400),
                       ["3", "", "4", "at least 3000"]),
    },
    "wendys": {
        "items": ("a baconator and a medium frosty at wendys",
                  target("wendys", [item("baconator"), item("frosty", size="medium")]),
                  ["4", "baconator, medium frosty", "", ""]),
        "budget only": ("the most food for $7 at wendys", target("wendys", goal="most_calories", max_price=700),
                        ["4", "", "7", ""]),
        "calories": ("a spicy chicken sandwich and fries under 900 calories at Wendy's",
                     target("wendys", [item("spicy_chicken_sandwich"), item("fries")], max_cal=900),
                     ["4", "spicy chicken sandwich, fries", "", "under 900"]),
        "impossible": ("1200 calories for $4 at wendys", target("wendys", min_cal=1200, max_price=400),
                       ["4", "", "4", "at least 1200"]),
    },
}
KINDS = ["items", "budget only", "calories", "impossible"]
CASES = [(chain, kind) for chain in SESSIONS for kind in KINDS]


@pytest.fixture
def screen(monkeypatch, capsys):
    """Runs a session in the real console with these lines typed, and returns
    (exit code, every line on the screen). Running out of lines is Ctrl+Z."""

    def run(lines, replies=(), offline=False):
        typed = list(lines)

        def keyboard(prompt=""):
            if not typed:
                print(prompt)
                raise EOFError
            answer = typed.pop(0)
            print(prompt + answer)  # the terminal shows the answer after the prompt
            return answer

        monkeypatch.setattr("builtins.input", keyboard)
        client = llm.ScriptedClient(list(replies))

        def make_client():
            if offline:
                raise llm.LLMUnavailable(llm.NO_KEY, "No LLM is set up.")
            return client

        capsys.readouterr()
        code = Session(engine.start_up(), ConsoleIO(), make_client=make_client).run()
        return code, capsys.readouterr().out.splitlines()

    return run


def check_the_screen(told):
    """What every session must look like, whatever was asked."""
    text = "\n".join(told)
    assert told[-1] in ("Bye!", "> quit", "Bye!")
    for line in told:
        assert len(line) <= 80, line
    assert not re.search(r"[^.]\.\.(?!\.)", text), "a doubled period"
    assert not re.search(r"\bNone\b(?! of them)", text) and "_" not in text  # no Python value or id shows
    assert ") (" not in text
    assert "Something went wrong" not in text


def check_the_answer(kind, told):
    text = "\n".join(told)
    if kind == "impossible":
        assert any(line.startswith("Nothing on this menu") for line in told)
        assert "drops one limit" in text or "is what can't be met" in text
        assert re.search(r"^Why (these orders|this order):$", text, re.M)
    else:
        assert "Order this:" in text and re.search(r"^Total: \$\d+\.\d\d, ", text, re.M)
        assert "Why this order:" in text
    assert re.search(r"prices were last checked on \w+ \d+, \d{4}\.", text)


@needs_engine
@pytest.mark.parametrize("chain, kind", CASES)
def test_a_session_with_the_llm(screen, chain, kind):
    request, reply, _ = SESSIONS[chain][kind]
    code, lines = screen([request, "quit"], [reply])
    assert code == 0
    assert any(line.startswith("Looking for: ") for line in lines)
    check_the_screen(lines)
    check_the_answer(kind, lines)


@needs_engine
@pytest.mark.parametrize("chain, kind", CASES)
def test_a_session_offline(screen, chain, kind):
    request, _, answers = SESSIONS[chain][kind]
    code, lines = screen([request] + answers + ["quit"], offline=True)
    assert code == 0
    assert "step by step" in " ".join(lines)
    check_the_screen(lines)
    check_the_answer(kind, lines)


@needs_engine
def test_both_ways_find_the_same_order(screen):
    """The LLM and the questions are two ways to the same target, so the
    same engine answer."""
    for chain in SESSIONS:
        request, reply, answers = SESSIONS[chain]["items"]
        _, online = screen([request, "quit"], [reply])
        _, offline = screen([request] + answers + ["quit"], offline=True)
        total = [line for line in online if line.startswith("Total: ")]
        assert total and total == [line for line in offline if line.startswith("Total: ")], chain


@needs_engine
def test_one_session_across_every_chain_and_back(screen):
    """The chain is remembered and switched, and every request in one
    session gets its own answer; help and chains work in between."""
    typed, replies = [], []
    for chain in SESSIONS:
        for kind in KINDS:
            request, reply, _ = SESSIONS[chain][kind]
            typed.append(request)
            replies.append(reply)
    code, lines = screen(typed + ["help", "chains", "1", "quit"], replies)
    assert code == 0
    check_the_screen(lines)
    assert len([line for line in lines if line.startswith("Looking for: ")]) == 16
    assert len([line for line in lines if line.startswith("Switching to ")]) == 3
    assert "OK, Burger King. What would you like?" in lines


@needs_engine
def test_ctrl_z_at_any_question_leaves_cleanly(screen):
    """End of input in the middle of the questions cancels them, and at the
    prompt it says goodbye: no traceback, exit code 0."""
    request, _, answers = SESSIONS["wendys"]["items"]
    for cut in range(len(answers)):
        code, lines = screen([request] + answers[:cut], offline=True)
        assert code == 0 and lines[-1] == "Bye!"
        assert "OK, never mind." in lines
