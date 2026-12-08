# Test data

Shared test files that both the C++ engine and the Python front end use:

- `target_examples.json`: valid and invalid targets for the target format (task 2.1)
- `parser_samples.json`: sample requests and the target each should produce (task 9.1)
- `bad_replies.json`: replies the LLM could send and what the reply checks must do with each (task 2.4)
- `speed_targets.json`: big requests with no hand answer, for the speed check
  (task 3.4, `combobite-engine speed-check`). The fast search must finish each
  within `max_seconds` and agree with the plain search wherever that finishes
- `optimizer_cases.json`: hand-calculated optimizer test cases (task 8.1). The rules
  they follow are in [`docs/optimizer-rules.md`](../docs/optimizer-rules.md);
  `frontend/tests/test_optimizer_cases.py` re-adds every expected order from
  the chain files to check the math and catch price changes

Code tests live with their code, in `engine/tests/` and `frontend/tests/`.

## Running the optimizer cases (task 8.2)

```
combobite --test-optimizer                 # every case
combobite --test-optimizer --case <id>     # one case
```

This runs `combobite-engine test-optimizer` from the project folder, which
sends each case through the same search the customer uses (`optimize`) and
checks the answer. A case:

- **passes** when the result matches, the total matches the hand total (and
  the calories, for "most calories"), and the engine's order meets every part
  of the target. The items may differ when orders tie on price.
- **fails** otherwise. The report shows the expected order (priced at
  today's prices, next to the total recorded in the case) and the engine's
  order side by side, each with a full price breakdown, then a one-line
  diagnosis:
  - *Prices changed*: the expected order no longer costs what the case
    says. Redo the hand calculation.
  - *Check the hand calculation*: the engine's order meets the target and is
    better than the expected one.
  - *This looks like a bug in the optimizer*: the expected order meets the
    target and is better than what the engine found.
- with no valid order, also checks the **nearest alternatives** when the case
  lists them (task 3.6): the same limits dropped, the same totals, and the
  same calories for a "most calories" search.
- is **stale** when it names a chain, item, size, combo, bundle, upsize,
  add-on or choice that's no longer in the data. Stale cases are listed
  separately and don't count as failures; rewrite them.

The run ends with the counts and exits with 0 (no failures), 1 (a case
failed) or 2 (couldn't run: the engine isn't built, the case file is
missing, or `--case` names a case that isn't there).

`ctest` runs the same command as the `optimizer_cases` test, so a build
check catches a failing case too.

## Running the parser samples (task 9.2)

```
combobite --test-parser                        # every sample, 3 runs each
combobite --test-parser --sample <id>          # one sample
combobite --test-parser --kind <kind>          # one kind: plain, slang, typo, ...
combobite --test-parser --save results.json    # also save the results
```

Each sample in `parser_samples.json` goes through the LLM and the reply
checks three times, and the report shows how many runs matched (for example,
2 of 3) and what differed. Without a key or internet, every sample is marked
skipped. See [`docs/parser-tests.md`](../docs/parser-tests.md) for what
counts as a match and how the runner stays within Groq's free limits.
