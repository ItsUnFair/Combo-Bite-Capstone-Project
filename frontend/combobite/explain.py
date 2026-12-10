"""The "Why this order" section (task 5.1, use case 5).

Under the recommended order, a short explanation in plain language:

    Why this order:
      - Ordered one at a time, these items would cost $16.47, so the 2 for $6
        Mix & Match saves you $5.98.
      - The next-best order costs $0.40 more ($10.89): 2 x Big Mac and large
        World Famous Fries, ordered separately.

Each sentence is a fixed template filled in with the optimizer's own numbers
(task 3.5): what the same items cost one at a time and the savings, extras a
deal brings that still make it cheaper, an upsize that reached a calorie
goal, and the next-best order and how much more it costs (or how many fewer
calories it gets). Nothing here is written by the LLM, so the explanation
always matches the math, and savings are only claimed when they're above
$0.00.

The special cases (task 5.2): when no deal helps it says so plainly instead
of inventing savings; an order with the same price is named, with the real
reason the other was shown; with only one valid order there's no next-best
line; when nothing meets the whole target, it says which limit each nearest
order relaxes and by how much. Every explanation ends with the date the
prices were checked and a reminder that they vary by location and don't
include tax.

The sentences print in this order: savings (or "no deal helps"), extras,
the upsize, an equal-price order, the next-best order; then the price
notice. See docs/why-this-order.md.
"""

from __future__ import annotations

import re

import textwrap
from datetime import date

from combobite.display import WIDTH, Names, _contents, _food
from combobite.summary import money

HEADING = "Why this order:"


def _and(things: list) -> str:
    if len(things) <= 1:
        return "".join(things)
    return ", ".join(things[:-1]) + " and " + things[-1]


def _deal_name(entry: dict, names: Names) -> str:
    name = names.deal(entry.get("combo") or entry.get("bundle"))
    return f"{entry['upsize']} {name}" if entry.get("upsize") else name


def _deals(order: list) -> list:
    return [e for e in order if "contents" in e]


def _things(order: list) -> int:
    """Things to order, the way the engine counts them (a combo is one)."""
    return sum(e["quantity"] for e in order)


def describe(order: list, names: Names) -> str:
    """An order in one phrase: "the Whopper Meal and 4 pc Crown Nuggets",
    "2 x Big Mac and large World Famous Fries, ordered separately"."""
    order = names.counter_order(order)
    deals = [e for e in order if "contents" in e]
    singles = [e for e in order if "contents" not in e]
    things = []
    for entry in deals:
        name = _deal_name(entry, names)
        things.append(f"{entry['quantity']} x {name}" if entry["quantity"] > 1 else f"the {name}")
    for entry in singles:
        food = _food(entry["item"], entry.get("size"), entry.get("add_ons"), names)
        things.append(f"{entry['quantity']} x {food}" if entry["quantity"] > 1 else food)
    text = _and(things)
    return text + (", ordered separately" if not deals and len(singles) > 1 else "")


# --------------------------------------------------------------- sentences -


def savings_sentence(result: dict, names: Names) -> str | None:
    """What the same items cost one at a time, and what the deals save. Only
    when the order has a deal and the saving is above $0.00."""
    deals = _deals(result["order"])
    saved = result.get("savings_cents") or 0
    if not deals or saved <= 0:
        return None
    if len(deals) == 1 and deals[0]["quantity"] == 1:
        which = f"the {_deal_name(deals[0], names)} saves"
    else:
        which = "these deals save"
    return (f"Ordered one at a time, these items would cost {money(result['separately_cents'])}, "
            f"so {which} you {money(saved)}.")


def no_deal_sentence(result: dict, target) -> str | None:
    """Task 5.2: ordering separately is already cheapest, said plainly
    instead of inventing savings. Only when more than one thing is ordered."""
    if not result.get("all_single_items") or _things(result["order"]) < 2:
        return None
    if target.goal == "most_calories" and target.max_price_cents is not None:
        return (f"No combo or deal gets more food for {money(target.max_price_cents)} than these items on "
                "their own.")
    return "No combo or deal helps here; ordering these separately is cheapest."


def _extra_text(extra: dict, names: Names, wanted: set) -> str:
    """"a medium Coca-Cola", "another Big Mac" (one more of something asked
    for), or no article for plural names ("small Fries")."""
    food = _food(extra["item"], extra.get("size"), None, names)
    if extra["item"] in wanted:
        return f"another {food}"
    if food.split()[-1].endswith("s"):
        return food
    return ("an " if food[0].lower() in "aeiou" else "a ") + food


def extras_sentences(result: dict, target, names: Names) -> list:
    """Food in the order that the customer didn't ask for, and why it's there:
    a deal that's still cheaper with it, or food that reaches a calorie goal."""
    extras = result.get("extras") or []
    if not extras:
        return []
    sentences = []
    wanted = {e.item for e in target.items if e.item}
    in_deals = [e for e in extras if e.get("in_combo") or e.get("in_bundle")]
    on_their_own = [e for e in extras if not (e.get("in_combo") or e.get("in_bundle"))]
    wanted_only = result.get("wanted_only_cents")
    cheaper_by = (wanted_only - result["total_cents"]) if wanted_only is not None else None
    reaches = target.min_calories is not None

    if in_deals:
        deal_ids = {e.get("in_combo") or e.get("in_bundle") for e in in_deals}
        if len(deal_ids) == 1:
            deal = next(d for d in _deals(result["order"]) if (d.get("combo") or d.get("bundle")) in deal_ids)
            holder = f"The {_deal_name(deal, names)} comes"
        else:
            holder = "These deals come"
        foods = _and([_extra_text(e, names, wanted) for e in in_deals])
        if cheaper_by is not None and cheaper_by > 0:
            sentences.append(f"{holder} with {foods} you didn't ask for, but it's still {money(cheaper_by)} "
                             f"cheaper than ordering just what you asked for ({money(wanted_only)}).")
        elif reaches:
            sentences.append(f"{holder} with {foods} you didn't ask for, which helps reach "
                             f"{target.min_calories:,} calories for less.")
        else:
            sentences.append(f"{holder} with {foods} you didn't ask for.")
    if on_their_own:
        foods = _and([_extra_text(e, names, wanted) for e in on_their_own])
        are = "is" if len(on_their_own) == 1 else "are"
        if reaches:
            sentences.append(f"{foods} {are} there to reach {target.min_calories:,} calories, the cheapest way to "
                             "get there.")
        else:
            sentences.append(f"{foods} {are} in the order because it's still the cheapest way to get the rest.")
    return [s[0].upper() + s[1:] for s in sentences]


def upsize_sentence(result: dict, target, names: Names) -> str | None:
    """An upsized combo, and why: it reached the calorie goal, or it was the
    cheapest way to get the bigger sizes."""
    if not result.get("upsized"):
        return None
    upsized = [d for d in _deals(result["order"]) if d.get("upsize")]
    if not upsized:
        return None
    deal = upsized[0]
    name = names.deal(deal["combo"])
    if target.min_calories is not None:
        return f"Upsizing the {name} to {deal['upsize']} was the cheapest way to reach {target.min_calories:,} calories."
    return f"Upsizing the {name} to {deal['upsize']} was cheaper than getting those sizes any other way."


def _outline(order: list) -> list:
    """An order without what was picked inside its deals."""
    return sorted((e.get("combo") or e.get("bundle") or e["item"], e.get("upsize") or e.get("size"), e["quantity"],
                   tuple(e.get("add_ons") or [])) for e in order)


def equal_price_sentence(result: dict, names: Names) -> str | None:
    """Task 5.2: another order costs exactly the same. Names it and gives the
    engine's real reason for showing this one: fewer things to order, or
    (when that's equal too) none, so either works."""
    others = [o for o in result.get("equal_price_alternatives") or [] if o]
    nxt = result.get("next_best")
    if not others and nxt and nxt.get("costs_more_cents") == 0:
        others = [nxt["order"]]
    if not others:
        return None
    other = others[0]
    more = f" ({len(others) - 1} other {'order costs' if len(others) == 2 else 'orders cost'} the same too)" \
        if len(others) > 1 else ""
    if len(others) > 1 and _outline(other) != _outline(result["order"]):
        return _several_equal(result, others, names)
    if _outline(other) == _outline(result["order"]):
        # The same things to order: only a pick inside a deal differs.
        mine = {(e.get("combo") or e.get("bundle"), e.get("upsize")): e for e in result["order"] if "contents" in e}
        for entry in other:
            if "contents" not in entry:
                continue
            same = mine.get((entry.get("combo") or entry.get("bundle"), entry.get("upsize")))
            if same and _contents(same["contents"], names) != _contents(entry["contents"], names):
                return (f"The {_deal_name(entry, names)} could hold {_held(entry['contents'], names)} instead, "
                        f"for the same price; pick whichever you like{more}.")
        return None
    what = describe(other, names)
    mine, theirs = _things(result["order"]), _things(other)
    if mine < theirs:
        why = f"This one is shown because it's fewer things to order ({mine} instead of {theirs})."
    else:
        why = "Both are the same number of things to order, so either works."
    return f"Another order costs the same ({money(result['total_cents'])}){more}: {what}. {why}"


def _several_equal(result: dict, others: list, names: Names) -> str:
    """Two or more other orders cost the same (task 4.3 found "Another order
    costs the same ($5.47) (1 other order costs the same too): ... Both are
    ..." for three). Names the first and says why this one is shown."""
    mine = _things(result["order"])
    fewest = min(_things(o) for o in others)
    if mine < fewest:
        why = f"This one is shown because it's the fewest things to order ({mine})."
    else:
        why = "None of them is fewer things to order than this one, so any of them works."
    return (f"{len(others)} other orders cost the same ({money(result['total_cents'])}), such as "
            f"{describe(others[0], names)}. {why}")


def _held(parts: list, names: Names) -> str:
    """What's in a deal as a phrase: "a Big Mac and a Quarter Pounder with
    Cheese", "2 x Big Mac"."""
    counted: dict = {}
    for part in parts:
        text = _food(part["item"], part.get("size"), part.get("add_ons"), names)
        counted[text] = counted.get(text, 0) + 1
    things = []
    for text, n in counted.items():
        if n > 1:
            things.append(f"{n} x {text}")
        elif text.split()[-1].endswith("s"):
            things.append(text)
        else:
            things.append(("an " if text[0].lower() in "aeiou" else "a ") + text)
    return _and(things)


def next_best_sentence(result: dict, target, names: Names) -> str | None:
    """The next-best order and how much more it costs (or, for "most food for
    the money", how many fewer calories it gets)."""
    nxt = result.get("next_best")
    if not nxt:
        return None
    what = describe(nxt["order"], names)
    if target.goal == "most_calories":
        fewer = nxt.get("fewer_calories", 0)
        if fewer > 0:
            return (f"The next-best order gets {fewer:,} fewer calories ({nxt['calories']:,} for "
                    f"{money(nxt['total_cents'])}): {what}.")
        return None
    more = nxt.get("costs_more_cents", 0)
    if more > 0:
        return f"The next-best order costs {money(more)} more ({money(nxt['total_cents'])}): {what}."
    return None


# ------------------------------------------------------------- the section -


def why_sentences(result: dict, target, chain) -> list:
    """The sentences, in the order they print: savings (or "no deal helps"),
    extras, the upsize, an equal-price order, then the next-best order."""
    names = Names(chain)
    sentences = [savings_sentence(result, names) or no_deal_sentence(result, target)]
    sentences += extras_sentences(result, target, names)
    sentences += [upsize_sentence(result, target, names), equal_price_sentence(result, names),
                  next_best_sentence(result, target, names)]
    return [s for s in sentences if s]


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def price_notice_date(when):
    """"October 25, 2026" from "2026-10-25"; anything else as it is."""
    try:
        day = date.fromisoformat(when)
        return f"{MONTHS[day.month - 1]} {day.day}, {day.year}"
    except (TypeError, ValueError):
        return when


def price_notice(chain) -> str | None:
    """The last line of every explanation: when the prices were checked, and
    that the register total may differ."""
    checked = getattr(chain, "prices_checked", None) or {}
    when = price_notice_date(checked.get("date"))
    first = f"{chain.name} prices were last checked on {when}. " if when else ""
    return (first + "Prices vary by location and don't include tax, so the total at the register may "
            "differ.") if chain is not None else None


def _notice_lines(chain, width: int) -> list:
    notice = price_notice(chain)
    return textwrap.wrap(notice, width=width, break_on_hyphens=False) if notice else []


ORDINALS = ["first", "second", "third", "fourth"]


def nearest_sentences(result: dict, target) -> list:
    """Task 5.2: for each nearest order (nothing met the whole target), which
    limit it relaxes and by how much, against the limit the customer set."""
    sentences = []
    for n, alt in enumerate(result.get("nearest") or []):
        which = f"The {ORDINALS[n]} order" if len(result["nearest"]) > 1 else "That order"
        dropped = alt["dropped"]
        if dropped == "budget" and alt.get("over_budget_cents", 0) > 0 and target.max_price_cents is not None:
            sentences.append(f"{which} meets everything else but goes {money(alt['over_budget_cents'])} over your "
                             f"{money(target.max_price_cents)} budget.")
        elif dropped == "min_calories" and alt.get("calories_short", 0) > 0 and target.min_calories is not None:
            if target.max_price_cents is not None:
                sentences.append(f"{which} is the most food {money(target.max_price_cents)} buys, "
                                 f"{alt['calories_short']:,} calories short of the {target.min_calories:,} you "
                                 "asked for.")
            else:
                sentences.append(f"{which} is {alt['calories_short']:,} calories short of the "
                                 f"{target.min_calories:,} you asked for.")
        elif dropped == "max_calories" and alt.get("calories_over", 0) > 0 and target.max_calories is not None:
            sentences.append(f"{which} goes {alt['calories_over']:,} calories over your "
                             f"{target.max_calories:,}-calorie limit.")
        elif dropped in ("max_calories", "calorie_limits"):
            limits = "calorie limits" if dropped == "calorie_limits" else "calorie limit"
            sentences.append(f"{which} drops the {limits}, so its calories can't be checked: the menu has no "
                             "calorie data for some of it.")
        elif dropped == "min_calories":
            sentences.append(f"{which} drops the calorie minimum.")
        elif dropped == "budget":
            sentences.append(f"{which} drops the budget.")
    return sentences


def _bullets(heading: str, sentences: list, width: int) -> list:
    if not sentences:
        return []
    lines = [heading]
    for sentence in sentences:
        # A name that ends in a period ("Whopper Jr.") ends the sentence too,
        # never "Whopper Jr.." (task 4.3).
        sentence = re.sub(r"(?<!\.)\.\.(?=\s|$)", ".", sentence)
        lines += textwrap.wrap(sentence, width=width, initial_indent="  - ", subsequent_indent="    ",
                               break_on_hyphens=False)
    return lines


def why_lines(result: dict, target, chain, width: int = WIDTH) -> list:
    """The explanation under an order (result "order"): "Why this order" with
    one bullet per sentence, then the price notice. Under 80 characters."""
    return _bullets(HEADING, why_sentences(result, target, chain), width) + _notice_lines(chain, width)


def nearest_lines(result: dict, target, chain, width: int = WIDTH) -> list:
    """The explanation under the nearest orders (result "no_valid_order"):
    which limit each relaxes and by how much, then the price notice."""
    heading = "Why these orders:" if len(result.get("nearest") or []) > 1 else "Why this order:"
    return _bullets(heading, nearest_sentences(result, target), width) + _notice_lines(chain, width)
