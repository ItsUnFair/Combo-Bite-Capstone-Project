"""The ordering prompt: what plain `combobite` runs (task 1.2, use case 1).

ComboBite greets the customer, lists the chains it has menus for, and asks
what they're hungry for. Then it loops, reading one line at a time:

    help              example requests and how to quit
    chains            the chains as a numbered list, to see or switch (task 1.3)
    quit / exit / q   leave (so do Ctrl+Z / Ctrl+D and Ctrl+C)
    a blank line      "I couldn't find an order in that" and example requests
    anything else     a food request: read by the LLM (or step-by-step
                      questions when it can't be used, task 2.6), shown as a
                      "Looking for" line (task 1.5) with anything ignored
                      (task 2.5), then searched by the engine

The chain is remembered for later requests until the customer names a
different one (task 1.3). When a request names no chain and none is picked
yet, the chains are shown as a numbered list to pick from; a request naming
two chains gets a choice between them; a chain ComboBite has no menu for gets
the list of chains it covers.

When a request asks for an item the chain doesn't sell (a Big Mac at
Wendy's), ComboBite says so and asks whether to search the closest category
instead (any burger), found by looking the item up on every loaded menu
(task 1.4).

The order is shown the way it's placed at the counter (task 4.1).

When nothing meets the whole target, it says which part can't be met and
shows the nearest orders with one limit dropped (task 4.2).

Under the order, "Why this order" explains it with the optimizer's own
numbers (task 5.1).

It covers the special cases too, and ends with the date the prices were
checked (task 5.2).

When the customer picks or names a chain whose prices are over 90 days old,
ComboBite warns once per session that they may be out of date, and carries
on (task 7.2).

Still to come: the full help text (10.2).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import json
import re
import textwrap

from combobite import engine, ignored, llm, reply
from combobite.prompt import RequestTooLong
from combobite.questions import CANCEL_WORDS, BadAnswer, Cancelled, ConsoleIO, read_chain, understand
from combobite.display import calorie_note, no_order_lines, order_lines
from combobite.explain import nearest_lines, price_notice_date, why_lines
from combobite.summary import looking_for, money

QUIT_WORDS = {"quit", "exit", "q", "bye", "goodbye"}
YES_WORDS = {"y", "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "please", "yes please", "sounds good"}
NO_WORDS = {"n", "no", "nope", "nah", "no thanks", "cancel"}
SWAPS = 3  # at most this many "not sold here" swaps for one request
HELP_WORDS = {"help", "?", "h", "examples"}
CHAIN_WORDS = {"chains", "chain", "switch", "switch chain", "change chain"}

EXAMPLES = [
    "under $10, at least 600 calories at McDonald's",
    "two cheeseburgers and a large fries at mcdonalds",
    "what can I get for $8 at Taco Bell",
    "a Whopper meal from BK",
    "a baconator and a medium frosty at wendys",
]


def _names(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


@dataclass
class Session:
    """One customer at the ordering prompt. `io` asks and tells (the terminal,
    or prepared answers in tests); `solver` and `make_client` are swapped in
    tests so they need no engine or LLM."""

    report: engine.StartupReport
    io: object = field(default_factory=ConsoleIO)
    data_folder: object = engine.DEFAULT_DATA_FOLDER
    solver: object = engine.solve
    make_client: object = llm.client_from_env
    chain: str | None = None  # remembered between requests
    warned: set = field(default_factory=set)  # chains already warned about old prices (task 7.2)

    # ----------------------------------------------------------- the loop --

    def run(self) -> int:
        self.greet()
        while True:
            line = self.io.ask("\n> ")
            if line is None:  # Ctrl+Z / Ctrl+D / Ctrl+C
                self.io.tell("Bye!")
                return 0
            if not self.handle(line):
                return 0

    def greet(self) -> None:
        """The greeting. The chains were just listed by the startup line (task 7.1)."""
        self.io.tell("Hi! I find the cheapest way to order fast food.")
        self.io.tell("Tell me what you're hungry for, the way you'd say it to a friend. For example:")
        self.io.tell(f'  "{EXAMPLES[1]}"')
        self.io.tell('Type "help" for more examples, or "quit" to leave.')

    def handle(self, line: str) -> bool:
        """Answers one line. False means the customer is leaving."""
        text = line.strip()
        word = text.lower().rstrip(".!")
        if word in QUIT_WORDS:
            self.io.tell("Bye!")
            return False
        if word in HELP_WORDS:
            self.show_help()
        elif word in CHAIN_WORDS:
            self.switch_chain()
        elif not text:
            self.no_order_found()
        else:
            self.order(text)
        return True

    # ---------------------------------------------------------- answering --

    def show_help(self) -> None:
        self.io.tell("Type what you want the way you'd say it to a friend: the chain, the food,")
        self.io.tell("a budget or a calorie limit, in any order. ComboBite finds the cheapest way")
        self.io.tell("to order it, counting every combo and deal. Some examples:")
        for example in EXAMPLES:
            self.io.tell(f"  {example}")
        self.io.tell(f"Chains: {_names([c.name for c in self.report.chains])}.")
        self.io.tell('Type "chains" to see them as a list or switch to another one.')
        self.io.tell('To leave, type "quit" (or press Ctrl+Z then Enter; Ctrl+D on Mac and Linux).')

    def no_order_found(self) -> None:
        self.io.tell("I couldn't find an order in that. Try something like:")
        for example in EXAMPLES[:3]:
            self.io.tell(f"  {example}")

    def order(self, request: str, picked_from_two: bool = False, swaps_left: int = SWAPS) -> None:
        try:
            understood = understand(request, self.report.chains, self.io, self.chain,
                                    make_client=self.make_client)
        except RequestTooLong as problem:
            self.io.tell(str(problem))
            return
        except Cancelled:
            self.io.tell("OK, never mind.")
            return

        if understood.error is not None:
            if understood.error.kind == "multiple_chains" and not picked_from_two:
                self.choose_one_of(request, understood.error.chains)
            elif understood.error.kind == "item_not_on_menu" and swaps_left > 0:
                self.not_sold_here(request, understood.error, swaps_left)
            else:
                self.request_error(understood.error)
            return
        target = understood.target
        if target.chain is None:
            target = self.pick_chain_for(target)
            if target is None:
                return
        if target.chain != self.chain and self.chain is not None:
            self.io.tell(f"Switching to {self._name(target.chain)}.")
        self.use_chain(target.chain)
        if not target.items and target.max_price_cents is None and target.min_calories is None \
                and target.max_calories is None:
            # Only a chain ("wendys"): the customer is picking one.
            self.io.tell(f"OK, {self._name(target.chain)}. What would you like?")
            return

        self.io.tell(looking_for(target, self.report.chains))
        for note in ignored.notes(target.unsupported):
            self.io.tell(note)
        try:
            result = self.solver(target, self.data_folder)
        except (engine.EngineNotFound, engine.SolveProblem) as problem:
            self.io.tell(f"Something went wrong searching that menu: {problem}")
            return
        self.show_result(result, target)

    def request_error(self, error) -> None:
        names = _names([c.name for c in self.report.chains])
        if error.kind == "not_food":
            self.no_order_found()
        elif error.kind == "unknown_chain":
            self.io.tell(f"I don't have a menu for {error.chain_text}. I plan an order for one chain at a time,")
            self.io.tell("and these are the chains I have menus for:")
            self.tell_chain_list()
            self.io.tell("Try your request again with one of them.")
        elif error.kind == "multiple_chains":
            these = _names([self._name(c) for c in error.chains])
            self.io.tell(f"I plan an order for one chain at a time, so I can't look at {these} together.")
            self.io.tell(f"Try your request again with just one of them. I have menus for {names}.")
        elif error.kind == "contradiction":
            why = f" ({error.explain})" if error.explain else ""
            self.io.tell(f"That asks for things that can't all be true{why}. Which did you mean? Try it again.")
        elif error.kind == "item_not_on_menu":
            self.io.tell(f"{self._name(error.chain)} doesn't sell {error.item_text} either. "
                         "Try your request again in other words.")

    # ------------------------------------------------------------- chains --

    def tell_chain_list(self, among: list | None = None) -> None:
        chains = among or self.report.chains
        for n, chain in enumerate(chains, 1):
            current = "  (current)" if chain.id == self.chain else ""
            self.io.tell(f"  {n}. {chain.name}{current}")

    def pick_chain(self, question: str, among: list | None = None) -> str | None:
        """Shows the chains as a numbered list and reads a number, name or
        nickname. None when the customer presses Enter, types cancel, or
        input ends."""
        chains = among or self.report.chains
        self.tell_chain_list(chains)
        while True:
            answer = self.io.ask(question)
            if answer is None or answer.strip().lower() in CANCEL_WORDS or not answer.strip():
                return None
            try:
                return read_chain(answer, chains)
            except BadAnswer as problem:
                self.io.tell(f"  {problem}")

    def use_chain(self, chain_id: str) -> None:
        """Every way a chain gets picked (named, chosen from the list, the
        `chains` command) comes through here. Task 7.2: the first time in a
        session a chain with prices over 90 days old is used, say so."""
        self.chain = chain_id
        chain = self.report.chain(chain_id)
        if chain is None or not chain.prices_stale or chain_id in self.warned:
            return
        self.warned.add(chain_id)
        for line in stale_warning(chain):
            self.io.tell(line)

    def switch_chain(self) -> None:
        """The `chains` command: see the chains, and switch if wanted."""
        if self.chain:
            self.io.tell(f"I'm looking at {self._name(self.chain)}. The chains I have menus for:")
        else:
            self.io.tell("The chains I have menus for:")
        chain_id = self.pick_chain("Pick a number or name to switch (Enter to keep things as they are): ")
        if chain_id is None or chain_id == self.chain:
            return
        self.use_chain(chain_id)
        self.io.tell(f"OK, {self._name(chain_id)}. What would you like?")

    def pick_chain_for(self, target):
        """A target with no chain (and none picked yet): the customer picks one
        from the list, and the request is checked against that chain's menu
        (reply checks, task 2.4). None when they don't pick."""
        self.io.tell("Which chain should I look at?")
        among = self.report.chains
        while True:
            chain_id = self.pick_chain("Pick a number or name (Enter to cancel): ", among)
            if chain_id is None:
                self.io.tell("OK, never mind.")
                return None
            raw = dict(target.to_dict(), chain=chain_id)
            found = reply.check_reply(json.dumps({"target": raw}), request="", chains=self.report.chains,
                                      menus_sent=[c.id for c in self.report.chains], session_chain=chain_id)
            if found.ok and found.target is not None:
                return found.target
            chain = self.report.chain(chain_id)
            missing = [e.category for e in target.items if e.category and e.category not in chain.categories]
            if missing:
                self.io.tell(f"{chain.name} doesn't have any {_names(missing)}. Pick another chain.")
            else:
                why = re.sub(r"^items\[\d+\]: ", "", (found.problems or ["that doesn't fit its menu"])[0])
                self.io.tell(f"{chain.name} can't do that: {why} Pick another chain.")

    def choose_one_of(self, request: str, chain_ids) -> None:
        """A request naming two or more chains: pick one, and the request is
        read again as being for that chain only."""
        chains = [self.report.chain(c) for c in chain_ids if self.report.chain(c)]
        these = _names([c.name for c in chains])
        self.io.tell(f"I plan an order for one chain at a time, so I can't look at {these} together. Which one?")
        chain_id = self.pick_chain("Pick a number or name (Enter to cancel): ", chains)
        if chain_id is None:
            self.io.tell("OK, never mind.")
            return
        # A self-correction to one chain, which the prompt reads as that chain only (task 2.3).
        self.order(f"{request} ... actually, just {self._name(chain_id)}", picked_from_two=True)

    # ----------------------------------------------------- not sold here --

    def yes_or_no(self, question: str) -> bool:
        """Reads yes or no. Enter, cancel and end of input count as no."""
        while True:
            answer = self.io.ask(question)
            if answer is None:
                return False
            text = answer.strip().lower().rstrip(".!")
            if text in YES_WORDS:
                return True
            if not text or text in NO_WORDS:
                return False
            self.io.tell('  Please answer "yes" or "no".')

    def not_sold_here(self, request: str, error, swaps_left: int) -> None:
        """Task 1.4: the chain doesn't sell an item the request names. Offer
        the closest category on its menu; on yes, read the request again with
        the item swapped for "any <category>"."""
        chain = self.report.chain(error.chain)
        category = closest_category(error.item_text, chain, self.report.chains, error.fallback_category)
        self.io.tell(f"{chain.name} doesn't sell {error.item_text}.")
        if category is None:
            kinds = ", ".join(chain.categories)
            self.io.tell(f"It has nothing like it either (its menu has: {kinds}). Try asking for something else.")
            return
        if not self.yes_or_no(f"Search for any {category} at {chain.name} instead? (yes/no) "):
            self.io.tell("OK. Ask for something else whenever you're ready.")
            return
        # The error reply carries no target, so the request is read again
        # with the swap said outright; the rest of it (budget, other items)
        # stays as the customer asked.
        swapped = f"{request} ... make that any {category} instead of the {error.item_text}, at {chain.name}"
        self.order(swapped, picked_from_two=True, swaps_left=swaps_left - 1)

    # ------------------------------------------------------------ results --

    def _name(self, chain_id: str) -> str:
        chain = self.report.chain(chain_id)
        return chain.name if chain else chain_id

    def show_result(self, result: dict, target) -> None:
        """The engine's answer: the order the way it's placed (task 4.1), or
        what can't be met and the nearest orders (task 4.2), with a note about
        items that have no calorie data, then "Why this order" (task 5.1)."""
        chain = self.report.chain(self.chain)
        kind = result["result"]
        if kind == "too_many_items":
            self.io.tell("That's more than 10 items. ComboBite plans orders of up to 10 at a time.")
            return
        if kind == "no_valid_order":
            for line in no_order_lines(result, target, chain) + nearest_lines(result, target, chain):
                self.io.tell(line)
            return
        for line in order_lines(result, chain) + calorie_note(result, chain) + why_lines(result, target, chain):
            self.io.tell(line)


def stale_warning(chain) -> list:
    """The old-prices warning (task 7.2), wrapped under 80 characters."""
    checked = (chain.prices_checked or {}).get("date")
    when = price_notice_date(checked) if checked else "a while ago"
    age = f" ({chain.price_age_days} days ago)" if chain.price_age_days is not None else ""
    text = (f"Heads up: {chain.name} prices were last checked on {when}{age}, so they may be out of date. "
            "I'll still use them, but the total at the register may be different.")
    return textwrap.wrap(text, width=80, break_on_hyphens=False)


def _key(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower().replace("'", "")).split())


def closest_category(item_text: str, chain, chains: list, llm_guess: str | None = None) -> str | None:
    """The category to search instead of an item `chain` doesn't sell (task
    1.4). Every item in the data files has a category, so this is a lookup,
    not a guess: the item is found on any loaded menu (by name or id, or as a
    whole word in exactly one kind of item's names: "Frosty" is Wendy's
    Chocolate Frosty, a dessert), and its category is used if `chain` has
    it. Only for an item on no menu at all is the LLM's suggestion used.
    None when `chain` has nothing like it."""
    key = _key(item_text)
    singular = re.sub(r"(?<=[a-z])s$", "", key)
    exact, inside = set(), set()
    for menu in chains:
        for item in menu.items:
            names = {_key(item["name"]), _key(item["id"].replace("_", " "))}
            if key in names or singular in names:
                exact.add(item["category"])
            elif any(re.search(rf"\b{re.escape(word)}\b", name) for name in names for word in {key, singular}):
                inside.add(item["category"])
    found = exact or (inside if len(inside) == 1 else set())
    if found:
        matches = [c for c in chain.categories if c in found]
        return matches[0] if matches else None
    return llm_guess if llm_guess in chain.categories else None


def run(report: engine.StartupReport, data_folder=engine.DEFAULT_DATA_FOLDER, io=None) -> int:
    """Starts the ordering prompt for the chains in `report`."""
    return Session(report, io or ConsoleIO(), data_folder).run()
