# End-to-end testing and bug fixes (task 4.3)

The parts of ComboBite were built and tested one at a time: the C++ engine,
the LLM reader, the step-by-step questions, the order display and the
explanation. This task ran them together, from launch to `quit`, on every
chain and every kind of request, and fixed what broke where they meet.

## What was run

- **Whole sessions** on each of the four chains, with each kind of request the
  workbook names: specific items, a budget only, calorie limits, an
  impossible target, and offline (step-by-step questions instead of the LLM).
  The LLM's replies were written the way Groq writes them, so they go
  through the real reply checks, the real engine and the real display.
- **Every other path a customer can take:** two chains at once, a chain
  ComboBite doesn't cover, a request that isn't food, limits that can't all
  be true, an item the chain doesn't sell (and the swap to its category),
  `help`, `chains`, switching chains, Ctrl+Z at the prompt and in the middle
  of the questions, a busy LLM, unusable replies, a 600-character request,
  the old-prices warning, the sample chain's add-ons, and starting with a
  broken data file, an empty folder or no engine.
- **Both sides of the JSON link:** every expected answer in the 30 parser
  samples and the 6 help examples went through the reply checks, the engine
  and the display, and so did 1,900 generated targets across all five chains
  (every item at every size, every category, budgets from $1 to $20, and
  random mixes of items, budgets and calorie limits). Each was checked for
  crashes, lines over 80 characters, ids or `None` on the screen, and
  doubled punctuation or negative amounts.
- **Every command-line option**, once each.

## Bugs found and fixed, most serious first

| # | What happened | Fix |
|---|---|---|
| 1 | **A minute's wait, then an error.** "The most food for $27.75, at most 2,850 calories, with 2 sides and a large drink" took the engine 61 seconds, past the front end's 60-second limit, so the customer waited a minute and saw "Something went wrong". Any request for the most calories with a calorie maximum and a big budget was slow (19-61 s). | Two new shortcuts in the engine's search (`optimizer.cpp`): the calorie estimate never goes over the maximum, and an order that can at most match the best calories has to get there for no more money. Now 1.7 s, with the same answers as before on 734 random requests. Three requests like it were added to the speed check. See [optimizer-rules.md](optimizer-rules.md). |
| 2 | **More 30-to-54-second searches, there since task 3.4.** "Cheapest Spicy Chicken Sandwich, 3 large fries and 3 small Frostys, at least 1,450 calories" (30 s): with a calorie minimum, the engine tries orders of 1 thing, then 2, and so on, and the small sizes, which can't hold 7 wanted items, still tried every order of their size. "Most calories for $25.75 with 3 Dave's Singles, at least 3,550" (54 s, and nothing fits): for the most calories, nothing was ruled out until a first order was found. | Two more shortcuts: the wanted items still missing have to fit in the places left, and, for the most calories, an order has to be able to reach the calorie minimum and pay for the missing items. Now 0.44 s and 0.67 s; both added to the speed check. |
| 3 | **The engine's work limit was out of reach and never shown.** Its default is 50 million partial orders, about a minute, and when it stopped there the front end showed the order as if it were the best. | Every search from the app now has a limit of 5 million (about five seconds). If it's reached, the order still shows, with "I stopped searching after a few seconds to keep it quick, so there may be a better order than this one." If nothing was found yet, it says it couldn't finish, instead of "Nothing on this menu ..." (which isn't known), and never shows a miss of zero or less (the sweep saw "-1,360 calories short" from bug 2 cut short). |
| 4 | **Lines too wide for the Windows terminal.** Messages up to 115 characters (the offline notice, the two-chain question, "can't all be true", answers to the questions) were split mid-word, and the calories question left no room to type the answer. | The console fits everything it shows to 80 characters, keeping the indent. A question over 60 characters is shown on its own line, and the answer is typed on the line below it. |
| 5 | **The wrong chain was offered.** With the LLM busy, "a frosty at wendys" (while at Burger King) offered Burger King as the default chain. | The chain the request names comes first, then the remembered one, the same as when the LLM reads it. |
| 6 | **Three equal-price orders read badly:** "Another order costs the same ($5.47) (1 other order costs the same too): ... Both are the same number of things to order". | "2 other orders cost the same ($5.47), such as ... None of them is fewer things to order than this one, so any of them works." (or why this one is shown, when it's the fewest things). |
| 7 | **Items in the engine's id order:** "1 x large Coca-Cola, 1 x 8 pc Crown Nuggets", and "Coca-Cola, Classic Fries and Whopper" in the explanation. Add-ons were in a different order in "Looking for" and in the order. | Single items follow the menu (food, sides, drinks, desserts), after the combos and bundles; add-ons follow the menu's add-on list everywhere. |
| 8 | **"Whopper Jr.."** at the end of a sentence. | A name ending in a period ends the sentence once. |
| 9 | The "Nothing on this menu gets you ..." line wasn't wrapped (90 characters for parser sample q04). | Wrapped under 80. |
| 10 | A long wrong answer to a question was quoted back in full (600 characters). | Quoted answers are cut to 40 characters. |
| 11 | Picking the current chain from `chains` printed nothing. | "Staying with Wendy's. What would you like?" |

Every fix has a test. The sessions themselves are now a test too:
`frontend/tests/test_end_to_end.py` runs 35 of them in the real console
(what's checked is the screen), on all four chains and all five kinds, both
ways (the LLM and the questions find the same order), one long session
across every chain, and Ctrl+Z at every question.

## Seen, and left as they are

- **The most calories for a big budget with several wanted items can still
  be slow.** Budgets up to about $20 are quick; from about $25 they can take
  15 seconds or more (Wendy's, 3 Dave's Singles and a drink: 1.2 s for $20,
  16 s for $25, over 25 s for $30). "The most food for $39.25 with 3
  cheeseburgers, a burger and 2 small fries, at least 1,000 calories" takes
  the full search 90 seconds.
  The app stops it at the work limit, about five seconds, and says the
  order may not be the best; here it shows 5,540 calories where the best is
  7,010. Fixing it needs a tighter estimate of the calories an order can
  still add (one that counts the budget and the places left together), which
  is a bigger change to the search than this task should make. It's the
  first thing to improve if the engine is worked on again.
- **The engine on its own is slow for a calorie minimum above the calorie
  maximum** (it tries every order before finding none). The app never sends
  one: the reply checks turn it into "That asks for things that can't all
  be true".

- **"Under $10, at least 600 calories" at McDonald's is two Cokes.** That's
  the cheapest way to 600 calories, which is what was asked. The engine
  counts calories, not what makes a meal. Worth watching in the usability
  check (task 10.3).
- **The step-by-step questions don't reuse the request's words**, apart from
  the chain. They're the fallback when the LLM can't be used, so the
  customer types the food again.
- **"McDonald's doesn't sell Whopper."** The item is in the customer's
  words, which can be "a Whopper", "whoppers" or "Whopper", so no article is
  added.
- **When a chain is skipped at startup** (a broken data file), `help` still
  shows its example. Asking for it gets "I don't have a menu for Taco Bell"
  and the list of chains that loaded.

## Running it again

```
.\.venv\Scripts\pytest.exe frontend\tests\test_end_to_end.py
ctest --preset default
.\build\default\engine\combobite-engine.exe speed-check
```

The first runs the sessions (it needs the engine built), the second every
C++ test, and the third the engine's speed check, which now includes the
slow requests from bugs 1 and 2.
