"""Task 1.4 tests: an item the chain doesn't sell.

The workbook's test: "run 3-4 mismatched requests and check both yes and no
answers". Each runs as a whole session with prepared answers, a scripted LLM
and a pretend solver."""

import json

import pytest

from combobite import llm
from combobite.engine import StartupReport
from combobite.questions import ScriptedIO
from combobite.session import Session, closest_category

from chain_menus import BY_ID, CHAINS

REPORT = StartupReport(folder="data/chains", chains=CHAINS)
ORDER = {"result": "order", "total_cents": 649, "calories": 600, "calories_complete": True,
         "all_single_items": True, "savings_cents": 0, "separately_cents": 649,
         "order": [{"item": "baconator", "quantity": 1, "size": "regular"}]}


def not_sold(chain, item_text, fallback=None):
    return json.dumps({"error": "item_not_on_menu", "chain": chain, "item_text": item_text,
                       "fallback_category": fallback})


def target_reply(chain, items=(), **fields):
    t = {"format_version": 1, "chain": chain, "goal": "cheapest", "max_price_cents": None, "min_calories": None,
         "max_calories": None, "items": list(items), "unsupported": []}
    t.update(fields)
    return json.dumps({"target": t})


def cat(category, quantity=1):
    return {"category": category, "quantity": quantity, "size": None, "add_ons": []}


class Solver:
    def __init__(self):
        self.targets = []

    def __call__(self, target, data_folder):
        self.targets.append(target)
        return ORDER


def session(lines, replies):
    io = ScriptedIO(list(lines))
    client = llm.ScriptedClient(list(replies))
    solver = Solver()
    Session(REPORT, io, solver=solver, make_client=lambda: client).run()
    return io, client, solver


# ------------------------------------------------ the workbook's 4 requests -

MISMATCHED = [
    # request, the LLM's reply, the chain, the category offered
    ("a Big Mac at Wendy's", not_sold("wendys", "Big Mac", "burger"), "wendys", "burger"),
    ("a frosty at mcdonalds", not_sold("mcdonalds", "Frosty", "dessert"), "mcdonalds", "dessert"),
    ("a McCrispy from BK", not_sold("burger_king", "McCrispy", "chicken"), "burger_king", "chicken"),
    ("2 baconators at taco bell", not_sold("taco_bell", "Baconator", "burger"), "taco_bell", None),
]


@pytest.mark.parametrize("request_text, reply, chain_id, category", MISMATCHED, ids=["bigmac", "frosty", "mccrispy",
                                                                                      "baconator"])
def test_yes_searches_the_category(request_text, reply, chain_id, category):
    chain = BY_ID[chain_id]
    swapped = target_reply(chain_id, [cat(category)]) if category else None
    lines = [request_text, "yes"] if category else [request_text, "help"]  # no question when nothing's offered
    io, client, solver = session(lines, [reply] + ([swapped] if swapped else []))
    told = io.transcript
    item = json.loads(reply)["item_text"]
    assert f"{chain.name} doesn't sell {item}." in told
    if category is None:
        # Taco Bell has no burgers: nothing to offer, and nothing searched.
        assert "It has nothing like it either (its menu has: taco, burrito, specialty, side, drink, dessert)." in told
        assert "Search for" not in told and solver.targets == [] and "Some examples:" in told
        return
    assert f"Search for any {category} at {chain.name} instead? (yes/no) " in io.asked
    again = client.calls[1]["messages"][0]["content"]
    assert f"{request_text} ... make that any {category} instead of the {item}, at {chain.name}" in again
    assert solver.targets[0].chain == chain_id and solver.targets[0].items[0].category == category
    assert f"Looking for: {chain.name}, any {category}" in told


@pytest.mark.parametrize("request_text, reply, chain_id, category", MISMATCHED[:3], ids=["bigmac", "frosty",
                                                                                         "mccrispy"])
@pytest.mark.parametrize("answer", ["no", "n", "Nope", ""])
def test_no_searches_nothing(request_text, reply, chain_id, category, answer):
    io, client, solver = session([request_text, answer, "help"], [reply])
    told = io.transcript
    assert "OK. Ask for something else whenever you're ready." in told
    assert len(client.calls) == 1 and solver.targets == []
    assert "Some examples:" in told  # back at the prompt


def test_an_unclear_answer_is_asked_again():
    io, client, solver = session(["a Big Mac at Wendy's", "maybe", "Yes."],
                                 [not_sold("wendys", "Big Mac", "burger"), target_reply("wendys", [cat("burger")])])
    assert 'Please answer "yes" or "no".' in io.transcript and len(solver.targets) == 1


def test_end_of_input_is_no():
    io, client, solver = session(["a Big Mac at Wendy's"], [not_sold("wendys", "Big Mac", "burger")])
    assert solver.targets == [] and io.told[-1] == "Bye!"


def test_the_rest_of_the_request_is_kept():
    swapped = target_reply("wendys", [cat("burger", 2), {"item": "fries", "quantity": 1, "size": "large",
                                                         "add_ons": []}], max_price_cents=1200)
    io, client, solver = session(["2 big macs and a large fries at wendys under $12", "y"],
                                 [not_sold("wendys", "big macs", "burger"), swapped])
    target = solver.targets[0]
    assert target.max_price_cents == 1200 and [e.item or e.category for e in target.items] == ["burger", "fries"]


def test_two_items_not_sold_are_asked_about_one_at_a_time():
    io, client, solver = session(
        ["a big mac and a mcflurry at wendys", "yes", "yes"],
        [not_sold("wendys", "Big Mac", "burger"), not_sold("wendys", "McFlurry", "dessert"),
         target_reply("wendys", [cat("burger"), cat("dessert")])])
    assert io.asked.count("Search for any burger at Wendy's instead? (yes/no) ") == 1
    assert io.asked.count("Search for any dessert at Wendy's instead? (yes/no) ") == 1
    assert len(solver.targets) == 1


def test_swaps_stop_after_three():
    replies = [not_sold("wendys", "Big Mac", "burger")] * 4
    io, client, solver = session(["a big mac at wendys", "yes", "yes", "yes", "help"], replies)
    assert len(client.calls) == 4 and solver.targets == []
    assert "Wendy's doesn't sell Big Mac either. Try your request again in other words." in io.transcript


# ------------------------------------------------------- the lookup -------

@pytest.mark.parametrize("item_text, chain_id, llm_guess, category", [
    ("Big Mac", "wendys", None, "burger"),          # McDonald's item: a lookup
    ("big macs", "wendys", None, "burger"),         # plural
    ("Frosty", "mcdonalds", None, "dessert"),       # a whole word in "Chocolate Frosty"
    ("McCrispy", "burger_king", None, "chicken"),
    ("Whopper", "taco_bell", "burger", None),       # Taco Bell has no burger category
    ("Crunchwrap", "wendys", "burger", None),       # a Taco Bell specialty: the lookup beats the LLM's guess
    ("Mountain Dew", "mcdonalds", "drink", "drink"),  # on no menu: the LLM's guess
    ("pizza", "wendys", None, None),
    ("pizza", "wendys", "pizza", None),             # a guess the chain doesn't have
])
def test_closest_category(item_text, chain_id, llm_guess, category):
    assert closest_category(item_text, BY_ID[chain_id], CHAINS, llm_guess) == category


def test_every_item_has_a_category_so_the_lookup_never_guesses():
    for chain in CHAINS:
        for item in chain.items:
            assert item["category"] in chain.categories
            # Each item, asked for at every other chain, finds its own category there if that chain has it.
            for other in CHAINS:
                expected = item["category"] if item["category"] in other.categories else None
                assert closest_category(item["name"], other, CHAINS, "nonsense") == expected, (item, other.id)
