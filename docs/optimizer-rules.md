# Optimizer rules

These are the rules the optimizer (tasks 3.1 to 3.6) follows when it builds,
prices and picks orders. The hand-calculated test cases in
[`tests/optimizer_cases.json`](../tests/optimizer_cases.json) (task 8.1) were
worked out with exactly these rules, so the code and the cases have to agree
with this page. If a rule changes, change it here, redo the affected cases,
and then change the code.

## What an order is made of

An order is a list of **things to order**, each one of:

- a **single item** in one of its sizes
- a **combo**, with one choice per slot, made large or not (`upsizes`)
- a **bundle**, with one choice per slot (a slot with `count: 2` gets two
  choices, which may be the same)

The same combo, bundle or item can appear more than once. Each one counts as
one thing to order, so two Big Mac Meals are two things.

## Prices

All money is in whole cents.

- Single item: the price of that size.
- Combo: the combo's `price_cents`, plus the upsize's `extra_cents` if it's
  made large, plus the `extra_cents` of every slot choice picked.
- Bundle: the bundle's `price_cents` plus the `extra_cents` of every choice.
- Add-ons: each add-on's `price_cents`, once per item it's on.

Calories are added up the same way: every item in the order, extras like a
combo's drink included, at the size it comes in, plus each add-on's
calories. If any item or add-on has no calorie data, the total counts only
the known values and is marked incomplete.

In the engine this is `price_order` in `engine/src/pricing.cpp` (task 3.2).

## Upsizes

Making a combo large changes the size of each slot named in the upsize's
`resize`, as long as the chosen item comes in that size. A choice that doesn't
come in it (apple slices) stays as it is. Slots that aren't named don't change.

## Meeting the target

An order meets the target when all of these hold:

1. **Every wanted item is covered.** Each unit the target asks for (a
   quantity of 2 is two units) is matched to a *different* item in the order,
   whether it's a single item or part of a combo or bundle. The item has to be
   the named item (or in the named category), and the requested size when one
   is given. A size of `null` means any size.
2. **Extras are allowed.** An order may contain items nobody asked for, such
   as the drink in a combo. They count toward the price and the calories.
3. **Add-ons go only where asked.** A wanted item with add-ons puts them on
   the item that covers it, including an item inside a combo or bundle. The
   add-on has to apply to that item. The optimizer never adds unrequested
   add-ons, even for a budget-only target.
4. **Within the budget**, when there is one (`total <= max_price_cents`).
5. **Within the calorie range**, when there is one. Calories count every item
   in the order, extras included, plus add-ons.
6. **At most 10 things to order.**

A target that asks for more than 10 units in total is refused before the
search starts (`too_many_items`), since it can't fit in 10 things.

## Items with no calorie data

A target **uses calories** when it has a `min_calories`, a `max_calories`, or
the goal `most_calories`.

- If it does, any item size with no calorie data is left out: as a single item
  and as a choice inside combos and bundles. A combo or bundle can still be
  used with its other choices. The number left out is reported.
- If it doesn't, those items are allowed and the calorie total only counts the
  known values; it's marked incomplete.
- `check-data` warns about every item size with no calorie data, so it's no
  surprise when one is left out (task 6.4).
- If leaving them out means nothing meets the target (say, a Double Stack
  under 800 calories), the nearest alternatives below include the order
  without the calorie limit, with its calories marked unknown.

## Picking the winner

- Goal `cheapest`: the lowest total wins.
- Goal `most_calories`: the most calories wins, and the lower total breaks
  ties.
- Still tied: fewer things to order wins, and the other order is recorded as
  an equal-price alternative.
- No order meets the target: the result is `no_valid_order`, with the nearest
  alternatives (below).

Equal-price alternatives are orders with the same total (and the same
calories, for `most_calories`) as the winner. Up to 5 are kept. When two
orders tie on price *and* number of things, the one found first wins, so
the answer is always the same for the same menu.

## When nothing meets the target: nearest alternatives (task 3.6)

When no order meets every part of the target, the optimizer runs the same
fast search again with one limit dropped at a time, and gives back each one
that finds an order, with how far it misses the limit that was dropped:

| Limit dropped | What it searches for | How far it misses |
|---|---|---|
| Budget | The cheapest order that meets everything else | Cents over the budget |
| Calorie minimum | With a budget: the most calories within it. Without one: the cheapest order | Calories short |
| Calorie maximum | The best order for the target's own goal | Calories over |
| Both calorie limits | Only when the target has both, items were left out for having no calorie data, and the goal is `cheapest`: dropping one still leaves them out | (calories unknown) |

They come back in that order, and only one limit is ever dropped from the
original target. Wanted items are never dropped: they're what the customer
asked for. When the order found has items with no calorie data, its calories
are marked unknown instead of giving a miss.

For example, "at least 1,500 calories for $5 or less" at McDonald's has no
valid order. Without the budget, the cheapest way to 1,500 calories is the
2 for $6 with two Big Macs plus a large Coke: $8.59 for 1,540 calories, $3.59
over. Without the calorie minimum, the most calories for $5 is the $5 Meal
Deal: 990 calories, 510 short.

This was checked against a separate brute-force script on random requests
with no valid order, and the fast and plain searches give the same
alternatives.

## How the best order is found (tasks 3.3 and 3.4)

`optimize` in `engine/src/optimizer.cpp` prices each candidate (task 3.2),
drops it if it's over the budget or outside the calorie range, and keeps the
best by the rules above.

### Shortcuts (task 3.4)

Trying every candidate takes minutes or hours on big requests, so the
search stops growing an order as soon as nothing that starts with it can be
within the limits and at least as good as the best order found so far:

- **Over a limit:** it's already over the budget or the calorie maximum.
- **Can't be cheaper (`cheapest`):** what it costs, plus the least the rest
  could cost, is more than the best order's total or the budget. The rest has
  to cover every wanted item still missing, and can't do that for less than
  the menu's lowest price per wanted item (for example $5.00 for 3 items in
  the $5 Meal Deal). It also has to reach any calorie minimum, and can't do
  that for less than the menu's lowest price per calorie.
- **Can't reach the calorie minimum:** even if every remaining place held
  the highest-calorie thing on the menu.
- **No room for the wanted items:** the wanted items still missing can't
  fit in the places left, since no thing on the menu covers more than a
  certain number of them (the most any combo or bundle covers). Without
  this, the early passes, too small to hold every wanted item, tried every
  order of their size (task 4.3).
- **Most calories, before any order is found:** an order that can't reach
  the calorie minimum, or can't pay for the wanted items still missing
  within the budget, is dropped too. Before task 4.3, nothing ruled an order
  out until a first valid one was found, so an impossible request tried
  every order.
- **Can't get more calories (`most_calories`):** even spending the rest of
  the budget at the menu's best calories per cent, and filling every
  remaining place with its highest-calorie thing, it couldn't reach the best
  order's calories (or could only match them at a higher price). The
  estimate never goes over a calorie maximum, since no valid order can.
  When it can at most match the best order's calories (always, once that
  order is at the maximum), the calories still missing must cost at least
  the menu's lowest price per calorie, and the total can't be higher than
  the best order's (task 4.3).
- **Covers nothing new:** in a `cheapest` order with no calorie minimum,
  every thing must be needed. A thing that covers no wanted item the order
  didn't already cover never will as more is added, so it's dropped.

It also does less work in the first place:

- **Impossible requests stop at once.** If a wanted item matches nothing on
  the menu (for example, its only match was left out for having no calorie
  data), there's no valid order.
- **Interchangeable things are tried once.** Things with the same price, the
  same calories (when calories matter) and parts that fill exactly the same
  wanted items can always be swapped, so only the first is kept. For "a
  burger, a side and a drink", the $5 Meal Deal with each drink is one thing,
  not eight.
- **Cheapest things first**, so once one thing at a step costs too much,
  everything after it does too and is skipped.
- **Small orders first** (1 thing, then 2, and so on), so a good order is
  found early and the cuts start working sooner.
- **Fast coverage checks.** Which wanted items each part of each thing could
  fill is worked out once and kept as bits.

None of these can skip the best order: prices and calories never go down
when something is added, and every estimate of "the least the rest could
cost" or "the most it could add" is one the real rest can't beat. As a
safety net, the search stops after 50 million partial orders and says the
answer may not be the best; no request in the tests needs more than about
200,000.

### Checking the shortcuts

- `combobite-engine solve ... --no-pruning` runs the **plain search** with
  none of the shortcuts above, except skipping orders already over the
  budget or calorie maximum (without that, a budget-only request never
  ends).
- `combobite-engine speed-check` runs every hand-calculated case and every
  big request in `tests/speed_targets.json` both ways, prints the time and
  the number of orders each looked at, and checks the answers are the same
  wherever the plain search finishes. Each big request must take the fast
  search under 5 seconds.
- The `optimizer` C++ test does the same on every case and on 150 random
  requests across all five chains.
- A brute-force script (outside the project) agreed with the fast search on
  800 random requests, 400 before and 400 after the task 3.4 shortcuts.

Measured on the big requests in `tests/speed_targets.json` (Debug build):

| Request | Before 3.4 | After 3.4 |
|---|---|---|
| McDonald's: 4 burgers, 3 sides and 3 drinks | 13 s | 0.03 s |
| McDonald's: 3 burgers and 3 drinks, at least 4,000 calories | 24 s | 0.01 s |
| McDonald's: cheapest way to 5,000 calories | 95 s | 0.01 s |
| McDonald's: most calories for $40 | over 5 minutes | 0.14 s |
| Wendy's: most calories for $30 | 112 s | 0.03 s |
| Wendy's: at least 3,500 calories for $30 or less | 18 s | 0.02 s |

Every answer is the same before and after.

Task 4.3 found three more slow kinds of request. The most calories with a
calorie maximum: once an order reached the maximum, nothing could be ruled
out for calories, so the search tried almost everything. Many wanted items
with a calorie minimum: the passes for small orders, which can't hold every
wanted item, still tried every order of their size. And the most calories
with a calorie minimum that can't be met: nothing was ruled out until a
first order was found, which never happened. The shortcuts above fixed all
three:

| Request | Before 4.3 | After 4.3 |
|---|---|---|
| Wendy's: most calories for $27.75, at most 2,850, with 2 sides and a large drink | 61 s | 1.7 s |
| Wendy's: most calories for $24, at most 2,850, with a burger | 23 s | 0.08 s |
| Wendy's: a Spicy Chicken Sandwich, 3 large fries and 3 small Frostys, at least 1,450 calories | 30 s | 0.44 s |
| Wendy's: most calories for $25.75 with 3 Dave's Singles, at least 3,550 calories (nothing fits) | 54 s | 0.67 s |
| McDonald's: 3 Quarter Pounders, 2 apple pies, 2 desserts and 2 chicken, at least 2,050 calories | over 30 s | 2.0 s |

All of these are in `tests/speed_targets.json` now. The old and new engines gave the
same answer on 734 random requests (400 with the most calories and a calorie
maximum, 199 mixing every goal and limit, 135 with several wanted items and
calorie limits), with the next-best and nearest orders included. Another 16
took the old engine too long to compare (over 10 or 30 seconds); for
example, McDonald's most calories for $29.75 at most 2,430 with a drink took
it over 30 seconds and takes the new one 0.05. The app
also gives every search a work limit of 5 million partial orders (about five
seconds), and says so if the search stops there, so no request makes the
customer wait a minute. One kind of request still reaches it: the most
calories for a big budget with several wanted items (see
[end-to-end.md](end-to-end.md)).

`combobite-engine solve <target file>` (or `solve --case <id>`) prints the
best order. `--json` prints it in the same shape as `expected` in the test
cases.

## How candidate orders are built (task 3.1)

The engine first lists every **thing to order** on the chain: each size of
each item, each combo with every mix of slot choices (as it comes and made
large), and each bundle with every mix of choices. A slot with `count: 2`
gets every pair of choices once, so A + B and B + A are the same thing. When
the target uses calories, item sizes with no calorie data are left out here.

Then it builds orders one thing at a time, keeping every order that covers
the target. These are the **candidates** that pricing (task 3.2) and choosing
(task 3.3) work through.

- **Goal `cheapest`, no calorie minimum:** only orders where every thing is
  needed are candidates. Taking any one thing away has to leave a wanted item
  uncovered, since an unneeded thing only adds cost. So only things that fit
  at least one wanted item are tried, no order has more things than there are
  wanted units, and an order that already covers everything isn't grown.
- **A calorie minimum, or the goal `most_calories`:** extra things can help,
  so every thing on the menu is tried, up to 10 things. Without a budget this
  is a very large search, which is why tasks 3.3 and 3.4 cut it short using
  the budget and the best order found so far.
- Each mix of things is built once, whatever order its things are listed in.
- An order always has at least one thing.

`combobite-engine candidates <target file>` shows the candidates for a
target, each with its price and calories (task 3.2). For example, the target in the `sample_combo_beats_parts` case has 16
things that help and 42 candidate orders. The combo alone is one of them, and
the three items bought separately is another.

## What the explanation gets (task 3.5)

Alongside the best order, the optimizer hands back the numbers the "Why this
order" explanation (task 5.1) needs. None of them are worked out by the LLM.

- **One at a time** (`separately_cents`): every item in the best order
  (combo and bundle parts included) bought as a single item at the same
  size, plus the same add-ons. `savings_cents` is that minus the total.
- **The next-best order** (`next_best`): the best order that is *different*
  from the winner, with what it costs more (or, for `most_calories`, how
  many fewer calories it has). Two orders are different when what you'd
  say at the counter is different, ignoring the choices inside a combo or
  bundle: a Big Mac Meal with a Coke and one with a Sprite are the same
  order; a Big Mac Meal and a Big Mac, fries and a Coke bought separately
  are different, and so is the same meal made large. The next-best meets
  every part of the target, follows the same "every thing is needed" rule
  as any candidate, and can cost the same as the winner. When only one
  order meets the target, there's no next best.
- **Extras** (`extras`): anything in the order that wasn't asked for, such
  as the drink in a combo when the target wants a burger and fries, and
  which combo or bundle it came in. Empty for a budget-only target.
- **The wanted items alone** (`wanted_only_cents`): just the items that were
  asked for, bought one at a time at the sizes in the order, add-ons
  included. With the extras, this gives "This combo comes with a drink you
  didn't ask for, but it's still $0.39 cheaper than the burger and fries on
  their own."
- **No deal helps** (`all_single_items`): the best order is all single items,
  so the explanation says ordering separately is cheapest instead of
  inventing savings.
- **Upsized** (`upsized`): a combo in the order is made large.

Finding the next best changes the search's cuts slightly: an order that
can't beat the winner might still be the next best, so orders are only cut
when they can't beat the *next best* found so far. The fast search, the
plain search and a separate brute-force script agree on the next best for
every hand-calculated case and on 394 random requests. Things that are
interchangeable (task 3.4) are only merged when they're the same combo,
bundle or item, so merging never changes the next best.

In the test cases, `separately_cents` is the one-at-a-time cost of the
expected order.

## Test case format

`tests/optimizer_cases.json` has:

| Field | Meaning |
|---|---|
| `data_folders` | Folders the chain files are loaded from. `data/sample` holds the made-up sample chain, whose prices never change, so its cases test the rules themselves. |
| `checks` | The tricky parts of combo pricing the cases cover, with a description of each. |
| `cases` | The cases. |

Each case:

| Field | Meaning |
|---|---|
| `id` | Short unique name. |
| `request` | What a customer might have typed. Only for reading; the target is what's tested. |
| `checks` | Which of the `checks` it covers. |
| `target` | The target, in the [target format](target-format.md). |
| `expected` | `result` is `order`, `no_valid_order` or `too_many_items`. For an order: `total_cents`, `calories` (known calories only), `calories_complete`, `separately_cents`, `order`, and any `equal_price_alternatives`. For no valid order, optionally `nearest`: the nearest alternatives in order, each with `dropped` (`budget`, `min_calories`, `max_calories` or `calorie_limits`), `total_cents`, `calories` and, if worked out, its `order`. |
| `hand_calculation` | The working, step by step. |

Lines in `order`:

```json
{ "item": "fries", "size": "large", "quantity": 1 }
{ "item": "cheeseburger", "size": "regular", "quantity": 1, "add_ons": ["add_cheese", "add_cheese"] }
{ "combo": "big_mac_meal", "upsize": "large", "quantity": 1, "contents": [
    { "role": "main", "item": "big_mac", "size": "regular" },
    { "role": "side", "item": "fries", "size": "large" },
    { "role": "drink", "item": "coca_cola", "size": "large" } ] }
{ "bundle": "two_for_six", "quantity": 1, "contents": [
    { "role": "pick", "item": "big_mac", "size": "regular" },
    { "role": "pick", "item": "big_mac", "size": "regular" } ] }
```

A combo or bundle lists every part with its size after any upsize. An add-on
on a part goes on that part (`"add_ons": ["add_bacon"]`).

A case **passes** (task 8.2) when the optimizer's result matches `result`,
its total matches `total_cents` (and its calories match `calories` for a
`most_calories` goal), and its order meets every part of the target. The items
may differ from `order` when two orders tie.
`combobite --test-optimizer` runs every case this way; see
[tests/README.md](../tests/README.md#running-the-optimizer-cases-task-82)
for the report it prints.

## When prices change

The cases for real chains use the prices in `data/chains/`. After a price
update, `pytest` re-adds every expected order from the current files
(`frontend/tests/test_optimizer_cases.py`) and lists each case whose total no
longer matches, with the old and new totals. Redo those hand calculations,
because a price change can also change which order is cheapest. The
`sample_burger` cases never need this.
