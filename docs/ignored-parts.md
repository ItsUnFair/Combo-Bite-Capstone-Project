# Reporting ignored parts of a request (task 2.5)

Some things a customer asks for can't be searched for with menu data:
"vegetarian", "no pickles", "healthy", "for pickup at 5". ComboBite never
drops them silently. The LLM lists them in the target's `unsupported` field
in the customer's own words, and ComboBite says which ones it ignored and
why, so the customer isn't misled into thinking the result accounts for them
(use case 2). The code is `frontend/combobite/ignored.py`.

## The notes

Each phrase gets a reason. Phrases with the same reason share one line, and
every phrase is named:

| Reason | For phrases like | Note |
|---|---|---|
| Diet | vegetarian, vegan, gluten free, halal, nut allergy, no beef | I can't filter by ingredients or diets, so 'vegetarian' was ignored. |
| Changes | no pickles, extra cheese, hold the mayo, sauce on the side, don't add salt | I can't change how items are made, so 'no onions' and 'extra pickles' were ignored. Ask for that when you order. |
| Health | healthy, low sodium, high protein | I can't judge how healthy food is, so 'healthy' was ignored. A calorie limit works instead, like "under 600 calories". |
| Taste | nothing spicy, the best one | I can't tell how food tastes, so 'nothing spicy' was ignored. |
| Service | for pickup at 5, delivery, my app coupon, the closest one | I can't handle pickup, delivery, times, coupons or app deals, so 'for pickup at 5' was ignored. ComboBite only compares menu prices. |
| Anything else | make it a happy meal toy | I can't act on that, so 'make it a happy meal toy' was ignored. |

Two of the notes end with what the customer can do instead. Phrases are
shown on one line and cut at 60 characters, so a long reply can't flood the
screen.

## The safety net

The workbook names the risk for this task: the LLM may quietly drop a phrase
instead of flagging it, so "a vegetarian burrito" comes back as just a
burrito. The prompt's rules and examples ask it to flag every such phrase
(task 2.3), and the reply checks (task 2.4) also look in the request itself.
Any of these that the reply didn't flag is added to `unsupported`, and the
fix is listed:

- diets: vegetarian, vegan, gluten-free, dairy-free, keto, halal, kosher...
- health: healthy, low-carb, low-fat, low-sodium, sugar-free, high-protein
- toppings removed: "no", "without" or "hold the" + onions, pickles,
  lettuce, tomato, cheese, mayo, sauce, ice, bun, bacon...

The list is narrow on purpose. It only has words that can never be an item,
size, budget or calorie limit. "Extra" is left out because of "extra large",
"spicy" because of Spicy Chicken Sandwich, and every word is matched whole,
so "no iced tea" isn't "no ice". A phrase already flagged in other words
("gluten free" for "gluten-free", "no pickles or onions") isn't added twice.

## Trying it

```
.\.venv\Scripts\combobite.exe --parse "a vegetarian burrito at taco bell"
.\.venv\Scripts\combobite.exe --parse "whopper with no onions and extra pickles from BK"
.\.venv\Scripts\combobite.exe --parse 'something healthy under $8 at mcdonalds'
```

A request with a `$` goes in single quotes in PowerShell; in double quotes,
PowerShell reads `$8` as a variable and drops it.

After the checked target, `--parse` prints what the customer is told was
ignored. The ordering prompt ([ordering-prompt.md](ordering-prompt.md))
shows the same lines under the "Looking for" summary.

## Tests

`frontend/tests/test_ignored.py` runs the workbook's test, five requests
with unsupported parts, the whole way through (prompt, scripted LLM reply,
reply checks) and checks each phrase is named exactly once. It also checks
the parser samples with flags (f01–f04), the safety net (with the cases it
must leave alone), and the wording for each reason.
