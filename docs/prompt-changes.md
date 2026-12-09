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
| 2 | Dec 9, 2026 | A rule: a plain word that is the whole name of an item on the chain's menu means that item, not its category ("fries" is Wendy's Fries, never "any side"). One example on the made-up chain ("tenders and fries"). | c02 matched 2 of 3: one run read "fries" as any side | *fill in after the re-run* | *fill in* |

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

## Running a version

```
.\.venv\Scripts\combobite.exe --test-parser --sample c02 --runs 5
.\.venv\Scripts\combobite.exe --test-parser --kind plain --kind slang --kind typo --kind quantity --save parser-v2-day1.json
.\.venv\Scripts\combobite.exe --test-parser --kind calories --kind flag --kind error --save parser-v2-day2.json
.\.venv\Scripts\combobite.exe --combine-results parser-v2-day1.json parser-v2-day2.json
```

The first command is a quick check that the change fixes the sample it was
for. The next two run the whole suite over two days, and the last adds them
up into the version's pass rate and prints a line ready for the work log. It
refuses to add results from different prompt versions or models.
