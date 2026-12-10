"""Task 2.6 tests: the step-by-step questions used when the LLM can't be.

Answers are scripted (ScriptedIO), so these need no key, engine or internet.
The workbook's test is "complete 3 full requests this way"; here 15 full
requests are completed and each must give exactly the target the LLM path
should give for the same request (tests/parser_samples.json)."""

import json

import pytest

from combobite import llm, questions, reply
from combobite.cli import ask_questions as questions_command
from combobite.cli import main, parse_request
from combobite.engine import StartupReport
from combobite.target import Target

from chain_menus import BY_ID, CHAINS, ROOT

SAMPLES = {s["id"]: s for s in json.loads((ROOT / "tests" / "parser_samples.json").read_text(encoding="utf-8"))["samples"]}
MCD, BK, TB, WENDYS = BY_ID["mcdonalds"], BY_ID["burger_king"], BY_ID["taco_bell"], BY_ID["wendys"]


def run(answers, session=None, suggested=None):
    io = questions.ScriptedIO(list(answers))
    target = questions.ask_questions(CHAINS, io, session, suggested)
    return target, io


# ------------------------------------------- the same target as the LLM ----

SAME_AS_LLM = [
    ("p01", ["McDonald's", "", "$10", "at least 600"]),
    ("p03", ["mcdonalds", "two cheeseburgers, large fries", "", ""]),
    ("p04", ["", "big mac, large coke", "", "under 1100"]),  # session chain
    ("p05", ["wendys", "large frosty and 10 piece nuggets", "", ""]),
    ("p06", ["BK", "", "", "1200+"]),
    ("s01", ["taco bell", "", "10 bucks", ""]),  # budget only -> most calories
    ("s02", ["mickey d's", "mccrispy, apple slices", "", ""]),
    ("s04", ["1", "whopper, side, drink", "", ""]),  # chain by number
    ("t03", ["", "baconator, medium fries", "", ""]),
    ("q01", ["burger king", "2 burgers, 2 drinks", "", ""]),
    ("q02", ["", "3 crunchy tacos, baja blast", "", ""]),
    ("q03", ["", "two 6 piece nuggets and a small fry", "", ""]),
    ("q04", ["", "2 whopper jr, 2 medium cokes", "under $12", ""]),
    ("c01", ["taco bell", "burrito", "", "under 500"]),
    ("c03", ["mcdonalds", "", "", "at least 1k"]),
]


@pytest.mark.parametrize("sample_id, answers", SAME_AS_LLM, ids=[s for s, _ in SAME_AS_LLM])
def test_questions_build_the_same_target_as_the_llm(sample_id, answers):
    sample = SAMPLES[sample_id]
    target, _ = run(answers, session=sample["session_chain"])
    assert target.to_dict() == Target.from_dict(sample["expect"]["target"]).to_dict()


# --------------------------------------------------------- full sessions ---

def test_a_whole_session_with_mistakes_along_the_way():
    target, io = run([
        "chick-fil-a",          # not covered
        "9",                    # no such number
        "2",                    # McDonald's
        "menu",                 # show the menu
        "2 pizzas",             # not sold
        "2 big macs, large fries",
        "ten dollars",          # words aren't read
        "$12.50",
        "lots",                 # not calories
        "800",                  # least or most?
        "under 1500",
    ])
    told = io.transcript
    assert "isn't a chain ComboBite covers" in told and "Pick a number from 1 to 4" in told
    assert "McDonald's sells:" in told and "burger: Big Mac;" in told
    assert 'couldn\'t find "pizzas" at McDonald\'s' in told
    assert "Type an amount like 10" in told
    assert '"lots" isn\'t a number of calories' in told and "Is 800 the least or the most?" in told
    assert target.to_dict() == {
        "format_version": 1, "chain": "mcdonalds", "goal": "cheapest", "max_price_cents": 1250, "min_calories": None,
        "max_calories": 1500,
        "items": [{"item": "big_mac", "quantity": 2, "size": None, "add_ons": []},
                  {"item": "fries", "quantity": 1, "size": "large", "add_ons": []}],
        "unsupported": []}


def test_the_menu_shows_names_and_sizes_but_no_prices():
    _, io = run(["wendys", "menu", "frosty", "", ""])
    menu = io.told[io.told.index("Wendy's sells:"):]
    assert "  dessert: Chocolate Frosty (small, medium, large)" in menu
    assert not any("$" in line for line in menu)


def test_nothing_to_look_for_starts_the_three_questions_again():
    target, io = run(["mcdonalds", "", "", "", "fries", "", ""])
    assert "I need something to look for" in io.transcript
    assert [q[:2] for q in io.asked] == ["1.", "2.", "3.", "4.", "2.", "3.", "4."]
    assert target.items[0].item == "fries"


def test_enter_keeps_the_session_chain_and_any_other_answer_changes_it():
    target, io = run(["", "fries", "", ""], session="wendys")
    assert target.chain == "wendys" and "[Enter for Wendy's]" in io.asked[0]
    target, _ = run(["taco bell", "burrito", "", ""], session="wendys")
    assert target.chain == "taco_bell"


def test_the_chain_the_request_named_is_offered():
    target, io = run(["", "whopper", "", ""], suggested="burger_king")
    assert target.chain == "burger_king" and "[Enter for Burger King]" in io.asked[0]


def test_the_chain_the_request_named_beats_the_session_chain():
    """Task 4.3: "a frosty at wendys" while at Burger King, with the LLM busy,
    offered Burger King."""
    target, io = run(["", "frosty", "", ""], session="burger_king", suggested="wendys")
    assert target.chain == "wendys" and "[Enter for Wendy's]" in io.asked[0]


def test_a_long_bad_answer_is_cut_short_when_quoted_back():
    _, io = run(["x" * 600, "", "fries", "", ""], session="wendys")
    _, io2 = run(["", "fries", "", "y" * 600, ""], session="wendys")
    for said in io.told + io2.told:
        assert len(said) < 200
    assert any('"' + "y" * 37 + '..." isn\'t a number of calories.' in said for said in io2.told)


def test_the_chain_is_required_without_a_default():
    _, io = run(["", "4", "fries", "", ""])
    assert "Pick a chain to continue" in io.transcript


@pytest.mark.parametrize("stop_at", range(5))
def test_cancel_or_end_of_input_stops_at_any_question(stop_at):
    answers = ["mcdonalds", "fries", "", ""][:stop_at]
    for ending in (["cancel"], ["QUIT"], []):  # [] = Ctrl+Z / Ctrl+D
        if stop_at == 4 and ending == []:
            continue  # all four answered: nothing left to stop
        with pytest.raises(questions.Cancelled):
            run(answers + ending if stop_at < 4 else answers[:3] + ending)


def test_cancel_stops_right_away_even_with_answers_left():
    io = questions.ScriptedIO(["mcdonalds", "Cancel", "fries", "", ""])
    with pytest.raises(questions.Cancelled):
        questions.ask_questions(CHAINS, io)
    assert len(io.asked) == 2 and io.answers == ["fries", "", ""]


def test_too_many_items_is_asked_again():
    target, io = run(["mcdonalds", "a dozen nuggets", "two 6 piece nuggets", "", ""])
    assert "That's 12 items; ComboBite plans orders of up to 10." in io.transcript
    assert target.items[0].quantity == 2


def test_a_size_the_item_doesnt_come_in_is_asked_again():
    target, io = run(["BK", "large fries", "fries", "", ""])
    assert "Classic Fries at Burger King come in: medium." in io.transcript
    assert target.items[0].size is None


def test_backwards_calories_are_asked_again():
    target, io = run(["mcdonalds", "fries", "", "900-700", "700-900"])
    assert "Put the smaller number first" in io.transcript
    assert (target.min_calories, target.max_calories) == (700, 900)


def test_the_answers_go_through_the_reply_checks(monkeypatch):
    seen = []
    original = reply.check_reply

    def spy(text, **kwargs):
        seen.append(json.loads(text))
        return original(text, **kwargs)

    monkeypatch.setattr(reply, "check_reply", spy)
    target, _ = run(["taco bell", "", "$10", ""])
    assert seen and seen[0]["target"]["goal"] == "cheapest"
    assert target.goal == "most_calories"  # the 2.4 checks made the budget-only request "most calories"


# ------------------------------------------------------------ the readers --

@pytest.mark.parametrize("answer, cents", [
    ("10", 1000), ("$8.50", 850), ("10 bucks", 1000), ("under $10", 1000), ("8.5 dollars", 850), (".99", 99),
    ("$ 7", 700), ("12.5", 1250), ("1,000", 100000), ("", None), ("skip", None), ("none", None),
])
def test_read_money(answer, cents):
    assert questions.read_money(answer) == cents


@pytest.mark.parametrize("answer", ["ten", "0", "$0.00", "-5", "10.555", "abc", "$$"])
def test_read_money_refuses(answer):
    with pytest.raises(questions.BadAnswer):
        questions.read_money(answer)


@pytest.mark.parametrize("answer, limits", [
    ("at least 800", (800, None)), ("minimum 1,200 cal", (1200, None)), ("800+", (800, None)),
    ("at least 1k", (1000, None)), ("over 1.5k calories", (1500, None)),
    ("under 1200", (None, 1200)), ("no more than 900 calories", (None, 900)), ("up to 900", (None, 900)),
    ("700-900", (700, 900)), ("700 to 900", (700, 900)), ("between 700 and 900", (700, 900)),
    ("", (None, None)), ("skip", (None, None)),
])
def test_read_calories(answer, limits):
    assert questions.read_calories(answer) == limits


@pytest.mark.parametrize("answer, words", [
    ("800", "least or the most"), ("lots", "isn't a number"), ("900-700", "smaller number first"),
    ("at least 2.5", "whole number"),
])
def test_read_calories_refuses(answer, words):
    with pytest.raises(questions.BadAnswer) as problem:
        questions.read_calories(answer)
    assert words in str(problem.value)


@pytest.mark.parametrize("answer, chain_id", [
    ("1", "burger_king"), ("4", "wendys"), ("McDonald's", "mcdonalds"), ("mickey d's", "mcdonalds"),
    ("BK", "burger_king"), ("taco_bell", "taco_bell"), ("Wendy", "wendys"),
])
def test_read_chain(answer, chain_id):
    assert questions.read_chain(answer, CHAINS) == chain_id


@pytest.mark.parametrize("answer", ["0", "5", "chick-fil-a", "pizza"])
def test_read_chain_refuses(answer):
    with pytest.raises(questions.BadAnswer):
        questions.read_chain(answer, CHAINS)


def items(text, chain):
    return [(e.get("item") or e.get("category"), e["quantity"], e["size"]) for e in questions.read_items(text, chain)]


@pytest.mark.parametrize("text, chain, expected", [
    ("2 big macs, large fries, a coke", MCD, [("big_mac", 2, None), ("fries", 1, "large"), ("coca_cola", 1, None)]),
    ("10 piece nuggets and a medium drink", MCD, [("mcnuggets", 1, "10 pc"), ("drink", 1, "medium")]),
    ("nuggets", MCD, [("mcnuggets", 1, None)]),
    ("big mac x2", MCD, [("big_mac", 2, None)]),
    ("quarter pounder", MCD, [("quarter_pounder_cheese", 1, None)]),
    ("a couple of crunchy tacos & a baja blast", TB, [("crunchy_taco", 2, None), ("drink", 1, None)]),
    ("3 tacos + a soda", TB, [("taco", 3, None), ("drink", 1, None)]),
    ("frosty med", WENDYS, [("frosty", 1, "medium")]),
    ("bacanator", WENDYS, [("baconator", 1, None)]),  # a typo
    ("2 6 pc nuggets", WENDYS, [("nuggets", 2, "6 pc")]),
    ("chicken; side", WENDYS, [("chicken", 1, None), ("side", 1, None)]),
    ("2 whopper jr, 2 medium cokes", BK, [("whopper_jr", 2, None), ("coca_cola", 2, "medium")]),
    ("", BK, []),
    ("a regular big mac", MCD, [("big_mac", 1, None)]),  # one-size items have no size in a target
])
def test_read_items(text, chain, expected):
    assert items(text, chain) == expected


@pytest.mark.parametrize("text, chain, words", [
    ("pizza", MCD, 'couldn\'t find "pizza"'),
    ("cheese", MCD, "could be Quarter Pounder with Cheese, Cheeseburger"),
    ("large fries", BK, "come in: medium"),
    ("a large big mac", MCD, "come in: regular"),
    ("a dozen nuggets", MCD, "That's 12 items"),
    ("6 burgers, 5 drinks", WENDYS, "That's 11 items"),
    ("2", MCD, "doesn't say what food"),
    ("0 fries", MCD, "asks for none"),
])
def test_read_items_refuses(text, chain, words):
    with pytest.raises(questions.BadAnswer) as problem:
        questions.read_items(text, chain)
    assert words in str(problem.value)


# ------------------------------------------------- the LLM, then questions -

GOOD = json.dumps({"target": {"format_version": 1, "chain": "mcdonalds", "goal": "cheapest", "max_price_cents": None,
                              "min_calories": None, "max_calories": None, "unsupported": [],
                              "items": [{"item": "cheeseburger", "quantity": 2, "size": None, "add_ons": []}]}})


def test_understand_uses_the_llm_when_it_works():
    io = questions.ScriptedIO([])
    result = questions.understand("two cheeseburgers at mcdonalds", CHAINS, io, client=llm.ScriptedClient([GOOD]))
    assert result.how == "llm" and result.target.items[0].quantity == 2 and io.asked == []


@pytest.mark.parametrize("reason, words", [
    (llm.OFFLINE, "is the internet down?"), (llm.TIMEOUT, "within 10 seconds"), (llm.BAD_KEY, "turned down"),
    (llm.BUSY, "free limit"),
])
def test_understand_asks_questions_when_the_llm_cant_be_reached(reason, words):
    io = questions.ScriptedIO(["", "2 cheeseburgers", "", ""])
    client = llm.ScriptedClient([llm.LLMUnavailable(reason, "details for developers")])
    result = questions.understand("two cheeseburgers at mcdonalds", CHAINS, io, client=client)
    assert result.how == "questions" and words in io.told[0] and "step by step" in io.told[0]
    assert "details for developers" not in io.transcript
    assert result.target.chain == "mcdonalds"  # offered from the request, accepted with Enter
    assert result.target.to_dict() == json.loads(GOOD)["target"]


def test_understand_without_a_key():
    def no_key():
        raise llm.LLMUnavailable(llm.NO_KEY, "No LLM API key is set.")

    io = questions.ScriptedIO(["wendys", "frosty", "", ""])
    result = questions.understand("a frosty", CHAINS, io, make_client=no_key)
    assert result.how == "questions" and io.told[0].startswith("No LLM is set up")


def test_understand_asks_questions_when_the_replies_stay_wrong():
    io = questions.ScriptedIO(["", "2 cheeseburgers", "", ""])
    result = questions.understand("two cheeseburgers at mcdonalds", CHAINS, io,
                                  client=llm.ScriptedClient(["nope", "still nope"]))
    assert result.how == "questions" and io.told[0].startswith("I couldn't make sense of that request.")


def test_understand_passes_request_errors_through():
    reply_text = '{"error": "unknown_chain", "chain_text": "chick-fil-a"}'
    result = questions.understand("a chick-fil-a sandwich", CHAINS, questions.ScriptedIO([]),
                                  client=llm.ScriptedClient([reply_text]))
    assert result.how == "llm" and result.error.kind == "unknown_chain"


def test_understand_stopped():
    with pytest.raises(questions.Cancelled):
        questions.understand("fries", CHAINS, questions.ScriptedIO(["cancel"]),
                             client=llm.ScriptedClient([llm.LLMUnavailable(llm.OFFLINE, "x")]))


# ---------------------------------------------------------- the commands ---

@pytest.fixture
def loaded(monkeypatch):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: StartupReport(folder="x", chains=CHAINS))


def test_questions_command(loaded, capsys):
    io = questions.ScriptedIO(["mcdonalds", "2 cheeseburgers", "$6", ""])
    assert questions_command(io=io) == 0
    out = capsys.readouterr().out
    assert "Checked target (from the step-by-step questions):" in out and '"max_price_cents": 600' in out


def test_questions_command_stopped(loaded, capsys):
    io = questions.ScriptedIO(["cancel"])
    assert questions_command(io=io) == 2 and io.told[-1] == "Stopped."


def test_questions_command_with_an_unknown_session_chain(loaded, capsys):
    assert questions_command(session_chain="arbys", io=questions.ScriptedIO([])) == 2
    assert "arbys" in capsys.readouterr().err


def test_parse_switches_to_questions_without_internet(loaded, capsys):
    def offline(url, headers, body, timeout):
        raise OSError("Name or service not known")

    io = questions.ScriptedIO(["", "2 cheeseburgers, large fries", "", ""])
    code = parse_request("two cheeseburgers and a large fries at mcdonalds", environ={"GROQ_API_KEY": "gsk_x"},
                         transport=offline, io=io)
    captured = capsys.readouterr()
    assert code == 0
    assert "Couldn't reach Groq" in captured.err and "Switching to step-by-step questions" in captured.err
    assert io.told[0].startswith("I can't reach the LLM")
    assert "Checked target (from the step-by-step questions):" in captured.out
    target = json.loads(captured.out.split("questions):", 1)[1])
    assert target == Target.from_dict(SAMPLES["p03"]["expect"]["target"]).to_dict()


def test_questions_option_needs_no_internet(loaded, monkeypatch, capsys):
    answers = iter(["mcdonalds", "fries", "", ""])
    monkeypatch.setattr("builtins.input", lambda question: next(answers))
    assert main(["--questions"]) == 0
    assert '"item": "fries"' in capsys.readouterr().out


# ------------------------------------------------------- the real console -

def test_fit_keeps_short_lines_and_wraps_long_ones_with_their_indent():
    """Task 4.3: messages up to 115 characters were split mid-word by the
    80-column Windows terminal."""
    assert questions.fit("short") == ["short"]
    long = '  "a 4 piece nuggets with ranch" isn\'t a chain ComboBite covers. Pick a number, or one of: Wendy\'s.'
    lines = questions.fit(long)
    assert len(lines) == 2 and all(len(line) <= 80 for line in lines)
    assert lines[1].startswith("  ") and not lines[1].startswith("   ")
    assert " ".join(part.strip() for part in lines) == long.strip()


def test_the_console_fits_what_it_shows_and_leaves_room_to_answer(monkeypatch, capsys):
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt="": prompts.append(prompt) or "under 900")
    io = questions.ConsoleIO()
    io.tell("No LLM is set up, so I can't read requests in plain English. Let's do it step by step instead "
            '(type "cancel" to stop).')
    assert io.ask("3. Budget? (e.g. 10 or $8.50; Enter for none) ") == "under 900"
    assert io.ask('4. Calories? (e.g. "at least 800", "under 1200", "700-900"; Enter for none) ') == "under 900"
    assert io.ask("\n> ") == "under 900"
    shown = capsys.readouterr().out.splitlines()
    assert all(len(line) <= 80 for line in shown)
    # A short question is asked on its own line; a long one is shown, and the
    # answer goes on the next line under it.
    assert prompts == ["3. Budget? (e.g. 10 or $8.50; Enter for none) ", "   ", "> "]
    assert '4. Calories? (e.g. "at least 800", "under 1200", "700-900"; Enter for none)' in shown
    assert shown[-1] == ""  # the blank line before the "> " prompt


def test_a_long_question_wraps_under_itself(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": "fries")
    questions.ConsoleIO().ask('2. What do you want? (e.g. "2 cheeseburgers, large fries"; "menu" to see it; '
                              "Enter to skip) ")
    shown = capsys.readouterr().out.splitlines()
    assert shown == ['2. What do you want? (e.g. "2 cheeseburgers, large fries"; "menu" to see it;',
                     "   Enter to skip)"]


def test_the_console_treats_ctrl_z_as_the_end(monkeypatch, capsys):
    def ctrl_z(prompt=""):
        raise EOFError
    monkeypatch.setattr("builtins.input", ctrl_z)
    assert questions.ConsoleIO().ask("> ") is None

