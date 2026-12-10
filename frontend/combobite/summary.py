"""The "Looking for" summary line (task 1.5, use case 1).

Above every result, ComboBite prints one line saying how it understood the
request, so a misunderstanding is easy to spot:

    Looking for: McDonald's, 2 x Big Mac, large World Famous Fries, $12.00 max, 600+ calories

The line is built only from the checked target (and the menu's names for its
ids): the chain, the items with quantity, size and add-ons, the budget (or
"most calories for $X" when the goal is the most food for the money) and the
calorie range. Parts the target leaves out are left out of the line. Money is
formatted from whole cents with whole-number arithmetic, so it can't show
$9.999.

See docs/summary-line.md.
"""

from __future__ import annotations

import textwrap

from combobite.engine import ChainMenu
from combobite.target import Target

PREFIX = "Looking for: "
WIDTH = 80  # the order display keeps lines under 80 characters (task 4.1)


def money(cents: int) -> str:
    """$12.00 from 1200, using whole numbers only: never $9.999."""
    sign = "-" if cents < 0 else ""
    dollars, rest = divmod(abs(int(cents)), 100)
    return f"{sign}${dollars:,}.{rest:02d}"


def calories(low: int | None, high: int | None) -> str | None:
    """"600+ calories", "up to 900 calories", "700-900 calories", or None."""
    if low is not None and high is not None:
        return f"{low:,} calories" if low == high else f"{low:,}-{high:,} calories"
    if low is not None:
        return f"{low:,}+ calories"
    if high is not None:
        return f"up to {high:,} calories"
    return None


def _names(chain: ChainMenu | None) -> tuple[dict, dict]:
    if chain is None:
        return {}, {}
    return {i["id"]: i["name"] for i in chain.items}, {a["id"]: a["name"] for a in chain.add_ons}


def _readable(item_id: str) -> str:
    """A name for an id that isn't on any loaded menu: big_mac -> big mac."""
    return item_id.replace("_", " ")


def item_text(entry, items: dict, add_ons: dict) -> str:
    """"2 x large World Famous Fries", "any drink", "Classic Burger + Add Cheese"."""
    if entry.item:
        name = items.get(entry.item) or _readable(entry.item)
    else:
        name = f"any {entry.category}"
    if entry.size:
        name = f"{entry.size} {name}" if entry.item else f"any {entry.size} {entry.category}"
    if entry.add_ons:
        # In the menu's add-on order, the same as the order display (task 4.3).
        place = {a: n for n, a in enumerate(add_ons)}
        ordered = sorted(entry.add_ons, key=lambda a: place.get(a, len(place)))
        name += " + " + " + ".join(add_ons.get(a) or _readable(a) for a in ordered)
    return f"{entry.quantity} x {name}" if entry.quantity > 1 else name


def parts(target: Target, chains: list[ChainMenu] | None = None) -> list[str]:
    """The pieces of the line, in order: chain, items, budget, calories."""
    chain = next((c for c in chains or [] if c.id == target.chain), None)
    items, add_ons = _names(chain)
    pieces = []
    if target.chain is None:
        pieces.append("any chain")
    else:
        pieces.append(chain.name if chain else _readable(target.chain))
    pieces += [item_text(entry, items, add_ons) for entry in target.items]
    if target.goal == "most_calories" and target.max_price_cents is not None:
        pieces.append(f"most calories for {money(target.max_price_cents)}")
    elif target.max_price_cents is not None:
        pieces.append(f"{money(target.max_price_cents)} max")
    elif target.goal == "most_calories":
        pieces.append("most calories")
    range_text = calories(target.min_calories, target.max_calories)
    if range_text:
        pieces.append(range_text)
    return pieces


def looking_for(target: Target, chains: list[ChainMenu] | None = None, width: int = WIDTH) -> str:
    """The summary line. `chains` (the loaded menus) turn item ids into the
    menu's names; without them the ids are shown in plain words. A line wider
    than `width` wraps between parts (after a comma), never inside one, with
    the rest indented under the first part."""
    indent = " " * len(PREFIX)
    pieces = parts(target, chains)
    lines, line = [], PREFIX
    for n, piece in enumerate(pieces):
        piece += "," if n < len(pieces) - 1 else ""
        if line.strip() and line not in (PREFIX, indent) and len(line) + 1 + len(piece) > width:
            lines.append(line)
            line = indent
        line += ("" if line in (PREFIX, indent) else " ") + piece
    lines.append(line)
    # A single part too long for a line of its own (a very long item name) is wrapped by words.
    return "\n".join(textwrap.fill(l, width=width, subsequent_indent=indent, break_on_hyphens=False)
                     if len(l) > width else l for l in lines)
