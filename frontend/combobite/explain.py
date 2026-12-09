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

Task 5.2 adds the special cases (no deal helps, equal-price orders, nearest
alternatives) and the price-date notice. See docs/why-this-order.md.
"""

from __future__ import annotations

import textwrap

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


def describe(order: list, names: Names) -> str:
    """An order in one phrase: "the Whopper Meal and 4 pc Crown Nuggets",
    "2 x Big Mac and large World Famous Fries, ordered separately"."""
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
    """The sentences, in the order they print: savings, then extras, then the
    upsize, then the next-best order."""
    names = Names(chain)
    sentences = [savings_sentence(result, names)]
    sentences += extras_sentences(result, target, names)
    sentences += [upsize_sentence(result, target, names), next_best_sentence(result, target, names)]
    return [s for s in sentences if s]


def why_lines(result: dict, target, chain, width: int = WIDTH) -> list:
    """The "Why this order" section for an engine result whose "result" is
    "order": a heading and one bullet per sentence, under 80 characters."""
    sentences = why_sentences(result, target, chain)
    if not sentences:
        return []
    lines = [HEADING]
    for sentence in sentences:
        lines += textwrap.wrap(sentence, width=width, initial_indent="  - ", subsequent_indent="    ",
                               break_on_hyphens=False)
    return lines
