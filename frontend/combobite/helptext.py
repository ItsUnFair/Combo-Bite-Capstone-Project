"""The in-app `help` text and its example requests (task 10.2).

The examples are shown by `help`, three of them when a line isn't an order,
and in the README's "Ordering" section, word for word (a test checks they
match). Each example is stored with the target it should become, so the
tests can try every one: each must pass the reply checks and get an order
from the real engine, and, with a Groq key, the LLM must read it that way.
See docs/ordering-prompt.md.
"""

from __future__ import annotations

# (request, the target it should become). Each shows something different.
EXAMPLES = [
    ("two cheeseburgers and a large fries at mcdonalds",          # items, a quantity and a size
     {"chain": "mcdonalds", "items": [{"item": "cheeseburger", "quantity": 2}, {"item": "fries", "size": "large"}]}),
    ("a Whopper meal from BK",                                    # a meal, and a nickname for the chain
     {"chain": "burger_king", "items": [{"item": "whopper"}, {"category": "side"}, {"category": "drink"}]}),
    ("what can I get for $8 at Taco Bell",                        # only a budget: the most food for it
     {"chain": "taco_bell", "goal": "most_calories", "max_price_cents": 800}),
    ("under $10, at least 600 calories at McDonald's",            # a budget and a calorie goal
     {"chain": "mcdonalds", "max_price_cents": 1000, "min_calories": 600}),
    ("a baconator and a medium frosty at wendys",                 # sizes, lowercase names
     {"chain": "wendys", "items": [{"item": "baconator"}, {"item": "frosty", "size": "medium"}]}),
    ("a spicy chicken sandwich and fries under 900 calories at Wendy's",  # a calorie limit
     {"chain": "wendys", "items": [{"item": "spicy_chicken_sandwich"}, {"item": "fries"}], "max_calories": 900}),
]

REQUESTS = [request for request, _ in EXAMPLES]


def _names(names: list) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def help_lines(chain_names: list) -> list:
    """What `help` prints: what to type, the examples, the commands and how
    to quit. Every line is under 80 characters."""
    lines = [
        "How to ask",
        "  Type what you want the way you'd say it to a friend: the chain, the food,",
        "  a budget or a calorie limit, in any order. ComboBite finds the cheapest way",
        "  to order it, counting every combo and deal, and shows how it read your",
        '  request ("Looking for: ...") so you can check it.',
        "",
        "Examples",
    ]
    lines += [f"  {request}" for request in REQUESTS]
    lines += [
        "",
        "Commands",
        "  help     show this again",
        "  chains   list the chains by number, or switch to another one",
        "  quit     leave (or press Ctrl+Z then Enter; Ctrl+D on Mac and Linux)",
        "",
        f"Chains: {_names(chain_names)}.",
        "Once you name one, it's used for your next requests until you name another.",
        "ComboBite can't filter by ingredients or diets, and prices don't include tax.",
    ]
    return lines


def not_an_order_lines() -> list:
    """For a blank line or a request that isn't an order: three examples."""
    return ["I couldn't find an order in that. Try something like:"] + [f"  {r}" for r in REQUESTS[:3]]
