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

Every number is the engine's: the order, the total and the calories come
from its result, never from the LLM. See docs/order-display.md.
"""

from __future__ import annotations

import textwrap

from combobite.summary import money

WIDTH = 80
HEADING = "Order this:"


class Names:
    """The menu's names for the ids in the engine's result."""

    def __init__(self, chain):
        self.items = {i["id"]: i["name"] for i in chain.items} if chain else {}
        self.deals = {d["id"]: d["name"] for d in (chain.combos + chain.bundles)} if chain else {}
        self.add_ons = {a["id"]: a["name"] for a in chain.add_ons} if chain else {}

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
    for add_on in add_ons or []:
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
    calories = f"{result['calories']:,}"
    if not result.get("calories_complete", True):
        calories = f"at least {calories}"
    return f"Total: {money(result['total_cents'])}, {calories} calories"


def order_lines(result: dict, chain, width: int = WIDTH) -> list:
    """The order and its total, for an engine result whose "result" is "order"."""
    names = Names(chain)
    quantity_width = max([len(str(e["quantity"])) for e in result["order"]] + [1])
    lines = [HEADING]
    # Combos and bundles first, then single items: the meal, then the extras.
    for entry in sorted(result["order"], key=lambda e: "contents" not in e):
        lines += entry_lines(entry, names, width, quantity_width)
    lines.append(total_line(result))
    return lines
