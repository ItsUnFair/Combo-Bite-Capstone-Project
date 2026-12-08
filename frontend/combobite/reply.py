"""Checking the LLM's reply and asking again (task 2.4, use case 2).

The LLM (task 2.2) answers the request prompt (task 2.3) with JSON: a target,
or an error saying why the request can't become one. Nothing it says is
trusted until it's checked here against the loaded menus:

1. Read: one JSON object, either {"target": ...} or {"error": ...}.
2. Shape: the target format (target.py), or a known error kind with its fields.
3. Meaning: the chain is loaded; every item, category, size and add-on is on
   that chain's menu; no negative or dollar-sized budget; no negative
   calories; a goal that fits.

Small, certain mistakes are fixed here and listed in `fixes` (a name instead
of an id, "10 piece" instead of "10 pc", a code fence around the JSON, a
missing chain when one was picked this session...). Anything else is a
problem: the LLM is shown the list and asked once more. If the second reply
is still wrong, interpret() raises CouldNotInterpret, and ComboBite switches
to step-by-step questions (task 2.6), the same as when the LLM can't be
reached (llm.LLMUnavailable).

The test cases are in tests/bad_replies.json. See docs/reply-checks.md.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from combobite import ignored, llm
from combobite.engine import ChainMenu
from combobite.prompt import ERROR_KINDS, PROMPT_VERSION, REPLY_MAX_TOKENS, build_prompt, chains_mentioned
from combobite.target import FORMAT_VERSION, Target, TargetFormatError, WantedItem

MAX_RETRIES = 1  # asking again after a wrong reply (use case 2: one more try)
MAX_CALLS = 3  # including one more call when the reply needs a menu that wasn't sent


@dataclass(frozen=True)
class RequestError:
    """The LLM's checked answer that the request can't become a target."""

    kind: str  # one of prompt.ERROR_KINDS
    chain: str | None = None  # item_not_on_menu
    item_text: str | None = None  # item_not_on_menu
    fallback_category: str | None = None  # item_not_on_menu
    chain_text: str | None = None  # unknown_chain
    chains: tuple = ()  # multiple_chains
    explain: str | None = None  # contradiction

    def to_dict(self) -> dict:
        out: dict = {"error": self.kind}
        if self.kind == "item_not_on_menu":
            out.update(chain=self.chain, item_text=self.item_text, fallback_category=self.fallback_category)
        elif self.kind == "unknown_chain":
            out["chain_text"] = self.chain_text
        elif self.kind == "multiple_chains":
            out["chains"] = list(self.chains)
        elif self.kind == "contradiction" and self.explain:
            out["explain"] = self.explain
        return out


@dataclass
class Checked:
    """What check_reply found in one reply."""

    target: Target | None = None
    error: RequestError | None = None
    problems: list = field(default_factory=list)  # what the LLM is told when asked again
    fixes: list = field(default_factory=list)  # small mistakes fixed here
    need_menu: str | None = None  # the reply used a chain whose menu wasn't sent

    @property
    def ok(self) -> bool:
        return not self.problems and self.need_menu is None and (self.target is not None or self.error is not None)


@dataclass(frozen=True)
class Attempt:
    """One call to the LLM and what its reply checks found."""

    reply: str
    service: str
    seconds: float
    input_tokens: int
    output_tokens: int
    problems: tuple
    fixes: tuple
    need_menu: str | None
    menus_sent: tuple


@dataclass
class Interpretation:
    """A checked answer: a target or a request error, and how it was reached."""

    target: Target | None
    error: RequestError | None
    attempts: list
    prompt_version: int = PROMPT_VERSION

    @property
    def calls(self) -> int:
        return len(self.attempts)

    @property
    def fixes(self) -> list:
        return list(self.attempts[-1].fixes)

    def to_dict(self) -> dict:
        result = {"target": self.target.to_dict()} if self.target else self.error.to_dict()
        return {"result": result, "calls": self.calls, "fixes": self.fixes, "prompt_version": self.prompt_version}


class CouldNotInterpret(Exception):
    """The LLM's replies were still wrong after asking again. ComboBite asks
    step-by-step questions instead (task 2.6)."""

    def __init__(self, attempts: list):
        self.attempts = attempts
        problems = "; ".join(attempts[-1].problems) or "it needed a menu that couldn't be sent"
        super().__init__(f"The LLM's reply still couldn't be used after {len(attempts)} tries ({problems}).")


# When either of these is raised, the front end switches to step-by-step questions (task 2.6).
USE_QUESTIONS_INSTEAD = (llm.LLMUnavailable, CouldNotInterpret)


# ------------------------------------------------------------- matching ---


def _key(text: str) -> str:
    """For comparing names loosely: "Big Mac" = "big_mac", "10 Piece" = "10 pc"."""
    text = text.lower().replace("'", "").replace("’", "")
    words = re.sub(r"[^a-z0-9]+", " ", text).split()
    return " ".join("pc" if w in ("piece", "pieces", "pcs", "pc") else w for w in words)


def _find(value: str, options: dict) -> str | None:
    """The option whose id or name matches `value` loosely. `options` maps id to name."""
    key = _key(value)
    for option_id, name in options.items():
        if key in (_key(option_id), _key(name)):
            return option_id
    return None


def _same(value: str, choices: list) -> str | None:
    """The choice that matches `value` loosely, as spelled in the menu."""
    return next((choice for choice in choices if _key(choice) == _key(value)), None)


class _Menus:
    """The loaded chains, looked up by id, name or nickname."""

    def __init__(self, chains: list[ChainMenu]):
        self.by_id = {c.id: c for c in chains}
        self.chains = chains

    def resolve(self, value) -> str | None:
        """The id of the loaded chain `value` names (its id, name or a nickname)."""
        if not isinstance(value, str) or not value.strip():
            return None
        if value in self.by_id:
            return value
        found = chains_mentioned(value, self.chains)
        return found[0] if len(found) == 1 else None


# ------------------------------------------------------------- reading ---


_FENCE = re.compile(r"^```[A-Za-z]*\s*\n?(.*?)\n?\s*```$", re.DOTALL)


def _read_json(text: str, found: Checked):
    raw = (text or "").strip()
    if not raw:
        found.problems.append("The reply was empty. Reply with exactly one JSON object.")
        return None
    fence = _FENCE.match(raw)
    if fence:
        raw = fence.group(1).strip()
        found.fixes.append("removed a markdown code fence around the JSON")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    if start < 0:
        found.problems.append("The reply isn't JSON. Reply with exactly one JSON object and no other text.")
        return None
    decoder = json.JSONDecoder()
    try:
        data, end = decoder.raw_decode(raw, start)
    except json.JSONDecodeError:
        found.problems.append("The reply isn't JSON (it may be cut off). Reply with exactly one complete JSON object.")
        return None
    rest = raw[end:].strip()
    if rest.startswith("{"):
        try:
            decoder.raw_decode(rest)
            found.problems.append("The reply has more than one JSON object. Reply with exactly one.")
            return None
        except json.JSONDecodeError:
            pass
    found.fixes.append("ignored text around the JSON")
    return data


# --------------------------------------------------------------- errors ---


def _check_error(data: dict, menus: _Menus, menus_sent: set, found: Checked) -> None:
    kind = data.get("error")
    if kind not in ERROR_KINDS:
        found.problems.append(f'"{kind}" isn\'t one of the error kinds: {", ".join(ERROR_KINDS)}.')
        return

    if kind == "unknown_chain":
        text = data.get("chain_text")
        if not isinstance(text, str) or not text.strip():
            found.problems.append('unknown_chain needs "chain_text": the restaurant as the customer wrote it.')
            return
        covered = menus.resolve(text)
        if covered:
            name = menus.by_id[covered].name
            found.problems.append(f'"{text}" is {name}, a chain ComboBite covers (id: {covered}). '
                                  "Reply with a target for it.")
            return
        found.error = RequestError(kind, chain_text=text.strip())

    elif kind == "multiple_chains":
        listed = data.get("chains")
        if not isinstance(listed, list):
            found.problems.append('multiple_chains needs "chains": a list of chain ids.')
            return
        ids = []
        for value in listed:
            chain_id = menus.resolve(value)
            if chain_id is None:
                found.problems.append(f'"{value}" isn\'t a chain ComboBite covers. If the customer named one, '
                                      'reply {"error": "unknown_chain", ...} instead.')
                continue
            if chain_id != value:
                found.fixes.append(f'changed chain "{value}" to its id {chain_id}')
            if chain_id not in ids:
                ids.append(chain_id)
        if found.problems:
            return
        if len(ids) < 2:
            found.problems.append("multiple_chains needs two or more different chains; with one, reply with a target.")
            return
        found.error = RequestError(kind, chains=tuple(ids))

    elif kind == "item_not_on_menu":
        chain_id = menus.resolve(data.get("chain"))
        if chain_id is None:
            found.problems.append(f'"{data.get("chain")}" isn\'t a chain ComboBite covers. If the customer named a '
                                  'restaurant ComboBite doesn\'t cover, reply {"error": "unknown_chain", ...}.')
            return
        if chain_id not in menus_sent:
            found.need_menu = chain_id
            return
        chain = menus.by_id[chain_id]
        text = data.get("item_text")
        if not isinstance(text, str) or not text.strip():
            found.problems.append('item_not_on_menu needs "item_text": the item as the customer wrote it.')
            return
        on_menu = _find(text, {i["id"]: i["name"] for i in chain.items})
        if on_menu:
            found.problems.append(f'"{text}" is on the {chain.name} menu (id: {on_menu}). '
                                  "Reply with a target that uses it.")
            return
        fallback = data.get("fallback_category")
        if fallback is not None and fallback not in chain.categories:
            found.fixes.append(f'dropped fallback_category "{fallback}": {chain.name} has no such category')
            fallback = None
        found.error = RequestError(kind, chain=chain_id, item_text=text.strip(), fallback_category=fallback)

    elif kind == "contradiction":
        explain = data.get("explain")
        found.error = RequestError(kind, explain=explain if isinstance(explain, str) and explain.strip() else None)

    else:  # not_food
        found.error = RequestError(kind)


# -------------------------------------------------------------- targets ---


def _talks_about_dollars(request: str) -> bool:
    text = request.lower()
    return ("$" in text or "dollar" in text or "buck" in text) and "cent" not in text


def _check_items(target: Target, chain: ChainMenu | None, menus: _Menus, found: Checked) -> None:
    if chain is None:
        # No chain yet (categories only): check against every loaded chain.
        categories = sorted({c for m in menus.chains for c in m.categories})
        for i, entry in enumerate(target.items):
            if entry.item:
                found.problems.append('Exact items need a chain. With no chain named and none picked, keep '
                                      '"chain": null and use categories only.')
                return
            match = entry.category if entry.category in categories else _plural(entry.category, categories)
            if match is None:
                found.problems.append(f'items[{i}]: "{entry.category}" isn\'t a category; use one of: '
                                      f'{", ".join(categories)}.')
            elif match != entry.category:
                found.fixes.append(f'changed category "{entry.category}" to "{match}"')
                entry.category = match
        return

    items = {i["id"]: i for i in chain.items}
    names = {i["id"]: i["name"] for i in chain.items}
    add_ons = {a["id"]: a["name"] for a in chain.add_ons}
    for i, entry in enumerate(target.items):
        where = f"items[{i}]"
        if entry.item:
            item_id = entry.item if entry.item in items else _find(entry.item, names)
            if item_id is None:
                found.problems.append(
                    f'{where}: "{entry.item}" isn\'t on the {chain.name} menu. Use an id from its menu or a '
                    'category, or reply {"error": "item_not_on_menu", ...} if the customer asked for something '
                    "it doesn't sell.")
                continue
            if item_id != entry.item:
                found.fixes.append(f'changed item "{entry.item}" to its id {item_id}')
                entry.item = item_id
            sizes = list(items[item_id].get("sizes") or ["regular"])
            what = item_id
        else:
            category = entry.category if entry.category in chain.categories else _plural(entry.category,
                                                                                          chain.categories)
            if category is None:
                found.problems.append(f'{where}: "{entry.category}" isn\'t a {chain.name} category; use one of: '
                                      f'{", ".join(chain.categories)}.')
                continue
            if category != entry.category:
                found.fixes.append(f'changed category "{entry.category}" to "{category}"')
                entry.category = category
            sizes = []
            for item in chain.items:
                if item["category"] == category:
                    sizes += [s for s in (item.get("sizes") or ["regular"]) if s not in sizes]
            what = f"no {category} at {chain.name}"

        if entry.size is not None and entry.size not in sizes:
            size = _same(entry.size, sizes)
            if size is not None:
                found.fixes.append(f'changed size "{entry.size}" to "{size}"')
                entry.size = size
            elif entry.item and sizes == ["regular"]:
                found.problems.append(f'{where}: {entry.item} comes in one size, so "size" must be null.')
            elif entry.item:
                found.problems.append(f'{where}: {entry.item} doesn\'t come in "{entry.size}"; its sizes are '
                                      f'{", ".join(sizes)}. Use one of those, or null if the customer named none.')
            else:
                found.problems.append(f'{where}: {what} comes in "{entry.size}"; the sizes are {", ".join(sizes)}.')

        fixed_add_ons = []
        for add_on in entry.add_ons:
            if not add_ons:
                found.problems.append(f'{where}: {chain.name} has no add-ons; put "{add_on}" in unsupported instead.')
                continue
            add_on_id = add_on if add_on in add_ons else _find(add_on, add_ons)
            if add_on_id is None:
                found.problems.append(f'{where}: "{add_on}" isn\'t an add-on at {chain.name}; its add-ons are '
                                      f'{", ".join(add_ons)}. Put other changes in unsupported.')
                continue
            if add_on_id != add_on:
                found.fixes.append(f'changed add-on "{add_on}" to its id {add_on_id}')
            fixed_add_ons.append(add_on_id)
        entry.add_ons = fixed_add_ons


def _plural(value: str, categories: list) -> str | None:
    """"burgers" -> "burger", "Drinks" -> "drink"."""
    key = _key(value)
    for category in categories:
        if key in (_key(category), _key(category) + "s", _key(category) + "es"):
            return category
    return None


def _combine(target: Target, found: Checked) -> None:
    """Two entries for the same thing (same item or category, size and add-ons) become one."""
    combined: list[WantedItem] = []
    for entry in target.items:
        same = next((c for c in combined if (c.item, c.category, c.size, sorted(c.add_ons)) ==
                     (entry.item, entry.category, entry.size, sorted(entry.add_ons))), None)
        if same is None:
            combined.append(entry)
        else:
            same.quantity += entry.quantity
            found.fixes.append(f"combined two entries for {entry.item or entry.category} into one")
    target.items = combined


def _check_target(data, request: str, menus: _Menus, menus_sent: set, session_chain, found: Checked) -> None:
    if not isinstance(data, dict):
        found.problems.append('"target" must be a JSON object.')
        return
    data = dict(data)
    if "format_version" not in data:
        data["format_version"] = FORMAT_VERSION
        found.fixes.append("added the missing format_version")
    try:
        target = Target.from_dict(data)
    except TargetFormatError as problem:
        found.problems.append(f"{problem}.")
        return

    # The chain.
    chain = None
    if target.chain is None:
        if session_chain is not None:
            target.chain = session_chain
            found.fixes.append(f"used the session chain {session_chain}, since the request names none")
    else:
        chain_id = menus.resolve(target.chain)
        if chain_id is None:
            found.problems.append(
                f'"{target.chain}" isn\'t a chain ComboBite covers. If the customer named a restaurant '
                'ComboBite doesn\'t cover, reply {"error": "unknown_chain", "chain_text": ...}.')
            return
        if chain_id != target.chain:
            found.fixes.append(f'changed chain "{target.chain}" to its id {chain_id}')
            target.chain = chain_id
    if target.chain is not None:
        if target.chain not in menus_sent:
            found.need_menu = target.chain
            return
        chain = menus.by_id[target.chain]

    # The items.
    _check_items(target, chain, menus, found)
    if found.problems:
        return
    _combine(target, found)

    # The numbers.
    budget = target.max_price_cents
    if budget is not None and budget < 0:
        found.problems.append("max_price_cents can't be negative.")
    elif budget is not None and 0 < budget < 100 and _talks_about_dollars(request):
        found.problems.append(f"max_price_cents is {budget} ({budget} cents), but the request is in dollars. "
                              "Budgets are in cents: $10 is 1000.")
    for name in ("min_calories", "max_calories"):
        if (getattr(target, name) or 0) < 0:
            found.problems.append(f"{name} can't be negative.")
    if target.goal == "most_calories" and budget is None:
        found.problems.append('goal "most_calories" needs a budget (max_price_cents); without one use "cheapest".')
    if found.problems:
        return

    if target.min_calories is not None and target.max_calories is not None \
            and target.min_calories > target.max_calories:
        found.fixes.append("turned min_calories above max_calories into a contradiction")
        found.error = RequestError("contradiction", explain=f"at least {target.min_calories} calories but at most "
                                                              f"{target.max_calories}")
        return
    if target.goal == "cheapest" and budget is not None and not target.items \
            and target.min_calories is None and target.max_calories is None:
        target.goal = "most_calories"
        found.fixes.append("changed goal to most_calories: a budget with no items means the most food for it")
    # Task 2.5's safety net: a wish ComboBite can't act on is reported even if the LLM didn't flag it.
    for phrase in ignored.missed(request, target.unsupported):
        target.unsupported.append(phrase)
        found.fixes.append(f"added '{phrase}' to unsupported, since the reply left it out")
    found.target = target


# --------------------------------------------------------------- public ---


def check_reply(text: str, *, request: str, chains: list[ChainMenu], menus_sent, session_chain=None) -> Checked:
    """Checks one reply. `menus_sent` are the chain ids whose menus were in the
    prompt (prompt.Prompt.menus)."""
    found = Checked()
    menus = _Menus(chains)
    data = _read_json(text, found)
    if data is None:
        return found
    if not isinstance(data, dict):
        found.problems.append("The reply must be one JSON object, not a list or a value.")
        return found
    if "target" not in data and "error" not in data and ("format_version" in data or "items" in data):
        data = {"target": data}
        found.fixes.append('wrapped a bare target in {"target": ...}')
    has_target, has_error = "target" in data, "error" in data
    if has_target == has_error:
        found.problems.append('Reply with either {"target": ...} or {"error": ...}' +
                              (", not both." if has_target else "."))
        return found
    if has_error:
        _check_error(data, menus, set(menus_sent), found)
    else:
        _check_target(data["target"], request, menus, set(menus_sent), session_chain, found)
    return found


def feedback(problems: list) -> str:
    """What the LLM is told when it's asked again."""
    lines = "\n".join(f"- {p}" for p in problems)
    return (f"Your reply can't be used yet:\n{lines}\n"
            "Reply again with exactly one JSON object that fixes these, following the same rules.")


def interpret(request: str, chains: list[ChainMenu], client, session_chain: str | None = None) -> Interpretation:
    """Turns a request into a checked target or request error. Raises
    prompt.RequestTooLong, llm.LLMUnavailable, or CouldNotInterpret; for the
    last two, ComboBite asks step-by-step questions instead (USE_QUESTIONS_INSTEAD)."""
    built = build_prompt(request, chains, session_chain)
    messages = list(built.messages)
    attempts: list[Attempt] = []
    retries_left = MAX_RETRIES
    while True:
        reply = client.complete(built.system, messages, REPLY_MAX_TOKENS)
        found = check_reply(reply.text, request=request, chains=chains, menus_sent=built.menus,
                            session_chain=session_chain)
        attempts.append(Attempt(reply=reply.text, service=reply.service, seconds=reply.seconds,
                                input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                                problems=tuple(found.problems), fixes=tuple(found.fixes),
                                need_menu=found.need_menu, menus_sent=tuple(built.menus)))
        if found.ok:
            return Interpretation(target=found.target, error=found.error, attempts=attempts)
        if len(attempts) >= MAX_CALLS:
            raise CouldNotInterpret(attempts)
        if found.need_menu is not None:
            # Not a mistake: the request needed a menu the prompt left out. Ask
            # again from the start with it.
            built = build_prompt(request, chains, session_chain, extra_menus=(found.need_menu,))
            messages = list(built.messages)
            continue
        if retries_left == 0:
            raise CouldNotInterpret(attempts)
        retries_left -= 1
        messages = messages + [{"role": "assistant", "content": reply.text.strip() or "(empty reply)"},
                               {"role": "user", "content": feedback(found.problems)}]
