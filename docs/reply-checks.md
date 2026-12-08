# Checking the LLM's reply (task 2.4)

The LLM reads a request and answers with JSON (the prompt is in
[request-prompt.md](request-prompt.md)). ComboBite never uses that answer as
it comes back. `frontend/combobite/reply.py` checks it against the menus the
engine loaded, fixes small certain mistakes, and asks the LLM once more when
something is wrong. Only a checked target ever reaches the optimizer.

## The steps

```
request ──> prompt (2.3) ──> LLM (2.2) ──> reply checks (2.4) ──> checked target or request error
                               ^                    │
                               └── asked again ─────┘  (once, with the list of problems)
```

1. **Read** the reply: one JSON object, either `{"target": ...}` or
   `{"error": ...}`.
2. **Shape:** a target has the target format's fields and types
   ([target-format.md](target-format.md)); an error is one of the five kinds,
   with its fields.
3. **Meaning**, using the loaded menus:
   - the chain is one ComboBite covers, and its menu was in the prompt
   - every item, category, size and add-on is on that chain's menu
   - no negative budget or calories, and no budget in dollars by mistake
     (`10` for "$10")
   - `most_calories` has a budget
   - an error reply is really an error: an "unknown" chain that ComboBite
     does cover, or an "item not on the menu" that is on it, is sent back

## Fixed without asking again

Mistakes with only one possible meaning are fixed in place and listed, so
they never cost a second call:

| The reply has | Becomes |
|---|---|
| A markdown code fence, or text around the JSON | Just the JSON |
| A target without `{"target": ...}` around it | Wrapped |
| No `format_version` | `1` |
| A chain, item or add-on by name ("McDonald's", "Big Mac", "Add Cheese") | Its id |
| A size in other words or capitals ("10 piece", "Large") | The menu's spelling ("10 pc", "large") |
| A plural category ("burgers") | The category ("burger") |
| The same item listed twice | One entry with the quantities added |
| No chain, when one was picked this session | The session chain |
| An `item_not_on_menu` fallback category the chain doesn't have | `null` |
| A calorie minimum above the maximum | A `contradiction` error |
| A budget with no items and no calorie limits, goal `cheapest` | Goal `most_calories` |
| No flag for a diet, health word or removed topping in the request ("vegetarian", "no pickles") | Added to `unsupported` ([ignored-parts.md](ignored-parts.md)) |

## Asking again

For anything else, the LLM gets its own reply back with a list of what's
wrong, for example:

```
Your reply can't be used yet:
- items[1]: fries doesn't come in "large"; its sizes are medium. Use one of those, or null if the customer named none.
Reply again with exactly one JSON object that fixes these, following the same rules.
```

- **One more try.** If the second reply is still wrong, ComboBite gives up
  on the LLM for that request (`CouldNotInterpret`).
- **A missing menu isn't a mistake.** The prompt only sends the menus a
  request seems to need. If the LLM answers for a chain whose menu wasn't
  sent (a typo like "taco bel" next to another chain's name), ComboBite asks
  again from the start with that menu, without using up the one retry.
- **At most three calls** per request, whatever happens.

When the LLM gives up or can't be reached (`USE_QUESTIONS_INSTEAD`), the
front end asks step-by-step questions instead
([step-by-step.md](step-by-step.md)).

## The test cases

`tests/bad_replies.json` has 57 replies an LLM could send, written before the
checks: not JSON, cut off, wrapped in prose, made-up items, another chain's
item, sizes that don't exist, dollars instead of cents, an "unknown" chain
ComboBite covers, and more. Each says what must happen: the checked target or
error, the problem the LLM is told about, or the menu to send.

`frontend/tests/test_reply.py` runs them all, and also checks the other way:
every right answer in `tests/parser_samples.json` passes the checks with no
changes, so the checks never reject a correct reply.

## Trying it

```
.\.venv\Scripts\combobite.exe --parse "two cheeseburgers and a large fries at mcdonalds"
.\.venv\Scripts\combobite.exe --parse "a whopper and large fries from BK"
.\.venv\Scripts\combobite.exe --parse "a baconator" --session-chain wendys
```

Each call is listed with its time, tokens, the menus sent, any problems (and
the retry), and anything fixed, then the checked target or request error.
Burger King's fries only come in medium, so the second request shows the
checks at work if the LLM writes `large`.
