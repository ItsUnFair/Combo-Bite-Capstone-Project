"""Reporting the parts of a request ComboBite ignored (task 2.5, use case 2).

The LLM lists the parts of a request ComboBite can't act on in the target's
`unsupported` field, in the customer's own words: "vegetarian", "no onions",
"healthy". Each one is reported back with the reason, so the customer isn't
misled into thinking the result accounts for it:

    I can't filter by ingredients or diets, so 'vegetarian' was ignored.

Phrases with the same reason share one line, and every phrase is named.

The LLM could also drop a wish without flagging it. missed() is the safety
net: it looks in the request for wishes ComboBite can never act on (diets,
"healthy", "no pickles"...) and returns any the target doesn't mention, so
the reply checks (task 2.4) add them before anything is reported.

See docs/ignored-parts.md.
"""

from __future__ import annotations

import re

MAX_PHRASE_CHARS = 60  # an unsupported phrase longer than this is cut, so a long reply can't flood the screen

# Why a phrase was ignored, in the order they're checked. Each has the words
# that put a phrase in it, the note's reason, and a tip when there's a way
# ComboBite can help.
REASONS = [
    ("diet",
     r"vegetarian|vegan|veggie|meatless|plant.?based|gluten|dairy|lactose|keto|paleo|halal|kosher|allerg|"
     r"\bnuts?\b|peanut|shellfish|\bsoy\b|\begg|pescatarian|no (beef|pork|meat)",
     "I can't filter by ingredients or diets", None),
    ("changes",
     r"^(no|without|hold|hold the|extra|light|easy|add|plain|sub|substitute|swap|don.?t|do not)\b|\bon the side\b|"
     r"\binstead of\b|\bwell done\b|\bno ice\b",
     "I can't change how items are made", "Ask for that when you order."),
    ("health",
     r"health|nutritio|low.?(carb|fat|sodium|sugar|cal)|high.?protein|protein|sugar.?free|light meal|\bclean\b|"
     r"\bdiet\b|good for (me|you)|not too heavy",
     "I can't judge how healthy food is", 'A calorie limit works instead, like "under 600 calories".'),
    ("taste",
     r"spic|\bmild\b|\bhot\b|sweet|salty|\bsour\b|tast|flavor|crispy|fresh|\bgood\b|\bbest\b",
     "I can't tell how food tastes", None),
    ("service",
     r"pick.?up|deliver|drive.?thr|dine.?in|\bto go\b|takeout|take.?out|\bat \d|\bby \d|tonight|today|tomorrow|"
     r"\bnow\b|open|hours|near|closest|fast|quick|wait|coupon|promo|\bapp\b|reward|points|tip|order ahead",
     "I can't handle pickup, delivery, times, coupons or app deals", "ComboBite only compares menu prices."),
]
OTHER_REASON = "I can't act on that"

# Wishes ComboBite can never act on, looked for in the request itself in case
# the LLM didn't flag them. Kept narrow on purpose: only words that never map
# to an item, size, budget or calorie limit ("extra" is left out because of
# "extra large"; "spicy" because of Spicy Chicken Sandwich).
_DIETS = (r"vegetarian|vegan|veggie|meatless|plant[- ]based|gluten[- ]free|gluten|dairy[- ]free|lactose[- ]free|"
          r"keto|paleo|halal|kosher|nut[- ]free|peanut[- ]free|pescatarian")
_HEALTH = r"healthy|healthier|low[- ]carb|low[- ]fat|low[- ]sodium|low[- ]sugar|sugar[- ]free|high[- ]protein"
_TOPPINGS = (r"onions?|pickles?|lettuce|tomato(?:es)?|cheese|mayo|mayonnaise|ketchup|mustard|sauce|ice|salt|"
             r"bun|jalape[nñ]os?|sour cream|guac(?:amole)?|beans|bacon|dressing|butter")
_MISSED = re.compile(
    rf"\b(?:{_DIETS}|{_HEALTH})\b|\b(?:no|without|hold(?: the)?)\s+(?:the\s+)?(?:{_TOPPINGS})\b",
    re.IGNORECASE,
)


def clean_phrase(phrase: str) -> str:
    """The phrase as it's shown: one line, no quote marks around it, not too long."""
    text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(phrase)).split()).strip(" '\"")
    if len(text) > MAX_PHRASE_CHARS:
        text = text[: MAX_PHRASE_CHARS - 3].rstrip() + "..."
    return text


def reason_for(phrase: str) -> str:
    """Which group in REASONS a phrase belongs to, or "other"."""
    text = phrase.lower().strip()
    for name, pattern, _, _ in REASONS:
        if re.search(pattern, text):
            return name
    return "other"


def _quoted(phrases: list[str]) -> str:
    quoted = [f"'{p}'" for p in phrases]
    if len(quoted) == 1:
        return quoted[0]
    return ", ".join(quoted[:-1]) + (", and " if len(quoted) > 2 else " and ") + quoted[-1]


def notes(unsupported: list[str]) -> list[str]:
    """One line per reason, naming every ignored phrase, in the order the
    reasons first come up. Empty when nothing was ignored."""
    groups: dict[str, list[str]] = {}
    seen = set()
    for phrase in unsupported:
        shown = clean_phrase(phrase)
        if not shown or shown.lower() in seen:
            continue
        seen.add(shown.lower())
        groups.setdefault(reason_for(shown), []).append(shown)

    lines = []
    texts = {name: (reason, tip) for name, _, reason, tip in REASONS}
    for name, phrases in groups.items():
        were = "was" if len(phrases) == 1 else "were"
        if name == "other":
            line = f"{OTHER_REASON}, so {_quoted(phrases)} {were} ignored."
        else:
            reason, tip = texts[name]
            line = f"{reason}, so {_quoted(phrases)} {were} ignored."
            if tip:
                line += f" {tip}"
        lines.append(line)
    return lines


def missed(request: str, unsupported: list[str]) -> list[str]:
    """Wishes in the request that ComboBite can't act on and the LLM didn't
    flag: "a vegetarian burrito" with nothing in unsupported gives
    ["vegetarian"]. A wish counts as flagged when its key word appears in any
    flagged phrase ("no pickles or onions" covers "no onions")."""
    flagged = _words(" ".join(unsupported))
    found = []
    for match in _MISSED.finditer(request):
        phrase = " ".join(match.group(0).split())
        key = _words(re.sub(r"^(?:no|without|hold)\s+(?:the\s+)?", "", phrase, flags=re.IGNORECASE))
        key = key[:-2] if key.endswith("oes") else key[:-1] if key.endswith("s") else key  # "pickles" -> "pickle"
        if key in flagged or any(key in _words(f) for f in found):
            continue
        found.append(phrase)
    return found


def _words(text: str) -> str:
    """Lowercase words with single spaces: "Gluten-Free" -> "gluten free"."""
    return " ".join(re.sub(r"[^a-z0-9\u00f1]+", " ", text.lower()).split())
