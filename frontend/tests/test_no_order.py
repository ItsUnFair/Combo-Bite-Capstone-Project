"""Task 4.2 tests: no valid order, and missing calorie data.

The workbook's test: "run the impossible and missing-calorie targets from
3.6". Those four optimizer cases run through the real engine (when it's
built) and are checked line by line; the wording is also checked with engine
results of the same shape, so it's tested without the engine too."""

import json

import pytest

from combobite import display, engine
from combobite.target import Target

from chain_menus import BY_ID, ROOT, SAMPLE_CHAIN

CASES = {c["id"]: c for c in json.loads((ROOT / "tests" / "optimizer_cases.json").read_text(encoding="utf-8"))["cases"]}
MCD, WENDYS, TB = BY_ID["mcdonalds"], BY_ID["wendys"], BY_ID["taco_bell"]

needs_engine = pytest.mark.skipif(not any(p.is_file() for p in engine.engine_candidates()),
                                  reason="the C++ engine isn't built")


def run_case(case_id):
    target = Target.from_dict(CASES[case_id]["target"])
    data = ROOT / "data" / ("sample" if target.chain == "sample_burger" else "chains")
    chain = engine.start_up(data).chain(target.chain)
    result = engine.solve(target, data)
    if result["result"] == "no_valid_order":
        return display.no_order_lines(result, target, chain)
    return display.order_lines(result, chain) + display.calorie_note(result, chain)


# ------------------------------------------- the 3.6 targets, for real ----

@needs_engine
def test_1500_calories_for_5_dollars():
    assert run_case("mcd_1500_calories_for_5") == [
        "Nothing on this menu reaches 1,500 calories for $5.00 or less.",
        "Each of these drops one limit:",
        "  $3.59 over the budget: $8.59 for 1,540 calories",
        "    1 x 2 for $6 Mix & Match",
        "            2 x Big Mac",
        "    1 x large Coca-Cola",
        "  510 calories short: $5.00 for 990 calories",
        "    1 x $5 Meal Deal",
        "            McDouble, 4 pc Chicken McNuggets, small World Famous Fries, small",
        "            Coca-Cola",
    ]


@needs_engine
@pytest.mark.parametrize("case_id, item, price", [("sample_cookie_with_calorie_limit", "Chocolate Chip Cookie", "$1.19"),
                                                  ("wendys_double_stack_calorie_limit", "Double Stack", "$3.49")])
def test_an_item_with_no_calorie_data_and_a_calorie_limit(case_id, item, price):
    limit = CASES[case_id]["target"]["max_calories"]
    lines = run_case(case_id)
    assert lines[0] == f"Nothing on this menu gets you {item} with {limit:,} calories or fewer."
    assert " ".join(lines[1:3]) == ("1 item was left out of the search because the menu has no calorie data for "
                                    f"it: {item}.")
    assert lines[3] == "The calorie limit is what can't be met. The closest order without it:"
    assert lines[4] == f"  Without the calorie limit: {price}, calories unknown"
    assert lines[5] == f"    1 x {item}"


@needs_engine
def test_an_incomplete_calorie_total():
    assert run_case("sample_cookie_no_calorie_data") == [
        "Order this:", "  1 x small Soft Drink", "  1 x Chocolate Chip Cookie",
        "Total: $2.48, at least 150 calories",
        "Chocolate Chip Cookie has no calorie data, so the calorie total doesn't count",
        "it.",
    ]


@needs_engine
def test_items_left_out_of_a_search_that_found_an_order():
    target = Target.from_dict({"format_version": 1, "chain": "wendys", "items": [{"category": "burger"}],
                               "min_calories": 700})
    result = engine.solve(target)
    lines = display.order_lines(result, WENDYS) + display.calorie_note(result, WENDYS)
    assert " ".join(lines[-2:]) == ("1 item was left out of the search because the menu has no calorie data for it: "
                                    "Double Stack.")


@needs_engine
@pytest.mark.parametrize("case_id", ["mcd_1500_calories_for_5", "sample_cookie_with_calorie_limit",
                                     "wendys_double_stack_calorie_limit", "sample_cookie_no_calorie_data"])
def test_every_line_fits_80_columns_and_has_no_ids(case_id):
    lines = run_case(case_id)
    assert all(len(line) <= 80 for line in lines)
    assert "_" not in "\n".join(lines)


# ------------------------------------------------ which part can't be met -

def target(**fields):
    return Target.from_dict({"format_version": 1, **fields})


@pytest.mark.parametrize("fields, sentence", [
    (dict(chain="mcdonalds", max_price_cents=500, min_calories=1500),
     "Nothing on this menu reaches 1,500 calories for $5.00 or less."),
    (dict(chain="mcdonalds", min_calories=3000), "Nothing on this menu reaches 3,000 calories."),
    (dict(chain="taco_bell", items=[{"item": "crunchy_taco", "quantity": 2}], max_price_cents=100),
     "Nothing on this menu gets you 2 x Crunchy Taco for $1.00 or less."),
    (dict(chain="mcdonalds", items=[{"item": "big_mac"}], min_calories=500, max_calories=520),
     "Nothing on this menu gets you Big Mac with between 500 and 520 calories."),
    (dict(chain="mcdonalds", items=[{"item": "big_mac"}, {"category": "drink", "size": "large"}], max_calories=600,
          max_price_cents=800),
     "Nothing on this menu gets you Big Mac and any large drink with 600 calories or fewer for $8.00 or less."),
    (dict(chain="mcdonalds", min_calories=900, max_calories=950),
     "Nothing on this menu comes to between 900 and 950 calories."),
])
def test_cant_meet(fields, sentence):
    assert display.cant_meet(target(**fields), MCD if fields["chain"] == "mcdonalds" else TB) == sentence


ORDER = [{"item": "big_mac", "quantity": 1, "size": "regular"}]


def alt(dropped, **fields):
    return {"dropped": dropped, "total_cents": 599, "calories": 580, "calories_complete": True, "order": ORDER,
            **fields}


@pytest.mark.parametrize("alternative, heading", [
    (alt("budget", over_budget_cents=99), "  $0.99 over the budget: $5.99 for 580 calories"),
    (alt("min_calories", calories_short=420), "  420 calories short: $5.99 for 580 calories"),
    (alt("max_calories", calories_over=80), "  80 calories over the limit: $5.99 for 580 calories"),
    (alt("max_calories", calories=0, calories_complete=False), "  Without the calorie limit: $5.99, calories unknown"),
    (alt("calorie_limits", calories=300, calories_complete=False),
     "  Without the calorie limits: $5.99 for at least 300 calories"),
])
def test_each_alternative_says_how_far_it_misses(alternative, heading):
    lines = display.no_order_lines({"result": "no_valid_order", "nearest": [alternative]},
                                   target(chain="mcdonalds", max_price_cents=500), MCD)
    assert lines[2] == heading and lines[3] == "    1 x Big Mac"


@pytest.mark.parametrize("dropped, name", [("budget", "budget"), ("min_calories", "calorie minimum"),
                                           ("max_calories", "calorie limit"), ("calorie_limits", "calorie limits")])
def test_a_single_alternative_names_the_limit_that_cant_be_met(dropped, name):
    lines = display.no_order_lines({"result": "no_valid_order", "nearest": [alt(dropped)]},
                                   target(chain="mcdonalds", max_price_cents=500), MCD)
    assert lines[1] == f"The {name} is what can't be met. The closest order without it:"


def test_several_alternatives_each_drop_one_limit():
    lines = display.no_order_lines({"result": "no_valid_order", "nearest": [alt("budget", over_budget_cents=99),
                                                                            alt("min_calories", calories_short=5)]},
                                   target(chain="mcdonalds", max_price_cents=500, min_calories=585), MCD)
    assert lines[1] == "Each of these drops one limit:" and len([l for l in lines if l.startswith("  $") or
                                                                 l.startswith("  5 ")]) == 2


def test_no_alternatives_at_all():
    lines = display.no_order_lines({"result": "no_valid_order", "nearest": []},
                                   target(chain="mcdonalds", min_calories=900, max_calories=950), MCD)
    assert lines == ["Nothing on this menu comes to between 900 and 950 calories.",
                     "Dropping any one limit doesn't help either. Try asking for less."]


# ------------------------------------------------------ missing calories --

def test_how_many_were_left_out():
    one = display.left_out_line({"left_out": ["Double Stack"]})
    two = display.left_out_line({"left_out": ["Pepsi (small)", "Pepsi (large)"]})
    assert one == "1 item was left out of the search because the menu has no calorie data for it: Double Stack."
    assert two == ("2 items were left out of the search because the menu has no calorie data for them: "
                   "Pepsi (small) and Pepsi (large).")
    assert display.left_out_line({"left_out": []}) is None


def test_an_incomplete_total_names_the_items_by_size():
    result = {"result": "order", "total_cents": 498, "calories": 170, "calories_complete": False, "left_out": [],
              "order": [{"item": "fountain_drink", "quantity": 1, "size": "small"},
                        {"item": "crunchy_taco", "quantity": 1, "size": "regular"}]}
    note = " ".join(display.calorie_note(result, TB))
    assert note == "Pepsi (small) has no calorie data, so the calorie total doesn't count it."


def test_items_inside_a_deal_are_found_too():
    result = {"result": "order", "total_cents": 500, "calories": 300, "calories_complete": False, "left_out": [],
              "order": [{"bundle": "x", "quantity": 1, "contents": [{"item": "cookie", "size": "regular"},
                                                                     {"item": "classic_burger", "size": "regular"}]}]}
    assert display.calorie_note(result, SAMPLE_CHAIN)[0].startswith("Chocolate Chip Cookie has no calorie data")


def test_a_complete_total_has_no_note():
    assert display.calorie_note({"calories_complete": True, "left_out": [], "order": ORDER}, MCD) == []


def test_an_incomplete_total_without_names_still_says_why():
    result = {"calories_complete": False, "left_out": [], "order": ORDER}
    assert display.calorie_note(result, MCD) == [
        "Some items in this order have no calorie data, so the calorie total doesn't", "count them."]


def test_a_long_headline_wraps_under_80():
    """Task 4.3: parser sample q04 (two Whopper Jr. and two medium Cokes for
    $12) printed a 90-character "Nothing on this menu ..." line."""
    t = Target.from_dict({"format_version": 1, "chain": "burger_king", "max_price_cents": 1200,
                          "items": [{"item": "whopper_jr", "quantity": 2},
                                    {"item": "coca_cola", "quantity": 2, "size": "medium"}]})
    lines = display.no_order_lines({"result": "no_valid_order", "nearest": []}, t, BY_ID["burger_king"])
    assert lines[:2] == ["Nothing on this menu gets you 2 x Whopper Jr. and 2 x medium Coca-Cola for",
                         "$12.00 or less."]
    assert all(len(line) <= 80 for line in lines)


def test_a_miss_of_zero_or_less_is_never_shown_as_a_miss():
    """Task 4.3: "-1,360 calories short". Whatever the engine sends, only a
    real miss is described as one."""
    t = target(chain="wendys", min_calories=1450, max_price_cents=500)
    result = {"result": "no_valid_order", "nearest": [
        {"dropped": "min_calories", "calories_short": -1360, "total_cents": 2353, "calories": 2810,
         "calories_complete": True, "order": []},
        {"dropped": "budget", "over_budget_cents": 0, "total_cents": 500, "calories": 1500,
         "calories_complete": True, "order": []}]}
    text = "\n".join(display.no_order_lines(result, t, WENDYS))
    assert "-1,360" not in text and "$0.00 over" not in text
    assert "Without the calorie minimum: $23.53 for 2,810 calories" in text
    from combobite import explain
    assert not any("-" in s or "$0.00" in s for s in explain.nearest_sentences(result, t))

