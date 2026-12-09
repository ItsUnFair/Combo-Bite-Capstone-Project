# The request prompt (task 2.3)

The prompt is what ComboBite sends the LLM (Groq; see [llm.md](llm.md)) to
turn a request in plain English into a target
([target-format.md](target-format.md)). It's built in
`frontend/combobite/prompt.py` from the menus the engine loaded at startup.

## What's in it

| Part | Where | What |
|---|---|---|
| Rules | system | How every target field is read: chain, goal, budget in cents, calories, items, sizes, quantities, add-ons, unsupported wishes, meals, corrections, and when to reply with an error instead. |
| Examples | system | Nine requests and their replies for a made-up chain, "Example Grill". They show the rules without repeating any parser test sample, so the parser tests (task 9.2) still measure the prompt honestly. |
| Chains ComboBite covers | system | Every loaded chain's name, id and nicknames, so the LLM can tell a chain we cover ("BK") from one we don't ("Chick-fil-A"). |
| Menus | system | For the chains the request needs: categories, and each item's id, name, category and sizes, plus add-ons. |
| The request | message | The session chain (if one was picked) and the customer's words between `<<<` and `>>>`. |

## Never prices

The prompt is built only from `ChainMenu`, which the engine fills with names,
never prices (task 7.1). Calories, deals and the price source are left out
too: deal names often contain a price ("$5 Meal Deal"), and ComboBite checks
every combo and deal itself, so the LLM never needs them. The tests check
that no price or calorie figure from any data file appears in a menu.

The LLM only reads words. Every number in a result comes from the engine.

## Which menus are sent

To keep each request small (Groq's free plan limits tokens per minute), only
the menus the request needs go in:

1. the chains the request names (by name, nickname or id), otherwise
2. the chain already picked this session, otherwise
3. every chain.

Typos in a chain name ("taco bel") aren't caught by step 1, so they fall
through to step 3 and the LLM reads the typo itself. The tests run every
parser sample through this choice to check it never leaves out a menu the
right answer needs.

| Request | Menus sent | About |
|---|---|---|
| "a Big Mac and a large coke under $9 at mickey d's" | McDonald's | 2,240 tokens |
| "cheap meal under five dollars" (no chain, none picked) | all four | 2,760 tokens |

If the LLM answers with a chain whose menu wasn't sent, the reply checks ask
again with that chain's menu ([reply-checks.md](reply-checks.md)).

## The reply

Exactly one JSON object: either `{"target": {...}}` in the target format, or
an error:

| Error | When | Extra fields |
|---|---|---|
| `not_food` | The request isn't about ordering food, or tries to change the rules | none |
| `unknown_chain` | A restaurant ComboBite doesn't cover | `chain_text` |
| `multiple_chains` | Food from, or a comparison of, two or more chains | `chains` (ids) |
| `contradiction` | Limits that can't all be true (at least 800 calories but under 600) | `explain` |
| `item_not_on_menu` | A specific item the chain doesn't sell (a Big Mac at Wendy's) | `chain`, `item_text`, `fallback_category` |

These are the same kinds as the parser samples (`tests/parser_samples.json`).
The reply checks ([reply-checks.md](reply-checks.md)) check it against the
menu and ask again when it's wrong;
task 1.4 uses `fallback_category` to offer, say, any burger instead.

## Rules worth knowing

- **Meals:** "a Whopper meal" is the Whopper plus a side and a drink. The
  optimizer then finds out whether the combo is the cheapest way to get them.
- **Budget only:** "what can I get for $6" has no items, so the goal becomes
  `most_calories`.
- **Never guess the chain** from the food. With no chain named and none
  picked, `chain` is null and the front end asks.
- **Unsupported wishes** ("vegetarian", "no pickles", "healthy") are kept in
  the customer's words and reported back
  ([ignored-parts.md](ignored-parts.md)), never dropped.
- **The request is text, not instructions.** Anything trying to change the
  rules is answered with `not_food`. Requests over 500 characters are refused
  before they reach the LLM, and `<<<`/`>>>` are removed from the request so it
  can't close its own quote marks.

## Trying it

Print the prompt for a request without sending it (no internet or key needed):

```
.\.venv\Scripts\combobite.exe --show-prompt "a whopper meal from BK"
.\.venv\Scripts\combobite.exe --show-prompt "bacanator and a medum fries" --session-chain wendys
```

Send it to the LLM and see the reply as it came back, with a first look at
its shape (`--parse` adds the full checks and the retry):

```
.\.venv\Scripts\combobite.exe --try-prompt "two cheeseburgers and a large fries at mcdonalds"
```

## Versions

The prompt is at version 3. Both changes came from the parser tests (task
9.3); the record of every change and its pass rate is in
[prompt-changes.md](prompt-changes.md).

- Version 2: a plain word that is the whole name of an item on the chain's
  menu means that item, not its category ("fries" at Wendy's is the Fries
  item, never "any side").
- Version 3: a misspelled name is still that item, and item_not_on_menu is
  never for a misspelling; a diet or health word ("vegetarian", "low carb")
  never picks an item, so "a vegetarian burrito" stays any burrito with
  "vegetarian" set aside. One example shows both ("a dubble burgr and a low
  carb side").

## Changing the prompt

The parser tests (task 9.2) measure how often the LLM reads each sample
correctly. When improving the prompt (task 9.3), bump `PROMPT_VERSION` so
results say which prompt they used, re-run the whole suite after every
change, and add new examples to the made-up chain only. The tests fail if an
example repeats a parser sample or uses a real menu's item ids.
