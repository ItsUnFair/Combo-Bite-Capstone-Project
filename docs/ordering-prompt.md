# The ordering prompt (task 1.2)

Plain `combobite` opens the ordering prompt (use case 1). The code is
`frontend/combobite/session.py`; the command-line flags (`--check-data`,
`--test-optimizer`, `--test-parser` and the rest) are read first in
`frontend/combobite/cli.py`, and without one, ComboBite starts the prompt.

```
ComboBite 0.1.0
Loaded 4 chains: Burger King, McDonald's, Taco Bell and Wendy's.

Hi! I find the cheapest way to order fast food.
Tell me what you're hungry for, the way you'd say it to a friend. For example:
  "two cheeseburgers and a large fries at mcdonalds"
Type "help" for more examples, or "quit" to leave.

> two big macs and a large fries under $12 at mcdonalds
Looking for: McDonald's, 2 x Big Mac, large World Famous Fries, $12.00 max
Order this:
  1 x 2 for $6 Mix & Match
          2 x Big Mac
  1 x large World Famous Fries
Total: $10.49, 1,640 calories
Ordered one at a time it would cost $16.47, so this saves $5.98.

> 
```

## What each line does

| You type | ComboBite |
|---|---|
| `help` (or `?`) | Shows how to ask, six example requests, the commands, the chains, and how to leave (task 10.2, below). |
| `chains` | Lists the chains by number, marks the one in use, and lets you switch (Enter keeps it). |
| `quit`, `exit`, `q`, `bye` | Says "Bye!" and leaves. |
| Ctrl+Z then Enter (Windows), Ctrl+D (Mac, Linux), Ctrl+C | The same as `quit`. The workbook's risk for this task: `input()` raises an error at end of input, so it's caught and treated as quitting. |
| A blank line | "I couldn't find an order in that" and three example requests. |
| A food request | Reads it (below), shows the "Looking for" line and anything ignored, then the cheapest order. |

Commands work in any capitals and with a trailing period ("Quit.").

## A food request

1. **Reading it.** The LLM reads the request ([request-prompt.md](request-prompt.md)),
   and the reply is checked against the menu ([reply-checks.md](reply-checks.md)).
   If the LLM can't be used, ComboBite asks step-by-step questions instead
   ([step-by-step.md](step-by-step.md)); typing `cancel` there goes back to
   the prompt.
2. **When it isn't an order** (the LLM's checked answer is an error):

   | The request | ComboBite says |
   |---|---|
   | Isn't about food ("what's the weather?") | I couldn't find an order in that, with examples |
   | Names a chain it has no menu for | It doesn't have a menu for it, that it plans one chain at a time, and the numbered list of chains it covers |
   | Contradicts itself | Which part it can't make true, and to try again |
   | Names an item the chain doesn't sell | That chain doesn't sell it, and whether to search the closest category instead (task 1.4, below) |

3. **Picking the chain** (task 1.3, below).
4. **The chain is remembered.** After a request for McDonald's, "and a large
   fries" means McDonald's too, until another chain is named ("Switching to
   Wendy's."). Naming only a chain ("wendys") switches to it and asks what
   you'd like, without searching.
5. **The "Looking for" line** ([summary-line.md](summary-line.md)) and any
   ignored parts ([ignored-parts.md](ignored-parts.md)).
6. **The search.** The checked target goes to the C++ engine
   (`engine.solve`, which runs `combobite-engine solve --json` with the
   target in a temporary file that's removed afterwards). The order is shown
   the way it's placed, one line per thing to say at the counter, then the
   total ([order-display.md](order-display.md)), and the savings over ordering
   one at a time. When nothing meets every limit, it says which part can't
   be met and shows the nearest orders with one limit dropped, and it says
   when items were left out for having no calorie data (task 4.2). Under the
   order, "Why this order" explains it with the optimizer's own numbers
   ([why-this-order.md](why-this-order.md)).

## Picking the chain (task 1.3)

**No chain named and none picked yet.** ComboBite lists the chains by number
and reads the choice: a number, a name or a nickname (`2`, `Wendy's`, `BK`,
`mickey d's`). A bad answer is asked again ("Pick a number from 1 to 4."),
and Enter cancels. The request is then checked against that chain's menu
(the same reply checks as task 2.4), so "two tacos" at McDonald's is refused
("McDonald's doesn't have any taco. Pick another chain."), and so is a size
the chain doesn't have.

```
> a burger and a drink
Which chain should I look at?
  1. Burger King
  2. McDonald's
  3. Taco Bell
  4. Wendy's
Pick a number or name (Enter to cancel): 2
Looking for: McDonald's, any burger, any drink
```

**Two or more chains named.** ComboBite plans one chain at a time, so it
lists just the chains named and asks which one. The request is then read
again as being for that chain only: it's sent with "... actually, just
Wendy's" added, a self-correction the request prompt already reads as one
chain (task 2.3). If the reply still names two chains, it asks the customer
to try again with just one.

**A chain it has no menu for.** It says so, explains it plans one chain at a
time, and lists the chains it covers.

Chain names can be written many ways ("Mickey D's", "McD", "BK"). Each
chain's data file has a list of nicknames: the LLM maps names onto them, and
the numbered list accepts them too.

## The help text (task 10.2)

```
How to ask
  Type what you want the way you'd say it to a friend: the chain, the food,
  a budget or a calorie limit, in any order. ComboBite finds the cheapest way
  to order it, counting every combo and deal, and shows how it read your
  request ("Looking for: ...") so you can check it.

Examples
  two cheeseburgers and a large fries at mcdonalds
  a Whopper meal from BK
  what can I get for $8 at Taco Bell
  under $10, at least 600 calories at McDonald's
  a baconator and a medium frosty at wendys
  a spicy chicken sandwich and fries under 900 calories at Wendy's

Commands
  help     show this again
  chains   list the chains by number, or switch to another one
  quit     leave (or press Ctrl+Z then Enter; Ctrl+D on Mac and Linux)

Chains: Burger King, McDonald's, Taco Bell and Wendy's.
Once you name one, it's used for your next requests until you name another.
ComboBite can't filter by ingredients or diets, and prices don't include tax.
```

The examples live in `frontend/combobite/helptext.py`, each with the target
it should become, and the README lists the same six. Each shows something
different: items with a quantity and size, a meal with a chain nickname, a
budget only, a budget with a calorie goal, sizes, and a calorie limit.

The workbook's risk for this task: an example that no longer works would
confuse people. So `frontend/tests/test_help.py` tries every one: each must
pass the reply checks and get an order (not "nothing on this menu") through
the whole ordering prompt with the real engine, and the README must list the
same examples. With a Groq key, the live test also checks the LLM reads each
example as expected:

```
$env:COMBOBITE_LIVE_LLM = "1"
.\.venv\Scripts\pytest.exe frontend/tests/test_help.py
```

## Old prices (task 7.2)

Every chain's data file records the date its prices were checked. When the
customer picks or names a chain whose prices are over 90 days old (the
engine works this out at startup, task 7.1), ComboBite warns them before
the search, and carries on:

```
> a baconator at wendys
Heads up: Wendy's prices were last checked on August 30, 2026 (100 days ago),
so they may be out of date. I'll still use them, but the total at the register
may be different.
Looking for: Wendy's, Baconator
```

The warning shows once per session for each chain, not on every request
(the workbook's risk for this task), however the chain was picked: named in
a request, chosen from the numbered list, or with the `chains` command. To
clear it, refresh the chain's prices (`combobite --refresh-prices`) or
update the date after checking them by hand.

## Items the chain doesn't sell (task 1.4)

When a request names an item the chain doesn't sell, ComboBite says so and
asks whether to search the closest category on that menu instead:

```
> a Big Mac at Wendy's
Wendy's doesn't sell Big Mac.
Search for any burger at Wendy's instead? (yes/no) yes
Looking for: Wendy's, any burger
```

- **The closest category is a lookup, not a guess** (the workbook's risk for
  this task). Every item in the data files has a category, so the item is
  found on any loaded menu (by name, as a plural, or as a whole word in one
  kind of item's names: "Frosty" is Wendy's Chocolate Frosty, a dessert) and
  its category is used if the chain has it. Only an item on no menu at all
  ("Mountain Dew") uses the LLM's suggestion. When the chain has nothing like
  it (a Whopper at Taco Bell, which has no burgers), ComboBite says so and
  offers nothing.
- **Yes** (`y`, `sure`, `ok`...) reads the request again with the swap said
  outright ("... make that any burger instead of the Big Mac, at Wendy's"),
  so the rest of it (the budget, other items) stays as asked. The LLM's "not
  on the menu" answer carries no target, so this is how the swap reaches
  the full request.
- **No** (`n`, Enter, `cancel`, or end of input) searches nothing.
- Anything else is asked again. Two items not sold are asked about one at a
  time, at most three per request.

If the search goes wrong (the engine is missing, or a search takes over 60
seconds), ComboBite says so and the prompt carries on.

## Tests

`frontend/tests/test_session.py` runs whole sessions with prepared answers:
the workbook's test (every command and a blank line), every quit word, end
of input, each kind of request error, remembering and switching chains, the
questions taking over without the LLM, cancelling them, a request that's too
long, a search problem, and each kind of result. Two tests run a request
through the real engine when it's built.

`frontend/tests/test_chain_choice.py` covers task 1.3, following the
workbook's test: no chain (by number, name and nickname, and a chain without
that food or size), a bad number, an unknown chain, two chains (picking,
only the named ones, cancelling), and switching chains mid-session, plus the
`chains` command.

`frontend/tests/test_stale_prices.py` covers task 7.2, following the
workbook's test: it copies the data, sets one file's date back 100 days, and
picks that chain (by name, from the list, with `chains`, and through the
whole program with no LLM), checking the warning shows once per session and
the order still comes. It also checks 90 days is fine and 91 is old.

`frontend/tests/test_not_sold.py` covers task 1.4, following the workbook's
test: four mismatched requests (a Big Mac at Wendy's, a Frosty at
McDonald's, a McCrispy at Burger King, and Baconators at Taco Bell, which
has no burgers), each answered yes and no, plus unclear answers, keeping
the rest of the request, two items in a row, and the lookup itself for
every item on every chain.
