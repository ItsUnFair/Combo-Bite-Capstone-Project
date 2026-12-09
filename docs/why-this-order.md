# "Why this order" (tasks 5.1 and 5.2)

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
Burger King prices were last checked on October 25, 2026. Prices vary by
location and don't include tax, so the total at the register may differ.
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

## The special cases (task 5.2)

| Case | What it says |
|---|---|
| No deal helps (the order is separate items) | "No combo or deal helps here; ordering these separately is cheapest." For the most food for the money: "No combo or deal gets more food for $5.00 than these items on their own." It never invents savings. |
| Only one valid order | No next-best line. |
| Another order costs exactly the same | "Another order costs the same ($4.78): Baked Apple Pie and large Coca-Cola, ordered separately." Then the engine's real reason for showing this one: "This one is shown because it's fewer things to order (1 instead of 3)", or, when that's equal too, "Both are the same number of things to order, so either works." |
| The same order with a different pick inside a deal | "The 2 for $6 Mix & Match could hold a Big Mac and a Quarter Pounder with Cheese instead, for the same price; pick whichever you like." |
| Nothing meets the whole target | Under the nearest orders ([order-display.md](order-display.md)), which limit each relaxes and by how much, against the limit asked for: "The first order meets everything else but goes $3.59 over your $5.00 budget." "The second order is the most food $5.00 buys, 510 calories short of the 1,500 you asked for." |

The reason for an equal-price order comes from the engine's own tie-break
(fewer things to order wins; task 3.3), so the explanation never claims a
reason the engine didn't use.

## The order the lines print in

The workbook's note for this task: several cases can apply at once, so the
order is fixed:

1. savings, or "no deal helps"
2. food a deal brings that wasn't asked for
3. an upsize
4. an equal-price order
5. the next-best order

Then, after every explanation (and after the nearest orders when nothing
fits), the price notice: "McDonald's prices were last checked on October 25,
2026. Prices vary by location and don't include tax, so the total at the
register may differ." The date comes from the chain's data file.

## Tests

`frontend/tests/test_explain_cases.py` follows the workbook's test for 5.2,
one target for each case through the real engine: no combo helps
(`mcd_cheapest_burger_and_drink`), only one valid order
(`tb_drink_under_300_calories`), an equal-price order
(`mcd_600_calories_under_10`), a different pick inside a deal
(`mcd_calorie_goal_extra_sandwich`), and nearest alternatives
(`mcd_1500_calories_for_5`, `wendys_double_stack_calorie_limit`). It also
checks the price notice ends every explanation, the order the lines print
in, and each sentence without the engine.

`frontend/tests/test_explain.py` follows the workbook's test: six
explanations from the real engine, one for each kind of sentence, with every
dollar amount and calorie count in them checked against the optimizer's
result (menu names are taken out first, since "2 for $6" has a number of its
own). The same check runs over every optimizer case with an order, which
also checks no saving is claimed at $0.00 or below and every line fits 80
columns. The six are also checked word for word, and each template is
tested without the engine.
