"""Task 5.1 tests: the "Why this order" section.

The workbook's test: "compare every number in 6 explanations with the
optimizer's results". Six optimizer cases, one for each kind of sentence,
run through the real engine; every dollar amount and calorie count in their
explanations must be one the engine calculated (or the customer asked for).
The same check then runs over every optimizer case with an order, and the
wording is checked without the engine too."""

import json
import re

import pytest

from combobite import engine, explain
from combobite.display import Names
from combobite.summary import money
from combobite.target import Target

from chain_menus import BY_ID, ROOT, SAMPLE_CHAIN

CASES = {c["id"]: c for c in json.loads((ROOT / "tests" / "optimizer_cases.json").read_text(encoding="utf-8"))["cases"]}
needs_engine = pytest.mark.skipif(not any(p.is_file() for p in engine.engine_candidates()),
                                  reason="the C++ engine isn't built")
_REPORTS = {}


def solve_case(case_id):
    target = Target.from_dict(CASES[case_id]["target"])
    data = ROOT / "data" / ("sample" if target.chain == "sample_burger" else "chains")
    report = _REPORTS.setdefault(str(data), engine.start_up(data))
    chain = report.chain(target.chain)
    return engine.solve(target, data), target, chain


def numbers_in(text, chain):
    """Every dollar amount and other number in the explanation, after taking
    out menu names (which have their own numbers: "2 for $6", "10 pc")."""
    names = [i["name"] for i in chain.items] + [d["name"] for d in chain.combos + chain.bundles]
    names += [a["name"] for a in chain.add_ons]
    sizes = {s for i in chain.items for s in i.get("sizes", [])}
    for name in sorted(names + list(sizes), key=len, reverse=True):
        text = text.replace(name, " ")
    money_found = re.findall(r"\$[\d,]+\.\d\d", text)
    rest = re.sub(r"\$[\d,]+\.\d\d", " ", text)
    counts = [int(n.replace(",", "")) for n in re.findall(r"\b\d[\d,]*\b", rest)]
    return money_found, counts


def allowed(result, target):
    """What the engine calculated, as shown, plus the customer's own limits."""
    cents = [result["total_cents"], result["separately_cents"], result.get("savings_cents")]
    if result.get("wanted_only_cents") is not None:
        cents += [result["wanted_only_cents"], result["wanted_only_cents"] - result["total_cents"]]
    counts = [result["calories"]]
    nxt = result.get("next_best")
    if nxt:
        cents += [nxt["total_cents"], nxt["costs_more_cents"]]
        counts += [nxt["calories"], nxt["fewer_calories"]]
        counts += [e["quantity"] for e in nxt["order"]]
    counts += [e["quantity"] for e in result["order"]]
    counts += [n for n in (target.min_calories, target.max_calories) if n is not None]
    cents.append(target.max_price_cents)  # the customer's own budget ("no deal gets more food for $5.00")
    return {money(c) for c in cents if c is not None}, set(counts)


SIX = [
    ("sample_combo_beats_parts", "a combo saves money, and the parts are next"),
    ("sample_box_with_upcharge", "a deal with food not asked for, still cheaper"),
    ("mcd_calorie_goal_extra_sandwich", "an extra sandwich that reaches the calorie goal"),
    ("mcd_large_big_mac_meal", "an upsized combo"),
    ("mcd_six_dollars_most_calories", "the most food for the money, and how many fewer calories next"),
    ("wendys_daves_single_and_fries", "separate items, the combo a cent behind"),
]


@needs_engine
@pytest.mark.parametrize("case_id, why", SIX, ids=[c for c, _ in SIX])
def test_every_number_in_six_explanations_is_the_optimizers(case_id, why):
    result, target, chain = solve_case(case_id)
    text = " ".join(explain.why_sentences(result, target, chain))
    assert text, why
    dollars, counts = numbers_in(text, chain)
    ok_dollars, ok_counts = allowed(result, target)
    assert dollars and set(dollars) <= ok_dollars, (dollars, ok_dollars)
    assert set(counts) <= ok_counts, (counts, ok_counts)


@needs_engine
def test_the_six_explanations_word_for_word():
    said = {case_id: explain.why_sentences(*solve_case(case_id)) for case_id, _ in SIX}
    assert said["sample_combo_beats_parts"] == [
        "Ordered one at a time, these items would cost $9.37, so the Classic Burger Combo saves you $0.88.",
        "The next-best order costs $0.88 more ($9.37): Classic Burger, medium Fries and medium Soft Drink, "
        "ordered separately."]
    assert said["sample_box_with_upcharge"][1] == (
        "The $5 Snack Box comes with a small Soft Drink you didn't ask for, but it's still $1.77 cheaper than "
        "ordering just what you asked for ($7.77).")
    assert said["mcd_calorie_goal_extra_sandwich"][1] == (
        "The 2 for $6 Mix & Match comes with another Big Mac you didn't ask for, which helps reach 1,300 calories "
        "for less.")
    assert said["mcd_large_big_mac_meal"][1] == (
        "Upsizing the Big Mac Meal to large was cheaper than getting those sizes any other way.")
    assert said["mcd_six_dollars_most_calories"][1] == (
        "The next-best order gets 170 fewer calories (990 for $5.00): the $5 Meal Deal.")
    assert said["wendys_daves_single_and_fries"] == [
        "No combo or deal helps here; ordering these separately is cheapest.",
        "The next-best order costs $0.01 more ($9.29): the Dave's Single Combo."]


ORDER_CASES = [c for c, case in CASES.items() if case.get("expected", {}).get("result") == "order"]


@needs_engine
@pytest.mark.parametrize("case_id", ORDER_CASES)
def test_every_explanation_uses_only_the_optimizers_numbers(case_id):
    result, target, chain = solve_case(case_id)
    sentences = explain.why_sentences(result, target, chain)
    dollars, counts = numbers_in(" ".join(sentences), chain)
    ok_dollars, ok_counts = allowed(result, target)
    assert set(dollars) <= ok_dollars and set(counts) <= ok_counts
    # Savings are claimed only when they're above $0.00.
    if result.get("savings_cents", 0) <= 0:
        assert not any("saves you" in s for s in sentences)
    lines = explain.why_lines(result, target, chain)
    assert all(len(line) <= 80 for line in lines)
    assert "_" not in "\n".join(lines)


# --------------------------------------------------- without the engine ---

MCD, BK, WENDYS = BY_ID["mcdonalds"], BY_ID["burger_king"], BY_ID["wendys"]


def target(**fields):
    return Target.from_dict({"format_version": 1, "chain": "mcdonalds", **fields})


def single(item, quantity=1, size="regular"):
    return {"item": item, "quantity": quantity, "size": size}


def deal(kind, deal_id, contents, quantity=1, upsize=None):
    entry = {kind: deal_id, "quantity": quantity, "contents": [{"role": "x", "item": i, "size": s} for i, s in contents]}
    if kind == "combo":
        entry["upsize"] = upsize
    return entry


def result(order, total=1000, separately=1000, **fields):
    r = {"result": "order", "order": order, "total_cents": total, "calories": 1000, "calories_complete": True,
         "separately_cents": separately, "savings_cents": separately - total, "extras": [],
         "wanted_only_cents": None, "upsized": False, "next_best": None}
    r.update(fields)
    return r


BIG_MAC_MEAL = deal("combo", "big_mac_meal", [("big_mac", "regular"), ("fries", "medium"), ("coca_cola", "medium")])


@pytest.mark.parametrize("savings", [0, -50])
def test_no_savings_claimed_at_or_below_zero(savings):
    r = result([BIG_MAC_MEAL], total=1049, separately=1049 + savings)
    assert explain.savings_sentence(r, Names(MCD)) is None


def test_no_savings_sentence_without_a_deal():
    r = result([single("big_mac"), single("fries", size="large")], total=900, separately=900)
    assert explain.savings_sentence(r, Names(MCD)) is None


def test_several_deals_save_together():
    r = result([BIG_MAC_MEAL, deal("bundle", "two_for_six", [("big_mac", "regular")] * 2)], 1649, 2347)
    assert explain.savings_sentence(r, Names(MCD)) == \
        "Ordered one at a time, these items would cost $23.47, so these deals save you $6.98."
    two_meals = dict(BIG_MAC_MEAL, quantity=2)
    assert "these deals save" in explain.savings_sentence(result([two_meals], 2098, 2434), Names(MCD))


def test_extras_in_two_deals():
    r = result([BIG_MAC_MEAL, deal("combo", "mccrispy_meal", [("mccrispy", "regular"), ("fries", "medium"),
                                                             ("coca_cola", "medium")])],
               wanted_only_cents=2300, total=2100,
               extras=[{"item": "coca_cola", "size": "medium", "in_combo": "big_mac_meal"},
                       {"item": "coca_cola", "size": "medium", "in_combo": "mccrispy_meal"}])
    t = target(items=[{"item": "big_mac"}, {"item": "mccrispy"}, {"category": "side", "quantity": 2}])
    assert explain.extras_sentences(r, t, Names(MCD)) == [
        "These deals come with a medium Coca-Cola and a medium Coca-Cola you didn't ask for, but it's still $2.00 "
        "cheaper than ordering just what you asked for ($23.00)."]


def test_an_extra_single_item_that_reaches_the_calories():
    r = result([single("big_mac"), single("apple_pie")], extras=[{"item": "apple_pie", "size": "regular"}],
               wanted_only_cents=599)
    assert explain.extras_sentences(r, target(items=[{"item": "big_mac"}], min_calories=800), Names(MCD)) == [
        "A Baked Apple Pie is there to reach 800 calories, the cheapest way to get there."]


def test_articles_for_extras():
    names = Names(MCD)
    wanted = {"big_mac"}
    assert explain._extra_text({"item": "coca_cola", "size": "medium"}, names, wanted) == "a medium Coca-Cola"
    assert explain._extra_text({"item": "apple_slices", "size": "regular"}, names, wanted) == "Apple Slices"
    assert explain._extra_text({"item": "big_mac", "size": "regular"}, names, wanted) == "another Big Mac"
    assert explain._extra_text({"item": "apple_pie", "size": "regular"}, names, wanted) == "a Baked Apple Pie"


def test_upsize_for_calories_and_for_sizes():
    meal = dict(BIG_MAC_MEAL, upsize="large")
    r = result([meal], upsized=True)
    assert explain.upsize_sentence(r, target(min_calories=1400), Names(MCD)) == \
        "Upsizing the Big Mac Meal to large was the cheapest way to reach 1,400 calories."
    assert explain.upsize_sentence(r, target(), Names(MCD)) == \
        "Upsizing the Big Mac Meal to large was cheaper than getting those sizes any other way."
    assert explain.upsize_sentence(result([BIG_MAC_MEAL]), target(), Names(MCD)) is None


def test_next_best_cheapest_and_most_calories():
    nxt = {"total_cents": 1089, "calories": 900, "costs_more_cents": 40, "fewer_calories": 100,
           "order": [single("big_mac", 2), single("fries", size="large")]}
    r = result([BIG_MAC_MEAL], next_best=nxt)
    assert explain.next_best_sentence(r, target(), Names(MCD)) == \
        "The next-best order costs $0.40 more ($10.89): 2 x Big Mac and large World Famous Fries, ordered separately."
    assert explain.next_best_sentence(r, target(goal="most_calories", max_price_cents=1100), Names(MCD)) == \
        "The next-best order gets 100 fewer calories (900 for $10.89): 2 x Big Mac and large World Famous Fries, " \
        "ordered separately."


def test_no_next_best_line_when_it_isnt_worse():
    same = {"total_cents": 1000, "calories": 1000, "costs_more_cents": 0, "fewer_calories": 0, "order": [BIG_MAC_MEAL]}
    assert explain.next_best_sentence(result([BIG_MAC_MEAL], next_best=same), target(), Names(MCD)) is None
    assert explain.next_best_sentence(result([BIG_MAC_MEAL]), target(), Names(MCD)) is None


def test_describe():
    names = Names(MCD)
    assert explain.describe([BIG_MAC_MEAL], names) == "the Big Mac Meal"
    assert explain.describe([dict(BIG_MAC_MEAL, upsize="large", quantity=2), single("apple_pie")], names) == \
        "2 x large Big Mac Meal and Baked Apple Pie"
    assert explain.describe([single("big_mac")], names) == "Big Mac"
    assert explain.describe([single("big_mac"), single("fries", size="small")], names) == \
        "Big Mac and small World Famous Fries, ordered separately"


def test_nothing_to_say_means_no_section_only_the_price_notice():
    assert explain.why_sentences(result([single("big_mac")]), target(), MCD) == []
    assert explain.why_lines(result([single("big_mac")]), target(), MCD) == [
        "McDonald's prices were last checked on October 25, 2026. Prices vary by location",
        "and don't include tax, so the total at the register may differ."]


def test_the_section_is_bulleted_and_wrapped():
    r = result([BIG_MAC_MEAL], total=1049, separately=1217,
               next_best={"total_cents": 1217, "calories": 1170, "costs_more_cents": 168, "fewer_calories": 0,
                          "order": [single("coca_cola", size="medium"), single("fries", size="medium"),
                                    single("big_mac")]})
    lines = explain.why_lines(r, target(), MCD)
    assert lines[0] == "Why this order:"
    assert lines[1].startswith("  - Ordered one at a time") and lines[2].startswith("    ")
    assert sum(l.startswith("  - ") for l in lines) == 2
    assert all(len(l) <= 80 for l in lines)
