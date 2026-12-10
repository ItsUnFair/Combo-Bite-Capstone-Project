"""Task 1.2 tests: the ordering prompt (plain `combobite`).

Answers are scripted (ScriptedIO), the LLM is a ScriptedClient, and the
engine's search is a pretend solver, so most of these need no engine, key or
internet. The last few use the real engine when it's built."""

import json
import subprocess

import pytest

from combobite import engine, llm
from combobite.cli import main, start
from combobite.engine import StartupReport
from combobite.questions import ScriptedIO
from combobite.session import EXAMPLES, Session

from chain_menus import CHAINS

REPORT = StartupReport(folder="data/chains", chains=CHAINS)


def target_reply(chain="mcdonalds", items=(), unsupported=(), **fields):
    t = {"format_version": 1, "chain": chain, "goal": "cheapest", "max_price_cents": None, "min_calories": None,
         "max_calories": None, "items": list(items), "unsupported": list(unsupported)}
    t.update(fields)
    return json.dumps({"target": t})


def item(item_id, quantity=1, size=None):
    return {"item": item_id, "quantity": quantity, "size": size, "add_ons": []}


ORDER = {"result": "order", "total_cents": 1049, "calories": 1640, "calories_complete": True,
         "all_single_items": False, "savings_cents": 598, "separately_cents": 1647,
         "order": [{"item": "fries", "quantity": 1, "size": "large"},
                   {"bundle": "two_for_six", "quantity": 1,
                    "contents": [{"item": "big_mac", "role": "pick", "size": "regular"},
                                 {"item": "big_mac", "role": "pick", "size": "regular"}]}]}


class Solver:
    def __init__(self, *results):
        self.results = list(results) or [ORDER]
        self.targets = []

    def __call__(self, target, data_folder):
        self.targets.append(target)
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, Exception):
            raise result
        return result


def session(lines, replies=(), solver=None, chain=None):
    io = ScriptedIO(list(lines))
    client = llm.ScriptedClient(list(replies))
    s = Session(REPORT, io, solver=solver or Solver(), make_client=lambda: client, chain=chain)
    code = s.run()
    return s, io, client, code


# ------------------------------------------------- the workbook's test ----

def test_every_command_and_a_blank_line():
    s, io, client, code = session(
        ["help", "", "   ", "two big macs and large fries under $12 at mcdonalds", "quit"],
        [target_reply(items=[item("big_mac", 2), item("fries", size="large")], max_price_cents=1200)])
    told = io.transcript
    assert code == 0
    assert told.startswith("Hi! I find the cheapest way to order fast food.")
    assert "How to ask" in told and all(e in told for e in EXAMPLES)  # help
    assert told.count("I couldn't find an order in that.") == 2  # blank and spaces
    assert "Looking for: McDonald's, 2 x Big Mac, large World Famous Fries, $12.00 max" in told  # a request
    assert "Order this:" in told and "Total: $10.49, 1,640 calories" in told
    assert told.endswith("Bye!")  # quit
    assert io.asked == ["\n> "] * 5


@pytest.mark.parametrize("word", ["quit", "QUIT", "exit", "q", "bye", "quit."])
def test_quit_words(word):
    _, io, _, code = session([word, "help"])
    assert code == 0 and io.told[-1] == "Bye!" and len(io.asked) == 1


def test_end_of_input_is_quit():
    # Ctrl+Z / Ctrl+D (and Ctrl+C) make the terminal return nothing: ScriptedIO
    # does the same when it runs out of answers.
    _, io, _, code = session([])
    assert code == 0 and io.told[-1] == "Bye!"


@pytest.mark.parametrize("word", ["help", "HELP", "?", "examples"])
def test_help(word):
    _, io, _, _ = session([word])
    told = io.transcript
    assert "How to ask" in told and "Chains: Burger King, McDonald's, Taco Bell and Wendy's." in told
    assert "  quit     leave (or press Ctrl+Z then Enter; Ctrl+D on Mac and Linux)" in told


def test_the_greeting_and_help_fit_in_80_columns():
    _, io, _, _ = session(["help"])
    assert all(len(line) <= 80 for told in io.told for line in told.split("\n"))


def test_not_food_shows_examples():
    _, io, client, _ = session(["what's the weather tomorrow?"], ['{"error": "not_food"}'])
    assert "I couldn't find an order in that. Try something like:" in io.transcript
    assert len(client.calls) == 1


# --------------------------------------------------------- the request ----

def test_a_request_shows_the_line_what_was_ignored_and_the_result():
    solver = Solver()
    _, io, _, _ = session(["a vegetarian big mac meal at mcdonalds"],
                          [target_reply(items=[item("big_mac")], unsupported=["vegetarian"])], solver)
    told = io.told
    line = told.index("Looking for: McDonald's, Big Mac")
    note = told.index("I can't filter by ingredients or diets, so 'vegetarian' was ignored.")
    best = told.index("Order this:")
    assert line < note < best
    assert solver.targets[0].chain == "mcdonalds" and solver.targets[0].items[0].item == "big_mac"


def test_the_chain_is_remembered_for_the_next_request():
    s, io, client, _ = session(
        ["two cheeseburgers at mcdonalds", "and a large fries"],
        [target_reply(items=[item("cheeseburger", 2)]), target_reply(None, [item("fries", size="large")])])
    second_message = client.calls[1]["messages"][0]["content"]
    assert second_message.startswith("Session chain: mcdonalds (McDonald's)")
    assert s.chain == "mcdonalds" and "Switching" not in io.transcript


def test_naming_another_chain_switches():
    s, io, _, _ = session(["two cheeseburgers at mcdonalds", "a baconator at wendys"],
                          [target_reply(items=[item("cheeseburger", 2)]), target_reply("wendys", [item("baconator")])])
    assert "Switching to Wendy's." in io.transcript and s.chain == "wendys"


def test_no_chain_yet():
    s, io, _, _ = session(["a burger and a drink"],
                          [target_reply(None, [{"category": "burger", "quantity": 1, "size": None, "add_ons": []}])])
    assert "Which chain should I look at?" in io.transcript and s.chain is None


@pytest.mark.parametrize("reply, words", [
    ('{"error": "unknown_chain", "chain_text": "Chick-fil-A"}',
     ["I don't have a menu for Chick-fil-A.", "one chain at a time"]),
    ('{"error": "contradiction", "explain": "at least 800 calories but at most 600"}',
     ["can't all be true (at least 800 calories but at most 600)"]),
])
def test_request_errors(reply, words):
    _, io, _, _ = session(["something"], [reply])
    for w in words:
        assert w in io.transcript


def test_without_the_llm_the_questions_take_over():
    def no_key():
        raise llm.LLMUnavailable(llm.NO_KEY, "No LLM API key is set.")

    io = ScriptedIO(["two cheeseburgers at mcdonalds", "", "2 cheeseburgers", "", "", "quit"])
    s = Session(REPORT, io, solver=Solver(), make_client=no_key)
    assert s.run() == 0
    told = io.transcript
    assert "No LLM is set up" in told and "Looking for: McDonald's, 2 x Cheeseburger" in told
    assert "Order this:" in told and s.chain == "mcdonalds"


def test_cancelling_the_questions_goes_back_to_the_prompt():
    def offline():
        raise llm.LLMUnavailable(llm.OFFLINE, "Couldn't reach Groq.")

    io = ScriptedIO(["a burger", "cancel", "help", "quit"])
    Session(REPORT, io, solver=Solver(), make_client=offline).run()
    told = io.transcript
    assert "OK, never mind." in told and "How to ask" in told and told.endswith("Bye!")


def test_a_too_long_request():
    _, io, client, _ = session(["x" * 501, "quit"])
    assert "ComboBite reads up to 500" in io.transcript and client.calls == []


def test_a_search_problem_is_reported_and_the_prompt_goes_on():
    solver = Solver(engine.SolveProblem("The search took over 60 seconds and was stopped."))
    _, io, _, code = session(["two cheeseburgers at mcdonalds", "quit"], [target_reply(items=[item("cheeseburger")])],
                             solver)
    assert "Something went wrong searching that menu: The search took over 60 seconds" in io.transcript
    assert code == 0 and io.told[-1] == "Bye!"


# --------------------------------------------------------- the results ----

def show(result):
    _, io, _, _ = session(["two cheeseburgers at mcdonalds"], [target_reply(items=[item("cheeseburger")])],
                          Solver(result))
    return io.told[io.told.index("Looking for: McDonald's, Cheeseburger") + 1:-1]


def test_a_bundle_and_a_single_item():
    lines = show(ORDER)
    assert lines[:5] == ["Order this:", "  1 x 2 for $6 Mix & Match", "          2 x Big Mac",
                         "  1 x large World Famous Fries", "Total: $10.49, 1,640 calories"]
    assert lines[5] == "Why this order:"
    assert " ".join(l.strip() for l in lines[6:8]) == (
        "- Ordered one at a time, these items would cost $16.47, so the 2 for $6 Mix & Match saves you $5.98.")
    assert lines[8].startswith("McDonald's prices were last checked on")


def test_a_combo_with_an_upsize():
    result = dict(ORDER, order=[{"combo": "big_mac_meal", "upsize": "large", "quantity": 2, "contents": [
        {"role": "main", "item": "big_mac", "size": "regular"}, {"role": "side", "item": "fries", "size": "large"},
        {"role": "drink", "item": "coca_cola", "size": "large"}]}])
    lines = show(result)
    assert lines[1:3] == ["  2 x large Big Mac Meal", "          Big Mac, large World Famous Fries, large Coca-Cola"]


def test_separate_items_have_no_savings_line():
    result = dict(ORDER, all_single_items=True, savings_cents=0,
                  order=[{"item": "cheeseburger", "quantity": 2, "size": "regular"}])
    lines = show(result)
    assert lines[:3] == ["Order this:", "  2 x Cheeseburger", "Total: $10.49, 1,640 calories"]
    assert "saves you" not in " ".join(lines)


def test_missing_calorie_data_is_said():
    assert "Total: $10.49, at least 1,640 calories" in show(dict(ORDER, calories_complete=False))


def test_no_valid_order_says_what_cant_be_met():
    result = {"result": "no_valid_order", "left_out": [], "nearest": [
        {"dropped": "budget", "total_cents": 1100, "calories": 2150, "calories_complete": True,
         "over_budget_cents": 100, "order": [{"item": "big_mac", "quantity": 2, "size": "regular"}]}]}
    lines = show(result)
    assert lines[0] == "Nothing on this menu gets you Cheeseburger." or lines[0].startswith("Nothing on this menu")
    assert "The budget is what can't be met. The closest order without it:" in lines
    assert "  $1.00 over the budget: $11.00 for 2,150 calories" in lines and "    2 x Big Mac" in lines
    assert "Why this order:" in lines and lines[-1].endswith("the total at the register may differ.")


def test_too_many_items():
    assert show({"result": "too_many_items"}) == [
        "That's more than 10 items. ComboBite plans orders of up to 10 at a time."]


# ------------------------------------------------- plain `combobite` ------

def test_combobite_starts_the_prompt(monkeypatch, capsys):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: REPORT)
    io = ScriptedIO(["help", "quit"])
    assert start("data/chains", io) == 0
    out = capsys.readouterr().out
    assert "Loaded 4 chains: Burger King, McDonald's, Taco Bell and Wendy's." in out
    assert io.told[0] == "Hi! I find the cheapest way to order fast food." and io.told[-1] == "Bye!"


def test_main_with_no_keyboard_says_bye(monkeypatch, capsys):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: REPORT)
    answers = iter(["help", "quit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert main([]) == 0
    assert "How to ask" in capsys.readouterr().out


def test_ctrl_z_at_the_prompt(monkeypatch, capsys):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: REPORT)

    def end_of_input(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", end_of_input)
    assert main([]) == 0 and capsys.readouterr().out.rstrip().endswith("Bye!")


# --------------------------------------------------------- engine.solve ---

needs_engine = pytest.mark.skipif(
    not any(p.is_file() for p in engine.engine_candidates()), reason="the C++ engine isn't built")


def test_an_order_from_a_search_that_stopped_early_says_so():
    """Task 4.3: the note goes after the order and its total, before "Why this order"."""
    s, io, _, _ = session(["a big mac"], [target_reply(items=[item("big_mac")])], solver=Solver(dict(ORDER, gave_up=True)))
    told = io.told
    note = next(n for n, line in enumerate(told) if line.startswith("I stopped searching after"))
    assert any(line.startswith("Total: $") for line in told[:note])
    assert "Why this order:" in told[note:] or not any(line.startswith("Why") for line in told)


def test_a_search_cut_short_with_nothing_found_doesnt_claim_nothing_fits():
    """Task 4.3: a cut-short search said "Nothing on this menu gets you ..."
    and showed a nearest order "-1,360 calories short" that actually fit."""
    cut_short = {"result": "no_valid_order", "gave_up": True, "left_out": [], "nearest": [
        {"dropped": "min_calories", "calories_short": -1360, "total_cents": 2353, "calories": 2810,
         "calories_complete": True, "order": [{"item": "big_mac", "quantity": 1, "size": "regular"}]}]}
    s, io, _, _ = session(["a big mac, at least 1450 calories"], [target_reply(items=[item("big_mac")], min_calories=1450)],
                          solver=Solver(cut_short))
    text = io.transcript
    assert "I couldn't finish searching for that in time" in text
    assert "Nothing on this menu" not in text and "-1,360" not in text and "Order this:" not in text


@needs_engine
def test_solve_with_the_real_engine():
    from combobite.target import Target
    target = Target.from_dict(json.loads(target_reply(items=[item("big_mac", 2), item("fries", size="large")],
                                                       max_price_cents=1200))["target"])
    result = engine.solve(target)
    assert result["result"] == "order" and result["total_cents"] <= 1200
    assert any(e.get("bundle") or e.get("combo") for e in result["order"])


@needs_engine
def test_a_whole_session_with_the_real_engine():
    io = ScriptedIO(["two big macs and a large fries at mcdonalds", "quit"])
    s = Session(engine.start_up(), io, make_client=lambda: llm.ScriptedClient(
        [target_reply(items=[item("big_mac", 2), item("fries", size="large")])]))
    assert s.run() == 0
    assert "Order this:" in io.transcript and "Total: $" in io.transcript


def test_solve_removes_its_temporary_file(monkeypatch, tmp_path):
    seen = {}

    def fake_run(command, **kwargs):
        seen["path"] = command[2]
        seen["command"] = command
        seen["existed"] = __import__("os").path.exists(command[2])
        seen["sent"] = json.loads(open(command[2], encoding="utf-8").read())
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(ORDER), stderr="")

    monkeypatch.setattr(engine, "find_engine", lambda root=None: tmp_path / "engine")
    monkeypatch.setattr(engine.subprocess, "run", fake_run)
    from combobite.target import Target
    target = Target.from_dict(json.loads(target_reply(items=[item("big_mac")]))["target"])
    assert engine.solve(target)["total_cents"] == 1049
    assert seen["existed"] and seen["sent"]["items"][0]["item"] == "big_mac"
    # Task 4.3: every search has a work limit, so the customer never waits a minute.
    assert seen["command"][-2:] == ["--limit", str(engine.SOLVE_WORK_LIMIT)]
    assert not __import__("os").path.exists(seen["path"])


@pytest.mark.parametrize("stdout, words", [("", "couldn't search"), ('{"result": "maybe"}', "doesn't understand")])
def test_solve_problems(monkeypatch, tmp_path, stdout, words):
    monkeypatch.setattr(engine, "find_engine", lambda root=None: tmp_path / "engine")
    monkeypatch.setattr(engine.subprocess, "run",
                        lambda command, **kwargs: subprocess.CompletedProcess(command, 2, stdout=stdout,
                                                                              stderr="error: no such chain"))
    from combobite.target import Target
    with pytest.raises(engine.SolveProblem, match=words):
        engine.solve(Target.from_dict({"format_version": 1, "chain": "mcdonalds"}))
