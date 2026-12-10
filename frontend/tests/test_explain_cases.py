"""Task 5.2 tests: the explanation's special cases and the price notice.

The workbook's test: "one target for each case". Each case uses an optimizer
case that produces it, through the real engine when it's built, and the
wording is also checked without the engine."""

import json

import pytest

from combobite import engine, explain
from combobite.display import Names
from combobite.target import Target

from chain_menus import BY_ID, ROOT

CASES = {c["id"]: c for c in json.loads((ROOT / "tests" / "optimizer_cases.json").read_text(encoding="utf-8"))["cases"]}
needs_engine = pytest.mark.skipif(not any(p.is_file() for p in engine.engine_candidates()),
                                  reason="the C++ engine isn't built")
MCD = BY_ID["mcdonalds"]
NOTICE = ["McDonald's prices were last checked on October 25, 2026. Prices vary by location",
          "and don't include tax, so the total at the register may differ."]
_REPORT = {}


def solve_case(case_id):
    target = Target.from_dict(CASES[case_id]["target"])
    report = _REPORT.setdefault("chains", engine.start_up())
    return engine.solve(target), target, report.chain(target.chain)


# ----------------------------------------------- one target for each case -

@needs_engine
def test_no_combo_helps():
    result, target, chain = solve_case("mcd_cheapest_burger_and_drink")
    sentences = explain.why_sentences(result, target, chain)
    assert sentences[0] == "No combo or deal helps here; ordering these separately is cheapest."
    assert not any("saves you" in s for s in sentences)


@needs_engine
def test_only_one_valid_order_has_no_next_best_line():
    result, target, chain = solve_case("tb_drink_under_300_calories")
    assert result["next_best"] is None
    lines = explain.why_lines(result, target, chain)
    assert not any("next-best" in line for line in lines)
    assert lines[-1].endswith("the total at the register may differ.")


@needs_engine
def test_an_equal_price_order():
    result, target, chain = solve_case("mcd_600_calories_under_10")
    assert explain.equal_price_sentence(result, Names(chain)) == (
        "Another order costs the same ($4.78): large Coca-Cola and Baked Apple Pie, ordered separately. Both are "
        "the same number of things to order, so either works.")


@needs_engine
def test_an_equal_price_pick_inside_a_deal():
    result, target, chain = solve_case("mcd_calorie_goal_extra_sandwich")
    assert explain.equal_price_sentence(result, Names(chain)) == (
        "The 2 for $6 Mix & Match could hold a Big Mac and a Quarter Pounder with Cheese instead, for the same "
        "price; pick whichever you like.")


@needs_engine
def test_nearest_alternatives_say_which_limit_and_how_far():
    result, target, chain = solve_case("mcd_1500_calories_for_5")
    assert explain.nearest_sentences(result, target) == [
        "The first order meets everything else but goes $3.59 over your $5.00 budget.",
        "The second order is the most food $5.00 buys, 510 calories short of the 1,500 you asked for."]
    lines = explain.nearest_lines(result, target, chain)
    assert lines[0] == "Why these orders:" and lines[-2:] == NOTICE


@needs_engine
def test_a_nearest_alternative_with_unknown_calories():
    result, target, chain = solve_case("wendys_double_stack_calorie_limit")
    assert explain.nearest_sentences(result, target) == [
        "That order drops the calorie limit, so its calories can't be checked: the menu has no calorie data for "
        "some of it."]


@needs_engine
def test_the_price_notice_ends_every_explanation():
    for case_id, case in CASES.items():
        target = Target.from_dict(case["target"])
        if target.chain == "sample_burger":
            continue
        result = engine.solve(target)
        chain = _REPORT.setdefault("chains", engine.start_up()).chain(target.chain)
        if result["result"] == "order":
            lines = explain.why_lines(result, target, chain)
        elif result["result"] == "no_valid_order":
            lines = explain.nearest_lines(result, target, chain)
        else:
            continue
        assert " ".join(lines).endswith("Prices vary by location and don't include tax, so the total at the "
                                        "register may differ."), case_id
        assert all(len(line) <= 80 for line in lines)


# --------------------------------------------------- without the engine ---

def target(**fields):
    return Target.from_dict({"format_version": 1, "chain": "mcdonalds", **fields})


def single(item, quantity=1, size="regular"):
    return {"item": item, "quantity": quantity, "size": size}


MEAL = {"combo": "big_mac_meal", "upsize": None, "quantity": 1, "contents": [
    {"role": "main", "item": "big_mac", "size": "regular"}, {"role": "side", "item": "fries", "size": "medium"},
    {"role": "drink", "item": "coca_cola", "size": "medium"}]}


def result(order, **fields):
    r = {"result": "order", "order": order, "total_cents": 1049, "calories": 1170, "calories_complete": True,
         "separately_cents": 1049, "savings_cents": 0, "extras": [], "wanted_only_cents": None, "upsized": False,
         "next_best": None, "equal_price_alternatives": [], "all_single_items": all("contents" not in e for e in order)}
    r.update(fields)
    return r


def test_no_combo_helps_needs_more_than_one_thing():
    assert explain.no_deal_sentence(result([single("big_mac")]), target()) is None
    assert explain.no_deal_sentence(result([single("big_mac", 2)]), target()) is not None
    assert explain.no_deal_sentence(result([MEAL]), target()) is None
    # Never with a deal in the order, even when it saves nothing.
    assert explain.no_deal_sentence(result([MEAL, single("apple_slices")]), target()) is None


def test_no_deal_for_the_most_food():
    r = result([single("big_mac"), single("fries", size="small")])
    assert explain.no_deal_sentence(r, target(goal="most_calories", max_price_cents=800)) == \
        "No combo or deal gets more food for $8.00 than these items on their own."


def test_equal_price_with_fewer_things_says_so():
    r = result([MEAL], equal_price_alternatives=[[single("big_mac"), single("fries", size="medium"),
                                                  single("coca_cola", size="medium")]])
    assert explain.equal_price_sentence(r, Names(MCD)) == (
        "Another order costs the same ($10.49): Big Mac, medium World Famous Fries and medium Coca-Cola, ordered "
        "separately. This one is shown because it's fewer things to order (1 instead of 3).")


def test_several_equal_price_orders_are_counted():
    """Task 4.3: with three ties this used to say "(2 other orders cost the
    same too)" next to "($10.49)", then "Both are ..." about three orders."""
    other = [single("big_mac"), single("fries", size="medium"), single("coca_cola", size="medium")]
    r = result([MEAL], equal_price_alternatives=[other, other, other])
    assert explain.equal_price_sentence(r, Names(MCD)) == (
        "3 other orders cost the same ($10.49), such as Big Mac, medium World Famous Fries and medium Coca-Cola, "
        "ordered separately. This one is shown because it's the fewest things to order (1).")


def test_several_equal_price_orders_with_no_fewer():
    two = [single("big_mac"), single("fries", size="medium")]
    r = result([single("mcchicken"), single("fries", size="large")], equal_price_alternatives=[two, two])
    sentence = explain.equal_price_sentence(r, Names(MCD))
    assert sentence.startswith("2 other orders cost the same")
    assert sentence.endswith("None of them is fewer things to order than this one, so any of them works.")
    assert "Both" not in sentence and ") (" not in sentence


def test_a_name_ending_in_a_period_ends_the_sentence_once():
    """Task 4.3: "...($4.49): Whopper Jr.." at Burger King."""
    nxt = {"total_cents": 449, "calories": 330, "costs_more_cents": 110, "fewer_calories": 0,
           "order": [single("whopper_jr")]}
    r = result([single("cheeseburger")], total_cents=339, next_best=nxt)
    lines = explain.why_lines(r, target(), BY_ID["burger_king"])
    assert any(line.endswith("Whopper Jr.") for line in lines)
    assert not any(".." in line for line in lines)


def test_a_next_best_at_the_same_price_is_an_equal_price_order():
    nxt = {"total_cents": 1049, "calories": 1100, "costs_more_cents": 0, "fewer_calories": 70,
           "order": [single("big_mac"), single("fries", size="medium"), single("coca_cola", size="medium")]}
    r = result([MEAL], next_best=nxt)
    sentences = explain.why_sentences(r, target(), MCD)
    assert any(s.startswith("Another order costs the same ($10.49)") for s in sentences)
    assert not any("next-best" in s for s in sentences)


def test_the_lines_print_in_a_fixed_order():
    meal = dict(MEAL, upsize="large")
    nxt = {"total_cents": 1200, "calories": 1300, "costs_more_cents": 70, "fewer_calories": 0, "order": [MEAL]}
    other = [dict(meal), single("apple_slices")]
    r = result([meal, single("apple_slices")], total_cents=1130, separately_cents=1307, savings_cents=177,
               upsized=True, wanted_only_cents=1200, next_best=nxt, all_single_items=False,
               extras=[{"item": "coca_cola", "size": "large", "in_combo": "big_mac_meal"}],
               equal_price_alternatives=[[single("big_mac"), single("fries", size="large"),
                                          single("coca_cola", size="large"), single("apple_slices")]])
    starts = [s.split()[0] for s in explain.why_sentences(r, target(items=[{"item": "big_mac"}]), MCD)]
    assert starts == ["Ordered", "The", "Upsizing", "Another", "The"]


@pytest.mark.parametrize("checked, first", [
    ({"date": "2026-10-25", "store": "x"}, "McDonald's prices were last checked on October 25, 2026. "),
    ({"date": "2026-01-03"}, "McDonald's prices were last checked on January 3, 2026. "),
    ({"date": "sometime"}, "McDonald's prices were last checked on sometime. "),
    ({}, ""),
])
def test_the_price_notice(checked, first):
    from dataclasses import replace
    chain = replace(MCD, prices_checked=checked)
    assert explain.price_notice(chain) == first + ("Prices vary by location and don't include tax, so the total at "
                                                  "the register may differ.")


def test_nearest_sentences_for_every_limit():
    t = target(max_price_cents=500, min_calories=1500, max_calories=2000)
    alts = [{"dropped": "budget", "over_budget_cents": 359}, {"dropped": "min_calories", "calories_short": 510},
            {"dropped": "max_calories", "calories_over": 80}, {"dropped": "calorie_limits"}]
    assert explain.nearest_sentences({"nearest": alts}, t) == [
        "The first order meets everything else but goes $3.59 over your $5.00 budget.",
        "The second order is the most food $5.00 buys, 510 calories short of the 1,500 you asked for.",
        "The third order goes 80 calories over your 2,000-calorie limit.",
        "The fourth order drops the calorie limits, so its calories can't be checked: the menu has no calorie data "
        "for some of it."]
    assert explain.nearest_sentences({"nearest": [{"dropped": "min_calories", "calories_short": 20}]},
                                     target(min_calories=900)) == [
        "That order is 20 calories short of the 900 you asked for."]
