# The recommended order (task 4.1)

Right below the "Looking for" line ([summary-line.md](summary-line.md)),
ComboBite prints the winning order the way the customer would place it (use
case 4): one line for each thing to say at the counter or tap in the
chain's app, then the total price and total calories. The code is
`frontend/combobite/display.py`.

```
Looking for: Burger King, Whopper, any side, any drink, 1,400+ calories
Order this:
  1 x Whopper Meal
          Whopper, medium Classic Fries, medium Coca-Cola
  1 x 4 pc Crown Nuggets
Total: $14.08, 1,550 calories
```

## Each line

| The engine picked | Shown as |
|---|---|
| A single item | `1 x large World Famous Fries`, `2 x Cheeseburger`, `1 x 10 pc Chicken McNuggets` |
| An item with add-ons | `2 x Classic Burger + Add Cheese + Add Bacon` |
| A combo | `1 x Whopper Meal`, and underneath what to pick for each slot: `Whopper, medium Classic Fries, medium Coca-Cola` |
| An upsized combo | `2 x large Big Mac Meal`, with the larger side and drink underneath |
| A bundle | `1 x 2 for $6 Mix & Match`, and underneath what's in it: `2 x Big Mac` |

- Combos and bundles come first, then single items: the meal, then the
  extras, the way you'd say it.
- Names always come from the menu, never ids. A size is shown only when an
  item comes in more than one (never "regular").
- The same thing twice inside a deal is counted (`2 x Big Mac`).
- Quantities line up when one is 10.
- The total line marks calories as "at least" when some items have no
  calorie data (task 4.2 says how many).

Depending on the menu, the answer may be a combo, a bundle, separate items
or a mix, and it can differ from what the customer would have guessed:
"cheapest burger and a drink" can come back as two separate items, because
the combo would also make them pay for fries.

## 80 columns

The workbook's risk for this task: long item names can make lines ragged in
narrow terminals. Every line stays under 80 characters (the default Windows
terminal width). A long name wraps under itself rather than under the count,
and what's in a deal wraps under its own indent.

## Where the numbers come from

Every number is the engine's (task 3.3): the order, the total and the
calories come from its `solve --json` result. The LLM never sees prices and
never produces a number shown here.

## Tests

`frontend/tests/test_display.py` follows the workbook's test: a combo, a
bundle, separate items and a mix, each checked line by line, and again with
the real engine when it's built (every line under 80 characters, no ids).
It also covers upsizes, add-ons on single items and inside deals, counting
inside deals, sizes, lining up quantities, incomplete calories, long names
and a narrower width.
