"""The ordering prompt: what plain `combobite` runs (task 1.2, use case 1).

ComboBite greets the customer, lists the chains it has menus for, and asks
what they're hungry for. Then it loops, reading one line at a time:

    help              example requests and how to quit
    quit / exit / q   leave (so do Ctrl+Z / Ctrl+D and Ctrl+C)
    a blank line      "I couldn't find an order in that" and example requests
    anything else     a food request: read by the LLM (or step-by-step
                      questions when it can't be used, task 2.6), shown as a
                      "Looking for" line (task 1.5) with anything ignored
                      (task 2.5), then searched by the engine

The chain from the last request is remembered for the next one, until the
customer names a different chain.

Still to come in later tasks: picking a chain from a numbered list and the
chain messages (1.3), offering a category for an item a chain doesn't sell
(1.4), the order layout (4.1), the no-valid-order and missing-calorie
messages (4.2), "Why this order" (5.1) and the full help text (10.2). The
result printed here is a short readable version until then.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from combobite import engine, ignored, llm
from combobite.prompt import RequestTooLong
from combobite.questions import Cancelled, ConsoleIO, understand
from combobite.summary import looking_for, money

QUIT_WORDS = {"quit", "exit", "q", "bye", "goodbye"}
HELP_WORDS = {"help", "?", "h", "examples"}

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
        self.io.tell('To leave, type "quit" (or press Ctrl+Z then Enter; Ctrl+D on Mac and Linux).')

    def no_order_found(self) -> None:
        self.io.tell("I couldn't find an order in that. Try something like:")
        for example in EXAMPLES[:3]:
            self.io.tell(f"  {example}")

    def order(self, request: str) -> None:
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
            self.request_error(understood.error)
            return
        target = understood.target
        if target.chain is None:
            names = _names([c.name for c in self.report.chains])
            self.io.tell(f"Which chain should I look at? I have menus for {names}.")
            self.io.tell("Type your request again with one of them in it.")
            return
        if target.chain != self.chain and self.chain is not None:
            self.io.tell(f"Switching to {self._name(target.chain)}.")
        self.chain = target.chain

        self.io.tell(looking_for(target, self.report.chains))
        for note in ignored.notes(target.unsupported):
            self.io.tell(note)
        try:
            result = self.solver(target, self.data_folder)
        except (engine.EngineNotFound, engine.SolveProblem) as problem:
            self.io.tell(f"Something went wrong searching that menu: {problem}")
            return
        self.show_result(result)

    def request_error(self, error) -> None:
        names = _names([c.name for c in self.report.chains])
        if error.kind == "not_food":
            self.no_order_found()
        elif error.kind == "unknown_chain":
            self.io.tell(f"I don't have a menu for {error.chain_text}. I have menus for {names}.")
            self.io.tell("I plan an order for one chain at a time.")
        elif error.kind == "multiple_chains":
            these = _names([self._name(c) for c in error.chains])
            self.io.tell(f"I plan an order for one chain at a time. Which one: {these}?")
        elif error.kind == "contradiction":
            why = f" ({error.explain})" if error.explain else ""
            self.io.tell(f"That asks for things that can't all be true{why}. Which did you mean? Try it again.")
        elif error.kind == "item_not_on_menu":
            chain = self._name(error.chain)
            self.io.tell(f"{chain} doesn't sell {error.item_text}.")
            if error.fallback_category:
                self.io.tell(f'To look for any {error.fallback_category} there instead, try "any '
                             f'{error.fallback_category} at {chain}".')

    # ------------------------------------------------------------ results --

    def _name(self, chain_id: str) -> str:
        chain = self.report.chain(chain_id)
        return chain.name if chain else chain_id

    def _thing_name(self, entry: dict, chain) -> str:
        items = {i["id"]: i["name"] for i in chain.items}
        if "item" in entry and "contents" not in entry:
            size = entry.get("size")
            name = items.get(entry["item"], entry["item"])
            return f"{size} {name}" if size and size != "regular" else name
        deals = {d["id"]: d["name"] for d in chain.combos + chain.bundles}
        deal = entry.get("combo") or entry.get("bundle")
        name = deals.get(deal, deal)
        if entry.get("upsize"):
            name += f" ({entry['upsize']})"
        inside = []
        for part in entry.get("contents", []):
            size = part.get("size")
            part_name = items.get(part["item"], part["item"])
            inside.append(f"{size} {part_name}" if size and size != "regular" else part_name)
        return f"{name}: {', '.join(inside)}" if inside else name

    def show_result(self, result: dict) -> None:
        """A short readable result. Task 4.1 replaces this with the full order
        layout, and 4.2 with the no-valid-order and missing-calorie messages."""
        chain = self.report.chain(self.chain)
        kind = result["result"]
        if kind == "too_many_items":
            self.io.tell("That's more than 10 items. ComboBite plans orders of up to 10 at a time.")
            return
        if kind == "no_valid_order":
            self.io.tell("Nothing on this menu meets all of that.")
            for alt in result.get("nearest", []):
                without = {"budget": "Without the budget", "min_calories": "Without the calorie minimum",
                           "max_calories": "Without the calorie maximum",
                           "calorie_limits": "Without the calorie limits"}.get(alt["dropped"], "Closest")
                self.io.tell(f"  {without}: {money(alt['total_cents'])} for {alt['calories']:,} calories")
            return
        calories = f"{result['calories']:,} calories" + ("" if result.get("calories_complete", True)
                                                          else " (some items have no calorie data)")
        self.io.tell(f"Best order: {money(result['total_cents'])}, {calories}")
        for entry in result["order"]:
            self.io.tell(f"  {entry['quantity']} x {self._thing_name(entry, chain)}")
        if not result.get("all_single_items") and result.get("savings_cents", 0) > 0:
            self.io.tell(f"Ordered one at a time it would cost {money(result['separately_cents'])}, "
                         f"so this saves {money(result['savings_cents'])}.")


def run(report: engine.StartupReport, data_folder=engine.DEFAULT_DATA_FOLDER, io=None) -> int:
    """Starts the ordering prompt for the chains in `report`."""
    return Session(report, io or ConsoleIO(), data_folder).run()
