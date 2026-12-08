"""Task 1.5 tests: the "Looking for" summary line.

The workbook's test is "check output for 6-8 different targets, including
ones with missing fields": EIGHT below, then every parser sample's target,
then the details (money, calories, wrapping)."""

import json

import pytest

from combobite import summary
from combobite.cli import ask_questions, parse_request
from combobite.engine import StartupReport
from combobite.questions import ScriptedIO
from combobite.target import Target

from chain_menus import CHAINS, ROOT, SAMPLE_CHAIN

SAMPLES = json.loads((ROOT / "tests" / "parser_samples.json").read_text(encoding="utf-8"))["samples"]


def target(**fields):
    return Target.from_dict({"format_version": 1, **fields})


def item(item_id, quantity=1, size=None, add_ons=()):
    return {"item": item_id, "quantity": quantity, "size": size, "add_ons": list(add_ons)}


def cat(category, quantity=1, size=None):
    return {"category": category, "quantity": quantity, "size": size}


EIGHT = [
    # 1. The use case's own example: no items.
    (dict(chain="mcdonalds", max_price_cents=1000, min_calories=600),
     "Looking for: McDonald's, $10.00 max, 600+ calories"),
    # 2. Items with quantity and size, no budget or calories.
    (dict(chain="mcdonalds", items=[item("cheeseburger", 2), item("fries", size="large")]),
     "Looking for: McDonald's, 2 x Cheeseburger, large World Famous Fries"),
    # 3. Budget only: the most food for the money.
    (dict(chain="taco_bell", goal="most_calories", max_price_cents=1000),
     "Looking for: Taco Bell, most calories for $10.00"),
    # 4. Categories, with a size on one, and a calorie range.
    (dict(chain="wendys", items=[cat("chicken"), cat("drink", size="large")], min_calories=700, max_calories=900),
     "Looking for: Wendy's, any chicken, any large drink, 700-900 calories"),
    # 5. No chain yet: only kinds of food.
    (dict(chain=None, items=[cat("burger"), cat("drink")]),
     "Looking for: any chain, any burger, any drink"),
    # 6. Only a maximum, with cents.
    (dict(chain="burger_king", items=[item("whopper")], max_price_cents=999, max_calories=800),
     "Looking for: Burger King, Whopper, $9.99 max, up to 800 calories"),
    # 7. Nothing but the chain (a customer picking one).
    (dict(chain="wendys"),
     "Looking for: Wendy's"),
    # 8. Sizes like "10 pc", and a meal's side and drink.
    (dict(chain="mcdonalds", items=[item("mcnuggets", size="10 pc"), cat("side"), cat("drink")],
          max_price_cents=1250),
     "Looking for: McDonald's, 10 pc Chicken McNuggets, any side, any drink, $12.50 max"),
]


@pytest.mark.parametrize("fields, line", EIGHT, ids=[f"target{i}" for i in range(1, 9)])
def test_eight_targets(fields, line):
    shown = summary.looking_for(target(**fields), CHAINS)
    assert " ".join(shown.split()) == line
    assert all(len(l) <= 80 for l in shown.split("\n"))


@pytest.mark.parametrize("sample", [s for s in SAMPLES if "target" in s["expect"]], ids=lambda s: s["id"])
def test_every_parser_sample_target_reads_well(sample):
    t = target(**sample["expect"]["target"])
    line = summary.looking_for(t, CHAINS)
    first, *rest = line.split("\n")
    assert first.startswith("Looking for: ") and all(len(l) <= 80 for l in line.split("\n"))
    assert all(l.startswith(" " * 13) for l in rest)
    text = " ".join(line.split())
    chain = next((c for c in CHAINS if c.id == t.chain), None)
    assert (chain.name if chain else "any chain") in text
    for entry in t.items:  # every item is named, with its quantity and size
        name = next(i["name"] for i in chain.items if i["id"] == entry.item) if entry.item else entry.category
        assert name in text
        if entry.quantity > 1:
            assert f"{entry.quantity} x " in text
        if entry.size:
            assert entry.size in text
    assert "_" not in text  # ids are always shown as names
    assert "None" not in text and "null" not in text  # missing fields are simply left out


# ---------------------------------------------------------------- money ----

@pytest.mark.parametrize("cents, text", [
    (1000, "$10.00"), (999, "$9.99"), (5, "$0.05"), (0, "$0.00"), (1250, "$12.50"), (123456, "$1,234.56"),
    (-150, "-$1.50"),
])
def test_money(cents, text):
    assert summary.money(cents) == text


def test_money_never_shows_floating_point_leftovers():
    # 0.1 + 0.2 style trouble can't happen: every cent amount from 0 to $100 formats exactly.
    for cents in range(0, 10_001):
        text = summary.money(cents)
        dollars, rest = text[1:].replace(",", "").split(".")
        assert len(rest) == 2 and int(dollars) * 100 + int(rest) == cents


@pytest.mark.parametrize("low, high, text", [
    (600, None, "600+ calories"), (None, 900, "up to 900 calories"), (700, 900, "700-900 calories"),
    (1500, 1500, "1,500 calories"), (1000, None, "1,000+ calories"), (None, None, None),
])
def test_calories(low, high, text):
    assert summary.calories(low, high) == text


# --------------------------------------------------------------- details ---

def test_add_ons_by_name():
    t = target(chain="sample_burger", items=[item("classic_burger", 2, add_ons=["add_cheese", "add_bacon"])])
    assert summary.looking_for(t, CHAINS + [SAMPLE_CHAIN]) == \
        "Looking for: Sample Burger Co., 2 x Classic Burger + Add Cheese + Add Bacon"


def test_without_menus_ids_are_shown_in_plain_words():
    t = target(chain="burger_king", items=[item("double_whopper", 2), cat("side", size="medium")])
    assert summary.looking_for(t) == "Looking for: burger king, 2 x double whopper, any medium side"


def test_most_calories_without_a_budget_still_reads():
    # Never reaches the engine (the reply checks refuse it), but the line copes.
    t = Target.from_dict({"format_version": 1, "chain": "wendys", "goal": "most_calories"})
    assert summary.looking_for(t, CHAINS) == "Looking for: Wendy's, most calories"


def test_long_lines_wrap_under_the_first_item():
    t = target(chain="mcdonalds", items=[item("big_mac", 2), item("fries", size="large"),
                                          item("mcnuggets", size="10 pc"), item("coca_cola", size="large")],
               max_price_cents=2000, min_calories=1500)
    line = summary.looking_for(t, CHAINS)
    assert line.split("\n") == [
        "Looking for: McDonald's, 2 x Big Mac, large World Famous Fries,",
        "             10 pc Chicken McNuggets, large Coca-Cola, $20.00 max,",
        "             1,500+ calories",
    ]
    assert " ".join(line.split()) == ("Looking for: McDonald's, 2 x Big Mac, large World Famous Fries, 10 pc Chicken "
                                      "McNuggets, large Coca-Cola, $20.00 max, 1,500+ calories")


def test_lines_break_between_parts_never_inside_one():
    t = target(chain="mcdonalds", items=[item("mcnuggets", size="10 pc"), cat("side"), cat("drink")],
               max_price_cents=1250)
    assert summary.looking_for(t, CHAINS) == ("Looking for: McDonald's, 10 pc Chicken McNuggets, any side, any drink,\n"
                                              "             $12.50 max")


def test_a_part_too_long_for_a_line_is_wrapped_by_words():
    t = target(chain="mcdonalds", items=[item("very_" * 20 + "long")])
    lines = summary.looking_for(t, CHAINS).split("\n")
    assert all(len(l) <= 80 for l in lines) and len(lines) >= 2


def test_the_width_can_change():
    t = target(chain="mcdonalds", items=[item("cheeseburger", 2)])
    assert "\n" in summary.looking_for(t, CHAINS, width=30)
    assert "\n" not in summary.looking_for(t, CHAINS, width=200)


# -------------------------------------------------------------- printed ---

@pytest.fixture
def loaded(monkeypatch):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: StartupReport(folder="x", chains=CHAINS))


def test_questions_print_the_line_above_the_target(loaded, capsys):
    io = ScriptedIO(["mcdonalds", "2 cheeseburgers, large fries", "$12", "at least 600"])
    assert ask_questions(io=io) == 0
    out = capsys.readouterr().out
    line = "Looking for: McDonald's, 2 x Cheeseburger, large World Famous Fries, $12.00 max, 600+ calories"
    assert line in " ".join(out.split()) and out.index("Looking for:") < out.index("Checked target")


def test_parse_prints_the_line_then_what_was_ignored(loaded, capsys):
    reply = json.dumps({"target": {"format_version": 1, "chain": "taco_bell", "goal": "cheapest",
                                   "max_price_cents": None, "min_calories": None, "max_calories": None,
                                   "items": [{"category": "burrito", "quantity": 1, "size": None, "add_ons": []}],
                                   "unsupported": ["vegetarian"]}})

    def groq(url, headers, body, timeout):
        data = {"model": "m", "choices": [{"message": {"content": reply}, "finish_reason": "stop"}]}
        return 200, json.dumps(data).encode()

    assert parse_request("a vegetarian burrito at taco bell", environ={"GROQ_API_KEY": "gsk_x"}, transport=groq) == 0
    out = capsys.readouterr().out
    line = "Looking for: Taco Bell, any burrito"
    note = "I can't filter by ingredients or diets, so 'vegetarian' was ignored."
    assert out.index(line) < out.index(note) < out.index("Checked target:")
