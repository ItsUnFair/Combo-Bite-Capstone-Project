# Parser tests: `--test-parser` (task 9.2)

The parser tests check how well the LLM reads requests (use case 9). Each
sample in `tests/parser_samples.json` (task 9.1) goes through exactly the
steps a customer's request does: the prompt ([request-prompt.md](request-prompt.md)),
the LLM call ([llm.md](llm.md)) and the reply checks with one retry
([reply-checks.md](reply-checks.md)). The checked result is compared field by
field with the sample's answer. The code is `frontend/combobite/parser_tests.py`.

## Running it

```
.\.venv\Scripts\combobite.exe --test-parser
.\.venv\Scripts\combobite.exe --test-parser --sample p03
.\.venv\Scripts\combobite.exe --test-parser --kind typo --kind slang
.\.venv\Scripts\combobite.exe --test-parser --save parser-results.json
```

| Option | What it does |
|---|---|
| `--sample ID` | Run only this sample; can be given more than once. |
| `--kind KIND` | Run only samples of this kind: plain, slang, typo, quantity, calories, flag, error. |
| `--runs N` | Runs per sample (default 3). |
| `--model NAME` | Test another Groq model, such as `openai/gpt-oss-20b`, without changing the one ComboBite uses. |
| `--save FILE` | Also save the results as JSON: pass rate, prompt version, model, and every difference. Task 9.3 records these after each prompt change. |

`--combine-results A.json B.json` adds up results saved on different days
into one pass rate for that prompt version, and prints a line for the work
log ([prompt-changes.md](prompt-changes.md)).

## The report

```
Parser tests (task 9.2): prompt version 1, model openai/gpt-oss-120b.
17 samples x 3 runs = 51 calls, about 132,600 tokens and 17 minutes at Groq's free rate.
Each sample: how many runs matched its expected answer.
  p01  pass      3 of 3     under $10, at least 600 calories at McDonald's
  s04  SOMETIMES 2 of 3     a whopper meal from BK
         run 2: items: missing 1 x any side
  t02  FAIL      0 of 3     crunchwarp supreme and cinamon twists at taco bel
         runs 1 and 2 and 3: chain: wanted 'taco_bell', got None

Samples: 15 matched every run, 1 sometimes, 1 never, 0 skipped.
Runs matched: 47 of 51 (92%). 53 LLM calls, about 137,800 tokens, 18.2 minutes.
```

(The numbers above show the layout, not real results.)

- **pass** means every run matched. **SOMETIMES** means the LLM reads that
  wording inconsistently, which is what task 9.3 looks for. **FAIL** means no
  run matched.
- Under each sample that didn't always match is what differed, with runs
  that went wrong the same way listed together.
- A run that matched only after the LLM was asked again (task 2.4) counts as
  a match, with a note.
- Exit code: 0 when every sample that ran matched every time, 1 otherwise.

## What counts as a match

These are compared: chain, goal, budget, minimum and maximum calories, the
items (in any order, with quantities, sizes and add-ons), and the flagged
parts. Fields a sample leaves out count as null or empty. Other fair
readings listed in `also_accept` match too, and differences are shown
against the closest one.

- **Flagged parts** match when the reply's phrase contains the expected
  words, ignoring case ("No pickles please" matches "no pickles"). A phrase
  flagged that the sample doesn't expect is a difference.
- **Errors** match on the kind and their details: the chain and fallback
  category exactly; the customer's words (`item_text`, `chain_text`) loosely;
  `multiple_chains` in any order. When a target was wanted and an error came
  back, the difference names the words the error was about, such as
  `wanted a target, got error item_not_on_menu ("bacanator")`.
- **A reply that can't be used** even after asking again is a failure, and
  its raw text is printed under the sample (use case 9).

## When the LLM can't be reached

If there's no key, no internet, or the key is rejected, the run stops and
every sample not yet run is marked **skipped**, not failed, with the reason.
The optimizer tests (`--test-optimizer`) don't use the LLM and still run.

A single call that takes over 10 seconds skips just that run.

## Groq's free limits

Groq's free plan allows **8,000 tokens a minute** and **200,000 tokens a
day** per model. Each call is about 2,600 tokens (the prompt with one menu,
plus the reply and its reasoning). So the runner:

- **paces itself:** at least 2 seconds between calls, and never more than
  8,000 tokens in any minute (about 3 calls a minute);
- **waits and tries again** when Groq says "too many requests" (30 seconds,
  then 60);
- **stops when the daily limit is reached**, marking the rest skipped.

The whole suite (30 samples × 3 runs = 90 calls, about 234,000 tokens) is
more than one day's free tokens, and the report says so before it starts.
Split it across two days:

```
.\.venv\Scripts\combobite.exe --test-parser --kind plain --kind slang --kind typo --kind quantity
.\.venv\Scripts\combobite.exe --test-parser --kind calories --kind flag --kind error
```

The first is 17 samples (about 133,000 tokens), the second 13 (about
101,000). The workbook's other suggestion, a smaller model, works the same
way: `--model openai/gpt-oss-20b` has its own daily limit. Results then
describe that model, not the one ComboBite uses.

## Tests

`frontend/tests/test_parser_runner.py` uses a pretend LLM that answers from
the samples themselves, through the real prompt, reply checks and
comparison:

- answering every sample correctly scores 30 of 30, and every `also_accept`
  reading matches;
- a wrong field, a sometimes-wrong answer (2 of 3), and an unusable reply
  (printed) are reported as described above;
- offline from the start, offline part way, no key, a timeout, "too many
  requests" and the daily limit all behave as above;
- the pacing stays under the token budget.
