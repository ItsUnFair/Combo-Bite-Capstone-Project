"""The recommended order, the way it's placed (task 4.1, use case 4).

Right below the "Looking for" line (task 1.5), the winning order is printed
as one line per thing to say at the counter or tap in the chain's app, then
the total price and total calories:

    Order this:
      1 x large Big Mac Meal
              Big Mac, large World Famous Fries, large Coca-Cola
      2 x Cheeseburger
      1 x 2 for $6 Mix & Match
              2 x Big Mac
    Total: $19.47, 2,690 calories

A combo or bundle shows what's in it underneath, so the customer knows which
side and drink to pick. Every name comes from the menu (never an id), sizes
are shown only when an item has more than one, and every line stays under 80
characters, wrapping long names under themselves (the default Windows
terminal is 80 wide).

When nothing meets the whole target (task 4.2), it says which part can't be
met and shows the nearest orders, each with one limit dropped:

    Nothing on this menu reaches 1,500 calories for $5.00 or less.
    Each of these drops one limit:
      $3.59 over the budget: $8.59 for 1,540 calories
        1 x 2 for $6 Mix & Match
                2 x Big Mac
        1 x large Coca-Cola

It also says when items were left out for having no calorie data, or that a
calorie total is incomplete and why.

Every number is the engine's: the order, the total, the calories and how far
each alternative misses come from its result, never from the LLM. See
docs/order-display.md.
"""

from __future__ import annotations

import textwrap

from combobite.summary import item_text, money

WIDTH = 80
HEADING = "Order this:"


class Names:
    """The menu's names for the ids in the engine's result."""

    def __init__(self, chain):
        self.items = {i["id"]: i["name"] for i in chain.items} if chain else {}
        self.deals = {d["id"]: d["name"] for d in (chain.combos + chain.bundles)} if chain else {}
        self.add_ons = {a["id"]: a["name"] for a in chain.add_ons} if chain else {}
        # Menu order (burgers, chicken, sides, drinks, desserts), the order
        # things are said at the counter (task 4.3).
        self.place = {item_id: n for n, item_id in enumerate(self.items)}
        self.add_on_place = {add_on_id: n for n, add_on_id in enumerate(self.add_ons)}

    def counter_order(self, entries: list) -> list:
        """Deals first, in the engine's order, then single items in menu order:
        "Big Mac, large Fries, medium Coca-Cola", never the engine's id order
        (task 4.3 found "Coca-Cola" listed before the food)."""
        return sorted(entries, key=lambda e: (0, 0) if "contents" in e
                      else (1, self.place.get(e.get("item"), len(self.place))))

    def add_on_order(self, add_ons) -> list:
        return sorted(add_ons or [], key=lambda a: self.add_on_place.get(a, len(self.add_on_place)))

    def item(self, item_id: str) -> str:
        return self.items.get(item_id) or item_id.replace("_", " ")

    def deal(self, deal_id: str) -> str:
        return self.deals.get(deal_id) or deal_id.replace("_", " ")

    def add_on(self, add_on_id: str) -> str:
        return self.add_ons.get(add_on_id) or add_on_id.replace("_", " ")


def _food(item_id: str, size: str | None, add_ons, names: Names) -> str:
    """"large World Famous Fries", "Classic Burger + Add Cheese"."""
    text = names.item(item_id)
    if size and size != "regular":
        text = f"{size} {text}"
    for add_on in names.add_on_order(add_ons):
        text += f" + {names.add_on(add_on)}"
    return text


def _contents(parts: list, names: Names) -> str:
    """What's in a combo or bundle, with the same things counted:
    "2 x Big Mac", "Big Mac, large World Famous Fries, large Coca-Cola"."""
    counted: dict = {}
    for part in parts:
        text = _food(part["item"], part.get("size"), part.get("add_ons"), names)
        counted[text] = counted.get(text, 0) + 1
    return ", ".join(f"{n} x {text}" if n > 1 else text for text, n in counted.items())


def _wrapped(text: str, first: str, rest: str, width: int) -> list:
    return textwrap.wrap(text, width=width, initial_indent=first, subsequent_indent=rest,
                         break_on_hyphens=False, break_long_words=True) or [first.rstrip()]


def entry_lines(entry: dict, names: Names, width: int = WIDTH, quantity_width: int = 2) -> list:
    """The lines for one thing to order."""
    count = f"{entry['quantity']:>{quantity_width}} x "
    first = "  " + count
    under = " " * len(first)  # long names wrap under themselves
    if "contents" not in entry:  # a single item
        return _wrapped(_food(entry["item"], entry.get("size"), entry.get("add_ons"), names), first, under, width)
    name = names.deal(entry.get("combo") or entry.get("bundle"))
    if entry.get("upsize"):
        name = f"{entry['upsize']} {name}"
    inside = under + "    "  # what's in it, a step further in
    return _wrapped(name, first, under, width) + _wrapped(_contents(entry["contents"], names), inside, inside, width)


def total_line(result: dict) -> str:
    """"Total: $10.49, 1,640 calories". When some items have no calorie data
    the total is marked as at least that many (task 4.2 says more)."""
    if not result.get("calories_complete", True):
        if result["calories"] == 0:
            return f"Total: {money(result['total_cents'])}, calories unknown"
        return f"Total: {money(result['total_cents'])}, at least {result['calories']:,} calories"
    return f"Total: {money(result['total_cents'])}, {result['calories']:,} calories"


def order_lines(result: dict, chain, width: int = WIDTH) -> list:
    """The order and its total, for an engine result whose "result" is "order"."""
    names = Names(chain)
    quantity_width = max([len(str(e["quantity"])) for e in result["order"]] + [1])
    lines = [HEADING]
    # Combos and bundles first, then single items: the meal, then the extras.
    for entry in names.counter_order(result["order"]):
        lines += entry_lines(entry, names, width, quantity_width)
    lines.append(total_line(result))
    return lines


# ------------------------------------------- no valid order (task 4.2) ----


def _calories_text(calories: int, complete: bool) -> str:
    if not complete:
        return "calories unknown" if calories == 0 else f"at least {calories:,} calories"
    return f"{calories:,} calories"


def _and(things: list) -> str:
    if len(things) <= 1:
        return "".join(things)
    return ", ".join(things[:-1]) + " and " + things[-1]


def cant_meet(target, chain) -> str:
    """Which part of the target can't be met, in one sentence: "Nothing on
    this menu reaches 1,500 calories for $5.00 or less." """
    names = Names(chain)
    wanted = _and([item_text(e, names.items, names.add_ons) for e in target.items])
    low, high, budget = target.min_calories, target.max_calories, target.max_price_cents
    if low is not None and high is not None:
        calories = f"between {low:,} and {high:,} calories"
    elif low is not None:
        calories = f"at least {low:,} calories"
    elif high is not None:
        calories = f"{high:,} calories or fewer"
    else:
        calories = ""
    price = f" for {money(budget)} or less" if budget is not None else ""
    if wanted:
        what = f"gets you {wanted}" + (f" with {calories}" if calories else "") + price
    elif low is not None and high is None:
        what = f"reaches {low:,} calories{price}"
    elif calories:
        what = f"comes to {calories}{price}"
    else:
        what = f"fits {money(budget)}" if budget is not None else "fits all of that"
    return f"Nothing on this menu {what}."


def _alternative_heading(alt: dict) -> str:
    """How an alternative misses the limit it dropped, then its price and calories."""
    total = money(alt["total_cents"])
    calories = _calories_text(alt["calories"], alt.get("calories_complete", True))
    priced = f"{total}, calories unknown" if calories == "calories unknown" else f"{total} for {calories}"
    dropped = alt["dropped"]
    # Only a real miss is shown as one; anything else falls back to naming
    # the limit (task 4.3 saw "-1,360 calories short" from a cut-short search).
    if dropped == "budget" and alt.get("over_budget_cents", 0) > 0:
        how = f"{money(alt['over_budget_cents'])} over the budget"
    elif dropped == "min_calories" and alt.get("calories_short", 0) > 0:
        how = f"{alt['calories_short']:,} calories short"
    elif dropped == "max_calories" and alt.get("calories_over", 0) > 0:
        how = f"{alt['calories_over']:,} calories over the limit"
    else:
        how = {"budget": "Without the budget", "min_calories": "Without the calorie minimum",
               "max_calories": "Without the calorie limit",
               "calorie_limits": "Without the calorie limits"}.get(dropped, "Closest")
    return f"{how}: {priced}"


def left_out_line(result: dict) -> str | None:
    """How many items were left out of the search for having no calorie data
    (only when the target has calorie limits, so they couldn't be counted)."""
    left = result.get("left_out") or []
    if not left:
        return None
    were = "item was" if len(left) == 1 else "items were"
    return (f"{len(left)} {were} left out of the search because the menu has no calorie data for "
            f"{'it' if len(left) == 1 else 'them'}: {_and(left)}.")


def no_order_lines(result: dict, target, chain, width: int = WIDTH) -> list:
    """For an engine result whose "result" is "no_valid_order": what can't be
    met, items left out for missing calorie data, and the nearest orders."""
    lines = textwrap.wrap(cant_meet(target, chain), width=width, break_on_hyphens=False)
    left = left_out_line(result)
    if left:
        lines += textwrap.wrap(left, width=width)
    nearest = result.get("nearest") or []
    if not nearest:
        lines.append("Dropping any one limit doesn't help either. Try asking for less.")
        return lines
    if len(nearest) == 1:
        # Only one limit can be dropped to find an order: that's the one that can't be met.
        limit = {"budget": "budget", "min_calories": "calorie minimum", "max_calories": "calorie limit",
                 "calorie_limits": "calorie limits"}.get(nearest[0]["dropped"], "limit")
        lines.append(f"The {limit} is what can't be met. The closest order without it:")
    else:
        lines.append("Each of these drops one limit:")
    names = Names(chain)
    for alt in nearest:
        lines += textwrap.wrap(_alternative_heading(alt), width=width, initial_indent="  ",
                               subsequent_indent="    ")
        order = names.counter_order(alt.get("order", []))
        q = max([len(str(e["quantity"])) for e in order] + [1])
        for entry in order:
            lines += ["  " + line for line in entry_lines(entry, names, width - 2, q)]
    return lines


def _missing_from(result: dict, chain) -> list:
    """Items in the order that the menu has no calorie data for."""
    if chain is None or not getattr(chain, "no_calorie_data", None):
        return []
    names = Names(chain)
    missing = set(chain.no_calorie_data)
    found = []
    for entry in result.get("order", []):
        for part in entry.get("contents", [entry]):
            name = names.item(part["item"])
            for label in (name, f"{name} ({part.get('size')})"):
                if label in missing and label not in found:
                    found.append(label)
    return found


def gave_up_lines(result: dict, width: int = WIDTH) -> list:
    """When the engine stopped searching at its work limit (task 4.3): the
    answer is the best it found, which may not be the very best."""
    if not result.get("gave_up"):
        return []
    if result.get("result") == "no_valid_order":
        text = ("I couldn't finish searching for that in time, so I can't say whether an order fits. "
                "Try asking for fewer items or limits.")
    else:
        text = ("I stopped searching after a few seconds to keep it quick, so there may be a better order "
                "than this one.")
    return textwrap.wrap(text, width=width)


def calorie_note(result: dict, chain, width: int = WIDTH) -> list:
    """For an order: items left out for missing calorie data, or why the
    calorie total is only "at least" that many."""
    left = left_out_line(result)
    if left:
        return textwrap.wrap(left, width=width)
    if result.get("calories_complete", True):
        return []
    missing = _missing_from(result, chain)
    has = "has" if len(missing) == 1 else "have"
    if missing:
        text = f"{_and(missing)} {has} no calorie data, so the calorie total doesn't count {'it' if len(missing) == 1 else 'them'}."
    else:
        text = "Some items in this order have no calorie data, so the calorie total doesn't count them."
    return textwrap.wrap(text, width=width)
