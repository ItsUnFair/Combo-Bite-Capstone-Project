# Step-by-step questions (task 2.6)

ComboBite reads requests in plain English with an LLM. When the LLM can't be
used, it doesn't stop working: it says why and asks four short questions
instead (use case 2). The answers build the same target the LLM would, and
it goes through the same reply checks ([reply-checks.md](reply-checks.md))
before the optimizer sees it. Everything here runs locally, so it works with
no internet at all. The code is `frontend/combobite/questions.py`.

## When it happens

| What went wrong | What the customer is told first |
|---|---|
| No key set | No LLM is set up, so I can't read requests in plain English. |
| Key rejected | The LLM key was turned down, so I can't read requests in plain English right now. |
| No internet | I can't reach the LLM (is the internet down?), so I can't read requests in plain English. |
| No answer in 10 seconds | The LLM didn't answer within 10 seconds. |
| Rate or free limit reached | The LLM is busy or its free limit is used up for now. |
| Replies still wrong after asking again (task 2.4) | I couldn't make sense of that request. |

Each is followed by "Let's do it step by step instead (type "cancel" to stop)."
The technical details (status codes, error text) go to the developer
output, never to the customer.

## The questions

```
Chains: 1. Burger King  2. McDonald's  3. Taco Bell  4. Wendy's
1. Which chain? [Enter for McDonald's] 
2. What do you want? (e.g. "2 cheeseburgers, large fries"; "menu" to see it;
   Enter to skip)
   2 big macs, large fries
3. Budget? (e.g. 10 or $8.50; Enter for none) 12 bucks
4. Calories? (e.g. "at least 800", "under 1200", "700-900"; Enter for none)
   
```

Questions 2 and 4 are too long to leave room for the answer on the same
line of an 80-column terminal, so the answer goes on the line below (task
4.3). Everything ComboBite prints fits in 80 columns.

| Question | Required? | Accepts |
|---|---|---|
| Chain | Yes, unless one was named in the request or picked earlier (then Enter takes it; the one the request names comes first) | A number from the list, a name or a nickname: `2`, `McDonald's`, `mickey d's`, `BK` |
| Items | No | Items or kinds of food, separated by commas, "and", `+` or `&`: `2 big macs, large fries, a coke`, `10 piece nuggets`, `3 tacos`, `big mac x2`, `a couple of crunchy tacos`, `a drink` |
| Budget | No | `10`, `$8.50`, `10 bucks`, `8.5 dollars`, `under $10` |
| Calories | No | `at least 800`, `800+`, `at least 1k`, `under 1200`, `up to 900`, `700-900`, `between 700 and 900` |

At least one of items, budget or calories is needed; with none, the last
three questions are asked again. A budget with no items and no calorie
limits becomes "the most food for the money", the same as when the LLM reads
"what can I get for $10".

## Messy answers

The workbook names the risk for this task: free-typed answers are messy. So
answers are read forgivingly, and anything that can't be used is asked again
with what was wrong:

| Answer | What happens |
|---|---|
| `bacanator`, `chesseburger` | Typos close to one menu item are matched to it. |
| `coke`, `soda`, `baja blast`, `fry` | Everyday names are matched: Coke to Coca-Cola, a soda or any fountain flavor to "a drink", fry to fries. |
| `nuggets`, `quarter pounder` | A word inside exactly one item's name picks that item. |
| `cheese` | Asked again: could be Quarter Pounder with Cheese or Cheeseburger. |
| `pizza` | Asked again: not sold there. Type `menu` to see what it sells (names and sizes only; the optimizer finds the prices). |
| `large fries` at Burger King | Asked again: Classic Fries at Burger King come in medium. |
| `a dozen nuggets` | Asked again: ComboBite plans orders of up to 10 items. |
| `ten dollars` | Asked again with examples (numbers only). |
| `800` for calories | Asked again: is 800 the least or the most? |
| `900-700` | Asked again: put the smaller number first. |

Typing `cancel`, `quit` or `q` at any question stops, and so does Ctrl+Z
(Windows) or Ctrl+D (Mac/Linux).

## Trying it

With no internet, `--parse` switches to the questions by itself, just as
ComboBite will. To try that without unplugging anything, remove the Groq key
from one terminal only (your saved key isn't touched):

```
$env:GROQ_API_KEY = $null
.\.venv\Scripts\combobite.exe --parse "two cheeseburgers and a large fries at mcdonalds"
```

Or ask the questions directly:

```
.\.venv\Scripts\combobite.exe --questions
.\.venv\Scripts\combobite.exe --questions --session-chain wendys
```

Each ends with the checked target.

## For the ordering prompt (task 1.2)

`questions.understand(request, chains, io, session_chain)` is the one call
the ordering prompt needs. It tries the LLM first (tasks 2.3 to 2.5), falls
back to the questions when the LLM can't be used, and returns an `Understood`
with the target (or the LLM's request error, such as `unknown_chain`) and
`how` it was found: `"llm"` or `"questions"`.

## Tests

`frontend/tests/test_questions.py` completes 15 full requests through the
questions. Each must give exactly the target the LLM path should give for
the same request in `tests/parser_samples.json`, so both ways of asking agree.
It also covers a whole session with a mistake at every question, cancelling
at every question, the item cap, sizes, the menu, every reason the LLM
can't be used, and `--parse` switching over with no internet.
