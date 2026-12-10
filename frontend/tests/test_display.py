"""Task 4.1 tests: the recommended order, the way it's placed.

The workbook's test: "check the output for a combo, a bundle, separate items
and a mix". Each is checked line by line with an engine result of the same
shape, and again with the real engine when it's built. Every line must stay
under 80 characters (the default Windows terminal)."""

import json

import pytest

from combobite import display, engine
from combobite.target import Target

from chain_menus import BY_ID, SAMPLE_CHAIN

MCD, BK, TB = BY_ID["mcdonalds"], BY_ID["burger_king"], BY_ID["taco_bell"]


def result(order, total=1000, calories=1000, complete=True):
    return {"result": "order", "order": order, "total_cents": total, "calories": calories,
            "calories_complete": complete}


def single(item, quantity=1, size="regular", add_ons=None):
    entry = {"item": item, "quantity": quantity, "size": size}
    if add_ons:
        entry["add_ons"] = add_ons
    return entry


def part(item, role="pick", size="regular", add_ons=None):
    p = {"role": role, "item": item, "size": size}
    if add_ons:
        p["add_ons"] = add_ons
    return p


WHOPPER_MEAL = {"combo": "whopper_meal", "upsize": None, "quantity": 1, "contents": [
    part("whopper", "main"), part("fries", "side", "medium"), part("coca_cola", "drink", "medium")]}
TWO_FOR_SIX = {"bundle": "two_for_six", "quantity": 1, "contents": [part("big_mac"), part("big_mac")]}


# ------------------------------------------------- the workbook's four ----

def test_a_combo():
    lines = display.order_lines(result([WHOPPER_MEAL], 1199, 1180), BK)
    assert lines == ["Order this:",
                     "  1 x Whopper Meal",
                     "          Whopper, medium Classic Fries, medium Coca-Cola",
                     "Total: $11.99, 1,180 calories"]


def test_a_bundle():
    lines = display.order_lines(result([TWO_FOR_SIX], 600, 1180), MCD)
    assert lines == ["Order this:", "  1 x 2 for $6 Mix & Match", "          2 x Big Mac",
                     "Total: $6.00, 1,180 calories"]


def test_separate_items():
    lines = display.order_lines(result([single("cheeseburger", 2), single("coca_cola", size="small")], 428, 500), MCD)
    assert lines == ["Order this:", "  2 x Cheeseburger", "  1 x small Coca-Cola", "Total: $4.28, 500 calories"]


def test_separate_items_are_in_menu_order_not_the_engines():
    """Task 4.3: the engine lists single items by id, which put "Coca-Cola"
    before the food. They're shown in menu order: food, sides, drinks, desserts."""
    order = [single("apple_pie"), single("coca_cola", size="large"), single("fries", size="small"), single("mcchicken")]
    lines = display.order_lines(result(order, 1000, 1500), MCD)
    assert lines[1:5] == ["  1 x McChicken", "  1 x small World Famous Fries", "  1 x large Coca-Cola",
                          "  1 x Baked Apple Pie"]


def test_add_ons_are_in_menu_order():
    """Task 4.3: the engine sorted add-ons by id ("Add Bacon + Add Cheese");
    they follow the menu, the same as the "Looking for" line."""
    sample = SAMPLE_CHAIN
    burger = single("cheeseburger", 2)
    burger["add_ons"] = ["add_bacon", "add_cheese"]
    assert display.order_lines(result([burger], 876, 880), sample)[1] == "  2 x Cheeseburger + Add Cheese + Add Bacon"


def test_a_mix_puts_the_deals_first():
    order = [single("nuggets", size="4 pc"), WHOPPER_MEAL]
    lines = display.order_lines(result(order, 1408, 1550), BK)
    assert lines == ["Order this:",
                     "  1 x Whopper Meal",
                     "          Whopper, medium Classic Fries, medium Coca-Cola",
                     "  1 x 4 pc Crown Nuggets",
                     "Total: $14.08, 1,550 calories"]


# ------------------------------------------------------------ details ----

def test_an_upsized_combo_says_the_size_first():
    meal = {"combo": "big_mac_meal", "upsize": "large", "quantity": 2, "contents": [
        part("big_mac", "main"), part("fries", "side", "large"), part("coca_cola", "drink", "large")]}
    assert display.order_lines(result([meal]), MCD)[1:3] == [
        "  2 x large Big Mac Meal", "          Big Mac, large World Famous Fries, large Coca-Cola"]


def test_add_ons_on_a_single_and_inside_a_deal():
    order = [single("classic_burger", 2, add_ons=["add_cheese", "add_bacon"]),
             {"bundle": "two_for_six", "quantity": 1,
              "contents": [part("classic_burger", add_ons=["add_cheese"]), part("classic_burger")]}]
    lines = display.order_lines(result(order), SAMPLE_CHAIN)
    assert lines[1:4] == ["  1 x 2 for $6 Mix & Match",
                          "          Classic Burger + Add Cheese, Classic Burger",
                          "  2 x Classic Burger + Add Cheese + Add Bacon"]


def test_the_same_things_inside_a_deal_are_counted():
    four = {"bundle": "x", "quantity": 1, "contents": [part("cheeseburger")] * 3 + [part("fries", size="small")]}
    assert display.order_lines(result([four]), MCD)[2] == "          3 x Cheeseburger, small World Famous Fries"


def test_regular_is_never_shown_but_other_sizes_are():
    lines = display.order_lines(result([single("big_mac"), single("mcnuggets", size="10 pc")]), MCD)
    assert lines[1:3] == ["  1 x Big Mac", "  1 x 10 pc Chicken McNuggets"]


def test_quantities_line_up():
    lines = display.order_lines(result([single("crunchy_taco", 10), single("fountain_drink", 1)]), TB)
    assert lines[1:3] == ["  10 x Crunchy Taco", "   1 x Pepsi"]


def test_missing_calorie_data_marks_the_total():
    assert display.order_lines(result([single("big_mac")], 599, 550, complete=False), MCD)[-1] == \
        "Total: $5.99, at least 550 calories"


def test_without_a_menu_ids_are_shown_in_plain_words():
    assert display.order_lines(result([single("double_whopper", 2)]), None)[1] == "  2 x double whopper"


def test_long_names_wrap_under_themselves_within_80_columns():
    long_item = "bacon_" * 18 + "burger"
    deal = {"combo": "mega_" * 15 + "meal", "upsize": None, "quantity": 1,
            "contents": [part(long_item), part(long_item, size="large"), part("coca_cola")]}
    lines = display.order_lines(result([deal, single(long_item, 3)]), MCD)
    assert all(len(line) <= 80 for line in lines)
    name_lines = [l for l in lines if l.startswith("      ") and not l.startswith("          ")]
    assert name_lines  # wrapped name lines sit under the name, not under the count
    assert lines[-1].startswith("Total:")


def test_width_can_be_narrower():
    lines = display.order_lines(result([WHOPPER_MEAL]), BK, width=40)
    assert all(len(line) <= 40 for line in lines) and len(lines) > 4


# ------------------------------------------------- with the real engine --

needs_engine = pytest.mark.skipif(not any(p.is_file() for p in engine.engine_candidates()),
                                  reason="the C++ engine isn't built")


def solved(target, data=engine.DEFAULT_DATA_FOLDER):
    t = Target.from_dict({"format_version": 1, **target})
    report = engine.start_up(data)
    return display.order_lines(engine.solve(t, data), report.chain(t.chain))


@needs_engine
@pytest.mark.parametrize("target, kinds", [
    ({"chain": "burger_king", "items": [{"item": "whopper"}, {"category": "side"}, {"category": "drink"}]}, "combo"),
    ({"chain": "mcdonalds", "items": [{"item": "big_mac", "quantity": 2}]}, "bundle"),
    ({"chain": "mcdonalds", "items": [{"item": "cheeseburger"}, {"item": "coca_cola"}]}, "singles"),
    ({"chain": "burger_king", "items": [{"item": "whopper"}, {"category": "side"}, {"category": "drink"}],
      "min_calories": 1400}, "mix"),
])
def test_real_results(target, kinds):
    lines = solved(target)
    assert lines[0] == "Order this:" and lines[-1].startswith("Total: $")
    assert all(len(line) <= 80 for line in lines)
    assert "_" not in "\n".join(lines)  # names, never ids
    deals = [l for l in lines if l.startswith("          ")]
    singles = [l for l in lines[1:-1] if l.startswith("  ") and not l.startswith("          ")]
    if kinds == "singles":
        assert not deals and len(singles) == 2
    elif kinds == "mix":
        assert deals and len(singles) >= 2
    else:
        assert deals


def test_a_total_with_no_calorie_data_at_all_says_unknown():
    # A small Pepsi at Taco Bell has no calorie data: not "at least 0 calories".
    assert display.total_line({"total_cents": 299, "calories": 0, "calories_complete": False}) == \
        "Total: $2.99, calories unknown"


def test_a_search_that_stopped_early_says_so():
    """Task 4.3: the engine's "gave_up" (its work limit) was never shown."""
    assert display.gave_up_lines(result([single("big_mac")])) == []
    stopped = dict(result([single("big_mac")]), gave_up=True)
    lines = display.gave_up_lines(stopped)
    assert " ".join(lines) == ("I stopped searching after a few seconds to keep it quick, so there may be a better "
                               "order than this one.")
    assert all(len(line) <= 80 for line in lines)
    nothing = {"result": "no_valid_order", "gave_up": True}
    assert "I can't say whether an order fits" in " ".join(display.gave_up_lines(nothing))
