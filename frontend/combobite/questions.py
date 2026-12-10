"""Step-by-step questions when the LLM can't be used (task 2.6, use case 2).

When the LLM can't be reached (no internet, a missing or rejected key, no
reply within 10 seconds) or its replies still can't be used after asking
again (task 2.4), ComboBite says so and asks short questions instead:

    1. Chain       (required; Enter keeps the chain already picked)
    2. Items       (optional; "2 big macs, large fries, a drink")
    3. Budget      (optional; "10", "$8.50", "10 bucks")
    4. Calories    (optional; "at least 800", "under 1200", "700-900")

The answers build the same Target the LLM would, and it goes through the
same reply checks (task 2.4) before the optimizer sees it. Everything is
read locally, so this works with no internet at all.

Answers are read forgivingly and asked again when they can't be used, with
what was wrong. "menu" shows the chain's menu, Enter skips an optional
question, and "cancel" (or Ctrl+Z / Ctrl+D) stops.

understand() is what the ordering prompt (task 1.2) calls: the LLM first,
these questions if it can't be used. See docs/step-by-step.md.
"""

from __future__ import annotations

import difflib
import json
import re
import textwrap
from dataclasses import dataclass, field

from combobite import llm, prompt, reply
from combobite.engine import ChainMenu
from combobite.reply import RequestError, _find, _key, _Menus, _plural
from combobite.target import FORMAT_VERSION, Target

ITEM_CAP = 10  # the engine plans orders of up to 10 items (kItemCap)
CANCEL_WORDS = {"cancel", "quit", "exit", "stop", "q"}
SKIP_WORDS = {"", "skip", "none", "no", "nothing", "n/a", "-"}

NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "couple": 2, "pair": 2, "dozen": 12}
SIZE_WORDS = {"sm": "small", "sml": "small", "med": "medium", "md": "medium", "lg": "large", "lrg": "large",
              "reg": "regular"}
# Everyday names for things on the menus, used only when nothing on the menu matches.
SYNONYMS = {"coke": "coca cola", "soda": "drink", "pop": "drink", "soft drink": "drink", "beverage": "drink",
            "fry": "fries", "french fries": "fries", "nugs": "nuggets", "chicken nuggets": "nuggets",
            # Fountain flavors aren't separate menu items: any of them is a drink.
            "baja blast": "drink", "mountain dew": "drink", "mtn dew": "drink", "sprite": "drink",
            "dr pepper": "drink", "lemonade": "drink", "sweet tea": "drink", "iced tea": "drink"}


class Cancelled(Exception):
    """The customer stopped the questions."""


# ------------------------------------------------------------------- I/O ---


SCREEN_WIDTH = 80  # the default Windows terminal
ROOM_TO_ANSWER = 60  # a question longer than this is asked with the answer on the next line
ANSWER_INDENT = "   "


def fit(text: str, width: int = SCREEN_WIDTH, indent: str | None = None) -> list:
    """A line as it fits the screen: as it is when it's short enough,
    otherwise wrapped between words, keeping its indent (task 4.3 found
    messages up to 115 characters wide, which the terminal split mid-word)."""
    if len(text) <= width:
        return [text]
    if indent is None:
        indent = text[:len(text) - len(text.lstrip(" "))]
    return textwrap.wrap(text, width=width, initial_indent="", subsequent_indent=indent,
                         break_on_hyphens=False) or [text]


class ConsoleIO:
    """Asks in the terminal. End of input (Ctrl+Z / Ctrl+D) counts as cancel.
    Everything shown is fitted to 80 characters, and a question over 60
    characters is shown on its own, with the answer typed on the next line,
    so the answer has room too (task 4.3)."""

    def ask(self, question: str) -> str | None:
        lead = question[:len(question) - len(question.lstrip("\n"))]
        text = question[len(lead):]
        if lead:
            print(lead[:-1])
        if len(text) > ROOM_TO_ANSWER:
            # A long question leaves no room for the answer on its line: show
            # it, then take the answer on the next line, under it.
            for line in fit(text.rstrip(" "), indent=ANSWER_INDENT):
                print(line)
            text = ANSWER_INDENT
        try:
            return input(text)
        except (EOFError, KeyboardInterrupt, OSError):
            print()
            return None

    def tell(self, text: str) -> None:
        for line in str(text).split("\n"):
            for part in fit(line):
                print(part)


@dataclass
class ScriptedIO:
    """Prepared answers, for tests. Runs out = end of input."""

    answers: list
    asked: list = field(default_factory=list)
    told: list = field(default_factory=list)

    def ask(self, question: str) -> str | None:
        self.asked.append(question)
        return self.answers.pop(0) if self.answers else None

    def tell(self, text: str) -> None:
        self.told.append(text)

    @property
    def transcript(self) -> str:
        return "\n".join(self.told)


# --------------------------------------------------------- reading answers -


def _shown(text: str, limit: int = 40) -> str:
    """An answer quoted back in a message, cut short so a long paste doesn't
    fill the screen (task 4.3)."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


class BadAnswer(ValueError):
    """An answer that can't be used; the message says why, for the customer."""


def read_money(answer: str) -> int | None:
    """Cents from "10", "$8.50", "10 bucks", "8.5 dollars". None when skipped."""
    text = answer.strip().lower()
    if text in SKIP_WORDS:
        return None
    text = re.sub(r"\b(dollars?|bucks?|usd)\b|\$", " ", text)
    text = re.sub(r"^(under|less than|at most|max|maximum|no more than|up to|about)\b", " ", text.strip()).strip()
    match = re.fullmatch(r"(\d{1,4})(?:\.(\d{1,2}))?|\.(\d{1,2})", text.replace(",", ""))
    if not match:
        raise BadAnswer('Type an amount like 10, $8.50 or "10 bucks", or press Enter to skip.')
    dollars = int(match.group(1) or 0)
    cents_text = match.group(2) or match.group(3) or "0"
    cents = dollars * 100 + int(cents_text.ljust(2, "0"))
    if cents <= 0:
        raise BadAnswer("The budget has to be more than $0. Press Enter if you don't have one.")
    return cents


def _calories(text: str) -> int:
    text = text.replace(",", "").strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(k)?\s*(?:cal|cals|calories|kcal)?", text)
    if not match:
        raise BadAnswer(f'"{_shown(text)}" isn\'t a number of calories.')
    value = float(match.group(1)) * (1000 if match.group(2) else 1)
    if value != int(value):
        raise BadAnswer(f'"{_shown(text)}" isn\'t a whole number of calories.')
    return int(value)


def read_calories(answer: str) -> tuple[int | None, int | None]:
    """(min, max) from "at least 800", "under 1200", "700-900",
    "between 700 and 900". (None, None) when skipped."""
    text = answer.strip().lower()
    if text in SKIP_WORDS:
        return None, None
    hint = 'Try "at least 800", "under 1200" or "700-900", or press Enter to skip.'
    try:
        at_most = re.fullmatch(r"(?:at most|maximum|max|under|less than|below|no more than|up to|<=?)\s*(.+)", text)
        if at_most:
            return None, _calories(at_most.group(1))
        at_least = re.fullmatch(r"(?:at least|minimum|min|over|more than|above|>=?)\s*(.+)", text) or \
            re.fullmatch(r"(.+?)\s*\+", text)
        if at_least:
            return _calories(at_least.group(1)), None
        both = re.fullmatch(r"(?:between\s+)?(.+?)\s*(?:-|\bto\b|\band\b)\s*(.+)", text)
        if both:
            low, high = _calories(both.group(1)), _calories(both.group(2))
            if low > high:
                raise BadAnswer(f"{low} is more than {high}. Put the smaller number first.")
            return low, high
        _calories(text)
        raise BadAnswer(f'Is {text} the least or the most? {hint}')
    except BadAnswer as problem:
        if hint in str(problem) or "Put the smaller" in str(problem):
            raise
        raise BadAnswer(f"{problem} {hint}") from None


def read_chain(answer: str, chains: list[ChainMenu]) -> str:
    """A chain id from a number in the list, a name, a nickname or an id."""
    text = answer.strip()
    if text.isdigit():
        n = int(text)
        if 1 <= n <= len(chains):
            return chains[n - 1].id
        raise BadAnswer(f"Pick a number from 1 to {len(chains)}.")
    chain_id = _Menus(chains).resolve(text)
    if chain_id is None:
        names = ", ".join(c.name for c in chains)
        raise BadAnswer(f'"{_shown(text)}" isn\'t a chain ComboBite covers. Pick a number, or one of: {names}.')
    return chain_id


def _sizes_of(chain: ChainMenu) -> dict:
    """Loose spelling -> the menu's size: "10 piece" -> "10 pc", "med" -> "medium"."""
    sizes = {}
    for item in chain.items:
        for size in item.get("sizes") or ["regular"]:
            sizes[_key(size)] = size
    for short, size in SIZE_WORDS.items():
        if _key(size) in sizes:
            sizes[short] = sizes[_key(size)]
    return sizes


def _take_size(words: list, sizes: dict, at_start: bool):
    """A size at the start (or end) of the words, longest first."""
    for n in (3, 2, 1):
        if len(words) <= n:
            continue
        part = words[:n] if at_start else words[-n:]
        size = sizes.get(" ".join(part))
        if size is not None:
            return size, (words[n:] if at_start else words[:-n])
    return None, words


def _match_food(name: str, chain: ChainMenu) -> tuple[str | None, str | None]:
    """(item id, None) or (None, category) for a name, or raises BadAnswer."""
    names = {i["id"]: i["name"] for i in chain.items}
    singular = re.sub(r"(?<=[a-z])s$", "", name)  # "cokes" -> "coke", "big macs" -> "big mac"
    for attempt in dict.fromkeys([name, singular, SYNONYMS.get(name), SYNONYMS.get(singular)]):
        if not attempt:
            continue
        item_id = _find(attempt, names)
        if item_id:
            return item_id, None
        category = _plural(attempt, chain.categories)
        if category:
            return None, category
        # A word or phrase inside exactly one item's name: "quarter pounder", "nuggets".
        inside = [i for i, n in names.items() if len(attempt) >= 3 and attempt in _key(n)]
        if len(inside) == 1:
            return inside[0], None
        if len(inside) > 1:
            listed = ", ".join(names[i] for i in inside)
            raise BadAnswer(f'"{name}" could be {listed}. Which one?')
    keys = {_key(n): i for i, n in names.items()}
    close = difflib.get_close_matches(name, list(keys) + list(chain.categories), n=3, cutoff=0.75)
    if len(close) == 1 or (close and difflib.SequenceMatcher(None, name, close[0]).ratio() >= 0.85):
        best = close[0]
        return (keys[best], None) if best in keys else (None, best)
    hint = f" Did you mean {', '.join(close)}?" if close else ' Type "menu" to see what it sells.'
    raise BadAnswer(f'I couldn\'t find "{_shown(name)}" at {chain.name}.{hint}')


def read_items(answer: str, chain: ChainMenu) -> list[dict]:
    """Wanted items from "2 big macs, large fries, a drink". Empty when skipped."""
    text = answer.strip().lower()
    if text in SKIP_WORDS:
        return []
    sizes = _sizes_of(chain)
    by_id = {i["id"]: i for i in chain.items}
    wanted = []
    for part in [p for p in re.split(r",|;|\band\b|\bplus\b|&|\+", text) if p.strip()]:
        words = _key(part).split()
        quantity = 1
        size = None
        # "10 pc nuggets": a size that starts with a number isn't a quantity.
        size, words = _take_size(words, sizes, at_start=True)
        if size is None and words:
            if words[0].isdigit():
                quantity, words = int(words[0]), words[1:]
            elif words[0] in NUMBER_WORDS:
                quantity, words = NUMBER_WORDS[words[0]], words[1:]
                if words[:1] in (["couple"], ["pair"], ["dozen"]):
                    quantity, words = NUMBER_WORDS[words[0]], words[1:]
                if words[:1] == ["of"]:
                    words = words[1:]
            elif re.fullmatch(r"x?\d+x?", words[-1]) and len(words) > 1:  # "big mac x2"
                quantity, words = int(words[-1].strip("x")), words[:-1]
            size, words = _take_size(words, sizes, at_start=True)
            if size is None:
                size, words = _take_size(words, sizes, at_start=False)
        if not words:
            raise BadAnswer(f'"{_shown(part.strip())}" doesn\'t say what food you want.')
        if quantity < 1:
            raise BadAnswer(f'"{_shown(part.strip())}" asks for none. Leave it out instead.')
        item_id, category = _match_food(" ".join(words), chain)
        if size is not None:
            options = list(by_id[item_id].get("sizes") or ["regular"]) if item_id else sorted(
                {s for i in chain.items if i["category"] == category for s in (i.get("sizes") or ["regular"])})
            if size not in options:
                what = by_id[item_id]["name"] if item_id else f"{category} items"
                only = ", ".join(options)
                raise BadAnswer(f"{what} at {chain.name} come in: {only}. Leave the size out for any size.")
            if size == "regular":
                size = None
        entry = {"item": item_id} if item_id else {"category": category}
        entry.update(quantity=quantity, size=size, add_ons=[])
        wanted.append(entry)
    total = sum(e["quantity"] for e in wanted)
    if total > ITEM_CAP:
        raise BadAnswer(f"That's {total} items; ComboBite plans orders of up to {ITEM_CAP}.")
    return wanted


def menu_lines(chain: ChainMenu) -> list[str]:
    """The menu as shown to the customer when they type "menu" (no prices: the
    optimizer finds those)."""
    lines = [f"{chain.name} sells:"]
    for category in chain.categories:
        items = [i for i in chain.items if i["category"] == category]
        shown = []
        for i in items:
            sizes = [s for s in (i.get("sizes") or []) if s != "regular"]
            shown.append(f"{i['name']} ({', '.join(sizes)})" if sizes else i["name"])
        lines.append(f"  {category}: {'; '.join(shown)}")
    return lines


# ------------------------------------------------------------ the questions -


def _ask(io, question: str):
    answer = io.ask(question)
    if answer is None or answer.strip().lower() in CANCEL_WORDS:
        raise Cancelled()
    return answer


def _until_valid(io, question: str, read, *, chain: ChainMenu | None = None):
    while True:
        answer = _ask(io, question)
        if chain is not None and answer.strip().lower() == "menu":
            for line in menu_lines(chain):
                io.tell(line)
            continue
        try:
            return read(answer)
        except BadAnswer as problem:
            io.tell(f"  {problem}")


def ask_questions(chains: list[ChainMenu], io=None, session_chain: str | None = None,
                  suggested_chain: str | None = None) -> Target:
    """Asks the questions and returns a checked Target. Raises Cancelled when
    the customer stops. `suggested_chain` (a chain the request named) is
    offered as the answer for Enter, ahead of the session chain."""
    io = io or ConsoleIO()
    if not chains:
        raise ValueError("no chains are loaded")
    # A chain the request names wins over the one remembered from earlier
    # requests, the same as when the LLM reads it (task 4.3).
    default = suggested_chain or session_chain
    by_id = {c.id: c for c in chains}

    # 1. Chain.
    io.tell("Chains: " + "  ".join(f"{n}. {c.name}" for n, c in enumerate(chains, 1)))
    if default in by_id:
        question = f"1. Which chain? [Enter for {by_id[default].name}] "
        chain_id = _until_valid(io, question, lambda a: default if not a.strip() else read_chain(a, chains))
    else:
        def required(answer):
            if not answer.strip():
                raise BadAnswer("Pick a chain to continue (a number or a name).")
            return read_chain(answer, chains)
        chain_id = _until_valid(io, "1. Which chain? ", required)
    chain = by_id[chain_id]

    while True:
        # 2-4. Items, budget, calories.
        items = _until_valid(io, '2. What do you want? (e.g. "2 cheeseburgers, large fries"; "menu" to see it; '
                                 "Enter to skip) ", lambda a: read_items(a, chain), chain=chain)
        budget = _until_valid(io, "3. Budget? (e.g. 10 or $8.50; Enter for none) ", read_money)
        low, high = _until_valid(io, '4. Calories? (e.g. "at least 800", "under 1200", "700-900"; Enter for none) ',
                                 read_calories)
        if not items and budget is None and low is None and high is None:
            io.tell("  I need something to look for: some food, a budget or calories. Let's try again.")
            continue

        # The same checks as an LLM reply (task 2.4).
        raw = {"format_version": FORMAT_VERSION, "chain": chain_id, "goal": "cheapest", "max_price_cents": budget,
               "min_calories": low, "max_calories": high, "items": items, "unsupported": []}
        found = reply.check_reply(json.dumps({"target": raw}), request="", chains=chains,
                                  menus_sent=[c.id for c in chains], session_chain=chain_id)
        if found.ok and found.target is not None:
            return found.target
        problems = found.problems or [found.error.to_dict().get("explain", found.error.kind)]
        io.tell("  Those answers don't fit together: " + " ".join(problems) + " Let's try again.")


# -------------------------------------------------------- LLM, then questions -


@dataclass
class Understood:
    """What the customer wants, however it was found out."""

    target: Target | None = None
    error: RequestError | None = None  # the LLM's checked answer that the request can't become a target
    how: str = "llm"  # "llm" or "questions"
    interpretation: reply.Interpretation | None = None  # the LLM's calls, when how == "llm"
    why_questions: str | None = None  # why the LLM wasn't used


def why_not_llm(problem: Exception) -> str:
    """What the customer is told before the questions."""
    reason = getattr(problem, "reason", None)
    return {
        llm.NO_KEY: "No LLM is set up, so I can't read requests in plain English.",
        llm.BAD_KEY: "The LLM key was turned down, so I can't read requests in plain English right now.",
        llm.OFFLINE: "I can't reach the LLM (is the internet down?), so I can't read requests in plain English.",
        llm.TIMEOUT: "The LLM didn't answer within 10 seconds.",
        llm.BUSY: "The LLM is busy or its free limit is used up for now.",
        llm.NO_CREDIT: "The LLM account is out of credit.",
    }.get(reason, "I couldn't make sense of that request." if isinstance(problem, reply.CouldNotInterpret)
          else "The LLM can't be used right now.")


def understand(request: str, chains: list[ChainMenu], io=None, session_chain: str | None = None,
               client=None, make_client=llm.client_from_env) -> Understood:
    """The LLM first (tasks 2.3-2.5); step-by-step questions if it can't be
    used. Raises Cancelled when the customer stops the questions, and
    prompt.RequestTooLong for an empty or too-long request."""
    io = io or ConsoleIO()
    try:
        client = client if client is not None else make_client()
        result = reply.interpret(request, chains, client, session_chain)
        return Understood(target=result.target, error=result.error, how="llm", interpretation=result)
    except reply.USE_QUESTIONS_INSTEAD as problem:
        why = why_not_llm(problem)
    io.tell(f"{why} Let's do it step by step instead (type \"cancel\" to stop).")
    mentioned = prompt.chains_mentioned(request, chains)
    target = ask_questions(chains, io, session_chain, mentioned[0] if len(mentioned) == 1 else None)
    return Understood(target=target, how="questions", why_questions=why)
