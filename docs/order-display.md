# The recommended order (tasks 4.1 and 4.2)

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
  calorie data, or "calories unknown" when none of them have any, and a note
  under it says which ones (below).

Depending on the menu, the answer may be a combo, a bundle, separate items
or a mix, and it can differ from what the customer would have guessed:
"cheapest burger and a drink" can come back as two separate items, because
the combo would also make them pay for fries.

## 80 columns

The workbook's risk for this task: long item names can make lines ragged in
narrow terminals. Every line stays under 80 characters (the default Windows
terminal width). A long name wraps under itself rather than under the count,
and what's in a deal wraps under its own indent.

Under the order comes "Why this order" ([why-this-order.md](why-this-order.md)).

## Where the numbers come from

Every number is the engine's (task 3.3): the order, the total and the
calories come from its `solve --json` result. The LLM never sees prices and
never produces a number shown here.

## When nothing meets the whole target (task 4.2)

ComboBite says which part can't be met, then shows the nearest orders, each
with one limit dropped (the engine's relax-one-limit search, task 3.6):

```
Looking for: McDonald's, $5.00 max, 1,500+ calories
Nothing on this menu reaches 1,500 calories for $5.00 or less.
Each of these drops one limit:
  $3.59 over the budget: $8.59 for 1,540 calories
    1 x 2 for $6 Mix & Match
            2 x Big Mac
    1 x large Coca-Cola
  510 calories short: $5.00 for 990 calories
    1 x $5 Meal Deal
            McDouble, 4 pc Chicken McNuggets, small World Famous Fries, small
            Coca-Cola
```

- **The first sentence** is built from the target: "reaches 1,500 calories
  for $5.00 or less", "gets you 2 x Crunchy Taco for $1.00 or less", "gets
  you Big Mac with between 500 and 520 calories".
- **Each alternative says how far it misses** the limit it dropped: "$3.59
  over the budget", "510 calories short", "80 calories over the limit", then
  its price and calories and the full order.
- **Naming the limit** is the workbook's risk for this task: it can be hard
  to tell which single limit caused the failure. The engine tries dropping
  each limit on its own, so when only one of those finds an order, that limit
  is the one that can't be met, and ComboBite says so: "The calorie limit is
  what can't be met. The closest order without it:". When dropping any one
  limit doesn't help, it says that and suggests asking for less.

## Items with no calorie data (task 4.2)

Some menu items have no calorie data (Wendy's Double Stack, Taco Bell's
small and large Pepsi). How that's handled depends on the request:

- **The request has a calorie limit:** those items can't be counted, so the
  engine leaves them out of the search, and ComboBite says how many and which:
  "1 item was left out of the search because the menu has no calorie data
  for it: Double Stack." If that's why nothing fits (a Double Stack under 800
  calories), the closest order without the calorie limit is shown, with
  "calories unknown".
- **It doesn't:** they're searched as usual, the total says "at least", and
  a note names them: "Chocolate Chip Cookie has no calorie data, so the
  calorie total doesn't count it."

## Tests

`frontend/tests/test_no_order.py` follows the workbook's test for 4.2: the
impossible and missing-calorie targets from 3.6 (`mcd_1500_calories_for_5`,
`sample_cookie_with_calorie_limit`, `wendys_double_stack_calorie_limit`,
`sample_cookie_no_calorie_data`) run through the real engine and are checked
line by line. The wording for every kind of limit, alternative and
missing-calorie case is also checked without the engine.

`frontend/tests/test_display.py` follows the workbook's test: a combo, a
bundle, separate items and a mix, each checked line by line, and again with
the real engine when it's built (every line under 80 characters, no ids).
It also covers upsizes, add-ons on single items and inside deals, counting
inside deals, sizes, lining up quantities, incomplete calories, long names
and a narrower width.
