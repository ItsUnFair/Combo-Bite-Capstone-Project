"""Task 1.3 tests: picking the chain and remembering it.

The workbook's test: "try no chain, a bad number, an unknown chain, two
chains, and switching chains mid-session". Each is a whole session with
prepared answers and a scripted LLM; the search is a pretend solver."""

import json

import pytest

from combobite import llm
from combobite.engine import StartupReport
from combobite.questions import ScriptedIO
from combobite.session import Session

from chain_menus import CHAINS

REPORT = StartupReport(folder="data/chains", chains=CHAINS)
ORDER = {"result": "order", "total_cents": 500, "calories": 900, "calories_complete": True,
         "all_single_items": True, "savings_cents": 0, "separately_cents": 500,
         "order": [{"item": "fries", "quantity": 1, "size": "regular"}]}


def target_reply(chain, items=(), **fields):
    t = {"format_version": 1, "chain": chain, "goal": "cheapest", "max_price_cents": None, "min_calories": None,
         "max_calories": None, "items": list(items), "unsupported": []}
    t.update(fields)
    return json.dumps({"target": t})


def item(item_id, quantity=1, size=None):
    return {"item": item_id, "quantity": quantity, "size": size, "add_ons": []}


def cat(category, quantity=1, size=None):
    return {"category": category, "quantity": quantity, "size": size, "add_ons": []}


class Solver:
    def __init__(self):
        self.targets = []

    def __call__(self, target, data_folder):
        self.targets.append(target)
        return ORDER


def session(lines, replies=(), chain=None):
    io = ScriptedIO(list(lines))
    client = llm.ScriptedClient(list(replies))
    solver = Solver()
    s = Session(REPORT, io, solver=solver, make_client=lambda: client, chain=chain)
    s.run()
    return s, io, client, solver


# ------------------------------------------------------------ no chain -----

def test_no_chain_shows_a_numbered_list_and_the_pick_is_used():
    s, io, _, solver = session(["a burger and a drink", "2"], [target_reply(None, [cat("burger"), cat("drink")])])
    told = io.told
    start = told.index("Which chain should I look at?")
    assert told[start + 1:start + 5] == ["  1. Burger King", "  2. McDonald's", "  3. Taco Bell", "  4. Wendy's"]
    assert io.asked[1] == "Pick a number or name (Enter to cancel): "
    assert solver.targets[0].chain == "mcdonalds" and s.chain == "mcdonalds"
    assert "Looking for: McDonald's, any burger, any drink" in told


@pytest.mark.parametrize("answer, chain_id", [("Wendy's", "wendys"), ("BK", "burger_king"),
                                              ("mickey d's", "mcdonalds"), ("  3 ", "taco_bell")])
def test_the_pick_can_be_a_name_or_nickname(answer, chain_id):
    s, _, _, solver = session(["a drink", answer], [target_reply(None, [cat("drink")])])
    assert solver.targets[0].chain == chain_id


def test_a_bad_number_is_asked_again():
    s, io, _, solver = session(["a burger", "7", "0", "chick-fil-a", "1"], [target_reply(None, [cat("burger")])])
    told = io.transcript
    assert told.count("Pick a number from 1 to 4.") == 2
    assert "\"chick-fil-a\" isn't a chain ComboBite covers" in told
    assert solver.targets[0].chain == "burger_king"


def test_enter_at_the_list_cancels():
    s, io, _, solver = session(["a burger", "", "help"], [target_reply(None, [cat("burger")])])
    assert "OK, never mind." in io.transcript and solver.targets == [] and s.chain is None
    assert "How to ask" in io.transcript  # back at the prompt right away


def test_a_chain_without_that_kind_of_food_is_refused():
    # Taco Bell has tacos, McDonald's doesn't.
    s, io, _, solver = session(["two tacos", "2", "3"], [target_reply(None, [cat("taco", 2)])])
    assert "McDonald's doesn't have any taco. Pick another chain." in io.transcript
    assert solver.targets[0].chain == "taco_bell"


def test_a_size_the_chain_doesnt_have_is_refused():
    # Burger King's nuggets come in 8 pc; McDonald's don't.
    s, io, _, solver = session(["8 piece chicken", "2", "1"], [target_reply(None, [cat("chicken", size="8 pc")])])
    told = io.transcript
    assert "McDonald's can't do that: no chicken at McDonald's comes in \"8 pc\"" in told
    assert "Pick another chain." in told
    assert solver.targets[0].chain == "burger_king" and solver.targets[0].items[0].size == "8 pc"


# -------------------------------------------------------- unknown chain ----

def test_an_unknown_chain_lists_the_chains_covered():
    _, io, _, solver = session(["spicy chicken sandwich from chick-fil-a"],
                               ['{"error": "unknown_chain", "chain_text": "Chick-fil-A"}'])
    told = io.told
    assert "I don't have a menu for Chick-fil-A. I plan an order for one chain at a time," in told
    start = told.index("and these are the chains I have menus for:")
    assert told[start + 1:start + 5] == ["  1. Burger King", "  2. McDonald's", "  3. Taco Bell", "  4. Wendy's"]
    assert "Try your request again with one of them." in told and solver.targets == []


# ----------------------------------------------------------- two chains ----

TWO = '{"error": "multiple_chains", "chains": ["mcdonalds", "wendys"]}'


def test_two_chains_offers_a_choice_and_reads_the_request_again_for_it():
    s, io, client, solver = session(["cheapest burger at mcdonalds or wendys", "2"],
                                    [TWO, target_reply("wendys", [cat("burger")])])
    told = io.told
    assert "I plan an order for one chain at a time, so I can't look at McDonald's and Wendy's together. " \
           "Which one?" in told
    assert "  1. McDonald's" in told and "  2. Wendy's" in told and "  3. Taco Bell" not in told
    again = client.calls[1]["messages"][0]["content"]
    assert "cheapest burger at mcdonalds or wendys ... actually, just Wendy's" in again
    assert solver.targets[0].chain == "wendys" and s.chain == "wendys"


def test_two_chains_only_the_ones_named_can_be_picked():
    _, io, _, _ = session(["burger at mcdonalds or wendys", "Burger King", "mcdonalds"],
                          [TWO, target_reply("mcdonalds", [cat("burger")])])
    assert "isn't a chain ComboBite covers" in io.transcript  # Burger King isn't one of the two


def test_two_chains_cancelled():
    _, io, client, solver = session(["burger at mcdonalds or wendys", "", "help"], [TWO])
    assert "OK, never mind." in io.transcript and len(client.calls) == 1 and solver.targets == []
    assert "How to ask" in io.transcript


def test_two_chains_again_after_picking_gives_up():
    _, io, client, solver = session(["burger at mcdonalds or wendys", "1"], [TWO, TWO])
    assert "Try your request again with just one of them." in io.transcript
    assert len(client.calls) == 2 and solver.targets == []


# --------------------------------------------------- remembering the chain -

def test_the_chain_is_kept_until_another_is_named():
    s, io, client, solver = session(
        ["two cheeseburgers at mcdonalds", "a large fries", "a baconator at wendys", "a frosty"],
        [target_reply("mcdonalds", [item("cheeseburger", 2)]),
         target_reply(None, [item("fries", size="large")]),  # the reply checks fill in the session chain
         target_reply("wendys", [item("baconator")]),
         target_reply(None, [item("frosty")])])
    assert [t.chain for t in solver.targets] == ["mcdonalds", "mcdonalds", "wendys", "wendys"]
    assert io.transcript.count("Switching to Wendy's.") == 1
    messages = [c["messages"][0]["content"].split("\n")[0] for c in client.calls]
    assert messages == ["Session chain: none", "Session chain: mcdonalds (McDonald's)",
                        "Session chain: mcdonalds (McDonald's)", "Session chain: wendys (Wendy's)"]


def test_naming_only_a_chain_switches_without_searching():
    s, io, _, solver = session(["wendys", "a frosty"], [target_reply("wendys"), target_reply(None, [item("frosty")])])
    assert "OK, Wendy's. What would you like?" in io.transcript
    assert len(solver.targets) == 1 and solver.targets[0].chain == "wendys"


def test_switching_by_name_says_so():
    s, io, _, _ = session(["taco bell"], [target_reply("taco_bell")], chain="mcdonalds")
    assert "Switching to Taco Bell." in io.transcript and s.chain == "taco_bell"


# ------------------------------------------------------- the chains word --

def test_chains_lists_them_and_switches():
    s, io, _, _ = session(["chains", "4"], chain="mcdonalds")
    told = io.told
    assert "I'm looking at McDonald's. The chains I have menus for:" in told
    assert "  2. McDonald's  (current)" in told
    assert "OK, Wendy's. What would you like?" in told and s.chain == "wendys"


def test_chains_with_enter_keeps_the_chain():
    s, io, _, _ = session(["chains", "", "help"], chain="mcdonalds")
    assert s.chain == "mcdonalds" and "OK," not in io.transcript and "How to ask" in io.transcript


def test_chains_picking_the_current_one_says_so():
    """Task 4.3: picking the chain already in use printed nothing at all."""
    s, io, _, _ = session(["chains", "2"], chain="mcdonalds")
    assert "Staying with McDonald's. What would you like?" in io.told and s.chain == "mcdonalds"


def test_chains_before_any_is_picked():
    s, io, _, _ = session(["CHAINS", "bk"])
    assert "The chains I have menus for:" in io.told and s.chain == "burger_king"


def test_help_mentions_the_chains_word():
    _, io, _, _ = session(["help"])
    assert "  chains   list the chains by number, or switch to another one" in io.told
