# "Why this order" (task 5.1)

Under the recommended order ([order-display.md](order-display.md)),
ComboBite explains it in plain language (use case 5). The code is
`frontend/combobite/explain.py`.

```
Looking for: Burger King, Whopper, Classic Fries
Order this:
  1 x Whopper Meal
          Whopper, medium Classic Fries, medium Coca-Cola
Total: $11.49, 1,380 calories
Why this order:
  - Ordered one at a time, these items would cost $15.57, so the Whopper Meal
    saves you $4.08.
  - The Whopper Meal comes with a medium Coca-Cola you didn't ask for, but it's
    still $0.39 cheaper than ordering just what you asked for ($11.88).
  - The next-best order costs $0.39 more ($11.88): medium Classic Fries and
    Whopper, ordered separately.
```

## The sentences

Each is a fixed template filled in with numbers the optimizer calculated
(task 3.5). They print in this order, and only when they apply:

| Sentence | When | Numbers from the engine |
|---|---|---|
| Ordered one at a time, these items would cost **$X**, so the **deal** saves you **$Y**. | The order has a deal and the saving is above $0.00 | `separately_cents`, `savings_cents` |
| The **deal** comes with **a medium Coca-Cola** you didn't ask for, but it's still **$Y** cheaper than ordering just what you asked for (**$X**). | A deal brings food that wasn't asked for, and it's still cheaper | `extras`, `wanted_only_cents` minus `total_cents` |
| The **deal** comes with **another Big Mac** you didn't ask for, which helps reach **1,300** calories for less. | The extra food is what reaches a calorie goal | `extras`, the customer's calorie minimum |
| **A Baked Apple Pie** is there to reach **800** calories, the cheapest way to get there. | A single item was added for a calorie goal | `extras`, the customer's calorie minimum |
| Upsizing the **combo** to **large** was the cheapest way to reach **1,400** calories. | An upsized combo with a calorie goal (otherwise: "was cheaper than getting those sizes any other way") | `upsized`, the order |
| The next-best order costs **$Y** more (**$X**): **what it is**. | There's a different order that costs more | `next_best.costs_more_cents`, `next_best.total_cents` |
| The next-best order gets **170** fewer calories (**990** for **$5.00**): **what it is**. | The goal is the most food for the money | `next_best.fewer_calories`, `.calories`, `.total_cents` |

"What it is" is the next-best order in a phrase: "the $5 Meal Deal", "2 x
Big Mac and large World Famous Fries, ordered separately".

## The rules that keep it honest

The workbook's risk for this task: a template could claim savings that
don't exist. So:

- **Every number comes from the engine's result** (or is the customer's own
  calorie limit). The LLM never writes a word or a number here.
- **Savings are only claimed when they're above $0.00**, and only when the
  order has a deal. "Cheaper than ordering just what you asked for" is only
  said when it is.
- The only arithmetic in Python is one subtraction of two engine totals
  (what just the asked-for items cost, minus the order's total), in whole
  cents.

## Still to come (task 5.2)

The special cases: saying plainly when no deal helps ("ordering these
separately is cheapest"), naming an equal-price order and why the other was
shown, explaining a nearest alternative, and ending with the date the
prices were checked and the tax and location reminder.

## Tests

`frontend/tests/test_explain.py` follows the workbook's test: six
explanations from the real engine, one for each kind of sentence, with every
dollar amount and calorie count in them checked against the optimizer's
result (menu names are taken out first, since "2 for $6" has a number of its
own). The same check runs over every optimizer case with an order, which
also checks no saving is claimed at $0.00 or below and every line fits 80
columns. The six are also checked word for word, and each template is
tested without the engine.
