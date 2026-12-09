# Prompt changes and their pass rates (task 9.3)

Every change to the request prompt ([request-prompt.md](request-prompt.md))
gets a new `PROMPT_VERSION`, and the whole parser suite is run again with it
([parser-tests.md](parser-tests.md)). The workbook's risk for this task:
fixing one wording can break another, so a change is only kept when the
whole suite does at least as well, not just the sample it was for.

## The record

| Version | Date | What changed | Why | Samples matched 3 of 3 | Runs matched |
|---|---|---|---|---|---|
| 1 | Dec 8, 2026 | The first prompt (task 2.3) | | 29 of 30 | 89 of 90 (98.9%) |
| 2 | Dec 9, 2026 | A rule: a plain word that is the whole name of an item on the chain's menu means that item, not its category ("fries" is Wendy's Fries, never "any side"). One example on the made-up chain ("tenders and fries"). | c02 matched 2 of 3: one run read "fries" as any side | 28 of 30 | 88 of 90 (97.8%) |
| 3 | Dec 9, 2026 | Kept version 2's rule. Added: a misspelled name is still that item, and item_not_on_menu is never for a misspelling; a diet or health word never picks an item (a kind of food stays its category). One example on the made-up chain ("a dubble burgr and a low carb side"). | Version 2 fixed c02 but missed t03 and f01 once each (see below) | *fill in after the re-run* | *fill in* |

All runs used Groq's `openai/gpt-oss-120b`, three runs per sample.

## Version 1 in detail

Run over two days because of Groq's free daily limit: plain, slang, typo and
quantity samples on day 1, calories, flags and errors on day 2.

- Day 1: 17 of 17 samples matched every run; 51 of 51 runs.
- Day 2: 12 of 13; 38 of 39 runs.
- No reply was unusable, and none needed asking again (90 calls for 90 runs).
- The one difference, c02 ("a chicken sandwich and fries, somewhere between
  700 and 900 calories" at Wendy's): in one run, "fries" became
  `{"category": "side"}` instead of `{"item": "fries"}`. The calorie range
  and the chicken sandwich were right every time.

Before changing the prompt, every expected answer was checked for items
whose whole name appears in the request but are expected as a category. Only
c02 is affected by the new rule. The other hit, s04's Whopper meal, keeps its
side and drink as categories under the meal rule.

## Version 2 in detail

- Day 1: 16 of 17 samples; 50 of 51 runs. Day 2: 12 of 13; 38 of 39 runs.
  No reply was unusable and none needed asking again (90 calls).
- c02, the sample version 2 was for, matched 3 of 3 (its quick check before
  the re-run: 5 of 5). The fix worked.
- Two samples that matched every run with version 1 missed once each:
  - t03 ("bacanator and a medum fries" at Wendy's): one run replied
    item_not_on_menu instead of reading the typo as the Baconator.
  - f01 ("a vegetarian burrito at taco bell"): one run picked the Bean
    Burrito instead of any burrito. ComboBite can't check what is
    vegetarian, so choosing for the customer isn't safe; the word should be
    set aside and the cheapest burrito found.
- Overall 88 of 90 against version 1's 89 of 90, so by the rule above
  version 2 is not kept as it is. With three runs per sample, one miss can
  be chance, but both misses fit one cause: a rule about a word being the
  *whole name* of an item made the model stricter about exact names (a typo
  no longer looked like a name) and readier to pick a specific item. Version
  3 keeps the rule, since it fixed c02, and says plainly what it doesn't
  mean.

## Running a version

```
.\.venv\Scripts\combobite.exe --test-parser --sample t03 --sample f01 --sample c02 --runs 5
.\.venv\Scripts\combobite.exe --test-parser --kind plain --kind slang --kind typo --kind quantity --save parser-v3-day1.json
.\.venv\Scripts\combobite.exe --test-parser --kind calories --kind flag --kind error --save parser-v3-day2.json
.\.venv\Scripts\combobite.exe --combine-results parser-v3-day1.json parser-v3-day2.json
```

The first command is a quick check that the change fixes the samples it was
for (and keeps the earlier fix). The next two run the whole suite over two days, and the last adds them
up into the version's pass rate and prints a line ready for the work log. It
refuses to add results from different prompt versions or models.
