# The "Looking for" summary line (task 1.5)

Above every result, ComboBite prints one line saying how it understood the
request, so a misunderstanding is easy to spot (use case 1). If the line is
wrong, the customer simply types the request again in other words. The code
is `frontend/combobite/summary.py`.

```
Looking for: McDonald's, 2 x Cheeseburger, large World Famous Fries, $12.00 max
```

## What's in it

The line is built only from the checked target, in this order:

| Part | Shown as | When the target leaves it out |
|---|---|---|
| Chain | the menu's name: `McDonald's` | `any chain` |
| Items | `2 x Big Mac`, `large World Famous Fries`, `10 pc Chicken McNuggets`, `Classic Burger + Add Cheese` | left out |
| Kinds of food | `any burger`, `any large drink` | left out |
| Budget | `$10.00 max` | left out |
| Budget, most-food goal | `most calories for $10.00` | left out |
| Calories | `600+ calories`, `up to 900 calories`, `700-900 calories` | left out |

Item ids are always shown by the menu's names, never as ids. A quantity is
shown only when it's more than one.

## Examples

| Target | Line |
|---|---|
| McDonald's, $10 budget, at least 600 calories | `Looking for: McDonald's, $10.00 max, 600+ calories` |
| Taco Bell, most food for $10 | `Looking for: Taco Bell, most calories for $10.00` |
| Wendy's, a chicken sandwich and a large drink, 700-900 calories | `Looking for: Wendy's, any chicken, any large drink, 700-900 calories` |
| No chain yet, a burger and a drink | `Looking for: any chain, any burger, any drink` |
| Burger King, a Whopper, under $9.99, up to 800 calories | `Looking for: Burger King, Whopper, $9.99 max, up to 800 calories` |
| Just a chain | `Looking for: Wendy's` |

## Money

Prices are whole cents everywhere in ComboBite, and the line formats them
with whole-number arithmetic (dollars and cents from one division), never
floating point, so it can't show `$9.999` (the workbook's risk for this
task). The tests check every amount from $0.00 to $100.00.

## Long lines

The order display keeps lines under 80 characters (task 4.1), so a longer
summary wraps after a comma, never inside a part, with the rest lined up
under the first part:

```
Looking for: McDonald's, 2 x Big Mac, large World Famous Fries,
             10 pc Chicken McNuggets, large Coca-Cola, $20.00 max,
             1,500+ calories
```

## Where it shows

- `--parse` and `--questions` print it first, then what was ignored
  ([ignored-parts.md](ignored-parts.md)), then the checked target.
- The ordering prompt (task 1.2) prints it above every result.

## Tests

`frontend/tests/test_summary.py` checks eight targets (the workbook asks for
6-8), including ones with missing fields: no items, no chain, no budget or
calories, only a chain. It also checks every target in the parser samples
(names shown, ids never shown, nothing like "None"), money for every amount
up to $100, the calorie wording, add-ons, wrapping, and where the line is
printed.
