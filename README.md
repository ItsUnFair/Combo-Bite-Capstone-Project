# ComboBite

ComboBite finds the cheapest fast food order for what you want to eat. You
describe what you're hungry for in plain English, and it searches the
chain's combos, bundles and single items for the cheapest order that fits,
then explains why.

**Just want to use it?** The [user guide](docs/user-guide.md) walks you from
nothing installed to your first order on Windows. The rest of this README is
for developers.

> Status: the menu data, data checks, price refresh, optimizer and request
> reading are working, and plain `combobite` opens the ordering prompt and
> shows the cheapest order the way it's placed, or what can't be met and the
> nearest orders, with a "Why this order" explanation and the date prices
> were checked. Whole sessions have been tested end to end on every chain
> (4.3), and the [user guide](docs/user-guide.md) is written (10.1). Next are
> the usability check (10.3) and the developer guides (11.x).

## How it's built

| Part | Language | Folder | What it does |
|---|---|---|---|
| Engine | C++17 | `engine/` | Loads and checks menu data, finds the cheapest order, runs optimizer tests |
| Front end | Python 3.10+ | `frontend/` | The `combobite` command, LLM request parsing, output and explanations |
| Menu data | JSON | `data/` | One file per chain (`data/chains/`), plus a format example in `data/sample/` |
| Test data | JSON | `tests/` | Target examples and parser sample requests shared by both halves |
| Docs | Markdown | `docs/` | [Data file format](docs/data-format.md), [target format](docs/target-format.md), [price refresh](docs/price-refresh.md), [optimizer rules](docs/optimizer-rules.md), [LLM connection](docs/llm.md), [request prompt](docs/request-prompt.md), [reply checks](docs/reply-checks.md), [ignored parts](docs/ignored-parts.md), [step-by-step questions](docs/step-by-step.md), [parser tests](docs/parser-tests.md), [prompt changes](docs/prompt-changes.md), [summary line](docs/summary-line.md), [ordering prompt](docs/ordering-prompt.md), [order display](docs/order-display.md), [why this order](docs/why-this-order.md), [end-to-end testing](docs/end-to-end.md), [user guide](docs/user-guide.md) |

Chains covered: McDonald's, Wendy's, Burger King and Taco Bell. Their prices
are national-average estimates until they're checked at one store; see
[`data/chains/SOURCES.md`](data/chains/SOURCES.md).

## Requirements

- CMake 3.20 or newer
- A C++17 compiler: Visual Studio 2022 (MSVC), or GCC 9+ / Clang 10+
- Python 3.10 or newer
- An internet connection the first time you build, to download
  [nlohmann/json](https://github.com/nlohmann/json)

## Build the engine

From the project folder:

```
cmake --preset default
cmake --build --preset default
ctest --preset default
```

The engine program ends up in `build/default/engine/`
(`combobite-engine.exe` on Windows; with some Visual Studio setups it's in a
`Debug` folder inside that).
Check that it works:

```
combobite-engine --version
combobite-engine summary data/sample/sample_chain.json
```

To see the orders the optimizer will choose from for a target, each with
its price and calories (tasks 3.1 and 3.2):

```
combobite-engine candidates <target file> [--data <folder>] [--show 10] [--limit 100000]
combobite-engine candidates --case mcd_two_big_mac_meals
```

To find the best order for a target, within its budget and calorie limits
(task 3.3), with the next-best different order and what the same items cost
one at a time (task 3.5). When nothing fits, it lists the nearest
alternatives with one limit dropped, such as "$8.59, $3.59 over your budget"
(task 3.6). `--json` prints the result for other programs:

```
combobite-engine solve <target file> [--data <folder>] [--json]
combobite-engine solve --case mcd_two_big_mac_meals
```

`--case` uses a target from the hand-calculated cases in
`tests/optimizer_cases.json`.

To load and check every chain the way ComboBite does when it starts
(task 7.1). Chains with errors are skipped with a one-line notice; `--json`
prints the chain list (names only, never prices) for the front end:

```
combobite-engine startup [--data <folder>] [--json]
```

To check the search's shortcuts (task 3.4): `solve ... --no-pruning` runs the
plain search without them, and `speed-check` times both on every case and
on the big requests in `tests/speed_targets.json` and checks they agree:

```
combobite-engine speed-check
```

**Visual Studio 2022:** choose *File → Open → Folder* and pick the project
folder. Visual Studio reads `CMakePresets.json` on its own; pick the
`default` preset and build. Install the "Desktop development with C++"
workload if you haven't.

**VS Code:** install the C/C++, CMake Tools and Python extensions, open the
folder, and pick the `default` preset when CMake Tools asks. On Windows you
also need the Build Tools for Visual Studio for the compiler.

## Install the front end

Create a virtual environment and install the package with its test tools:

```
python -m venv .venv
.venv\Scripts\activate          (Windows)
source .venv/bin/activate       (macOS / Linux)
pip install -e ".[dev]"
```

Then run it and its tests:

```
combobite --version
combobite
pytest
```

Plain `combobite` starts the engine, which loads and checks every chain in
`data/chains` (no internet needed), and lists the chains it loaded. A chain
whose file has errors is skipped with a one-line notice, such as "Skipping
Wendy's: 1 data error. Run `combobite --check-data` for details." If no chain
loads, the data folder is missing, or the engine isn't built, it exits with a
message saying where it looked.

Then it asks what you're hungry for (task 1.2). Type a request the way you'd
say it to a friend, such as "two cheeseburgers and a large fries at
mcdonalds", and ComboBite shows how it understood it ("Looking for: ...") and
the cheapest order. Type another request, `help` for examples, or `quit` (or
press Ctrl+Z then Enter on Windows, Ctrl+D on Mac and Linux) to leave. The
chain from your last request is used until you name another; if you haven't
named one yet, ComboBite lists them by number to pick from, and `chains`
shows the list any time. If a chain's prices were last checked over 90 days
ago, ComboBite warns you once when you pick it. See
[docs/ordering-prompt.md](docs/ordering-prompt.md).

`pytest` also runs whole sessions, from the greeting to `quit`, on every
chain and every kind of request, through the real engine and the real
console (task 4.3). What those sessions found and how it was fixed is in
[docs/end-to-end.md](docs/end-to-end.md).

### Example requests

These are the same examples `help` shows (a test checks they match):

```
two cheeseburgers and a large fries at mcdonalds
a Whopper meal from BK
what can I get for $8 at Taco Bell
under $10, at least 600 calories at McDonald's
a baconator and a medium frosty at wendys
a spicy chicken sandwich and fries under 900 calories at Wendy's
```

## Check the menu data

After building the engine, check every chain file:

```
combobite --check-data
```

It lists errors (the chain won't load) and warnings by chain and entry. See
[Checking your changes](docs/data-format.md#checking-your-changes) for every
rule. The front end finds the engine in `build/`; set the `COMBOBITE_ENGINE`
environment variable to use one somewhere else.

## Check the optimizer's answers

After building the engine, run every hand-calculated case in
`tests/optimizer_cases.json` through the same search the customer uses:

```
combobite --test-optimizer
combobite --test-optimizer --case mcd_two_big_mac_meals
```

It runs entirely in the engine (no LLM, no internet). Each case prints
`pass` or `FAIL`; a failure shows the expected and actual orders side by
side with full price breakdowns. Cases that name something no longer on the
menu are listed as stale. It exits with 1 if any case failed, so it can run
from a script after every change. See [tests/README.md](tests/README.md).

## Check how well the LLM reads requests

Run every sample request in `tests/parser_samples.json` through the LLM and
the reply checks three times, and see how many runs matched the expected
target (needs a Groq key and internet; without them, every sample is
skipped, not failed):

```
combobite --test-parser
combobite --test-parser --sample p03
combobite --test-parser --kind typo
```

Groq's free plan allows 200,000 tokens a day, a bit less than the whole
suite uses, so split it by kind across two days. See
[docs/parser-tests.md](docs/parser-tests.md).

## Refresh prices from a store

With the engine built and a free Apify API token in the `APIFY_TOKEN`
environment variable, pull one store's prices per chain:

```
combobite --refresh-prices --near 60446 --dry-run
```

Drop `--dry-run` to save. Prices are only saved after they pass the data
check, and a failed pull keeps the last good prices. See
[docs/price-refresh.md](docs/price-refresh.md) for setup, cost and limits.

## LLM keys

Turning plain-English requests into searches uses an LLM (task 2.2):
**Groq** first, which is free with no credit card, and **Claude** as an
optional backup when Groq can't answer. Each key is read from an environment
variable; never put a key in a file inside this folder (`.env` and key files
are already in `.gitignore`). To set them up and check they work:

```
setx GROQ_API_KEY "paste-your-groq-key-here"
setx ANTHROPIC_API_KEY "paste-your-claude-key-here"   # optional backup
combobite --check-llm
```

Without a key, or without internet, ComboBite asks a few short questions
instead, and everything else works the same. See [docs/llm.md](docs/llm.md).

To see the prompt a request turns into (built from menu names, never
prices), or what the LLM answers:

```
combobite --show-prompt "a whopper meal from BK"
combobite --try-prompt "two cheeseburgers and a large fries at mcdonalds"
```

To get the checked target (the reply checked against the menu, and asked
again if it's wrong), with the "Looking for" line that shows how the request
was understood and what the customer is told was ignored, such as
"vegetarian" or "no pickles":

```
combobite --parse "two cheeseburgers and a large fries at mcdonalds"
```

Without a key or internet, ComboBite asks four short questions instead
(chain, items, budget, calories) and builds the same target from the
answers. To try them on their own:

```
combobite --questions
```

See [docs/request-prompt.md](docs/request-prompt.md),
[docs/reply-checks.md](docs/reply-checks.md),
[docs/ignored-parts.md](docs/ignored-parts.md),
[docs/step-by-step.md](docs/step-by-step.md) and
[docs/summary-line.md](docs/summary-line.md).
