# Usability check (task 10.3)

The workbook plans this as a classmate installing and using ComboBite from
the guide alone, while I watch without helping. Its risk note gives the
fallback: if nobody is free, re-do the steps myself. Nobody was free before
the deadline, so this check follows that fallback: I followed the
[user guide](user-guide.md) word for word on a fresh download, as a new user
would, and noted everything that slowed me down.

**Done by:** Bryan Jimenez (the fallback in the workbook, not a classmate)
**Date:** *fill in*
**Computer:** *fill in (Windows version)*

## How to run it

1. Download the project again as a ZIP from GitHub (guide step 3) into a new
   folder, such as `Documents\ComboBite-check`. Don't reuse your working
   folder: the point is to start from nothing.
2. Follow the guide from step 3 to the end, doing only what it says. Don't
   use anything you already know about the project.
3. Time each step, and write down every place where you had to guess, the
   wording didn't match the screen, or something went wrong.
4. Fix what you found (in the guide or in ComboBite's messages), then run the
   steps that changed once more.

## Steps

| Step | Done? | Minutes | Notes: anything unclear, wrong or slow |
|---|---|---|---|
| 3. Get ComboBite (download and extract) | | | |
| 4. Build the engine | | | |
| 5. Install the ComboBite command | | | |
| 6. Groq key and `--check-llm` | | | |
| 7. Start ComboBite | | | |
| Each of the 6 example requests in "Asking for food" | | | |
| "Reading the answer": can I say every line's meaning? | | | |
| `1500 calories for $5 at bk` (nothing fits) | | | |
| `a big mac at wendys`, then `yes` (not sold there) | | | |
| `help`, `chains`, then a number, then `quit` | | | |
| Without a key: in the terminal, run `Remove-Item Env:GROQ_API_KEY`, start ComboBite, and answer the four questions | | | |
| Something from "If something goes wrong" (for example, run `combobite.exe` from the wrong folder) | | | |

## What I found and fixed

| Problem | Fix |
|---|---|
| *fill in* | *fill in* |

## Result

*fill in: total time from download to first order, whether the guide was
enough on its own, and what changed.*

## Limits of this check

I built ComboBite, so I can't fully see it as a new user would. I already
know the commands, the wording and what the output means. A check by
someone else would likely find more. Following the guide on a fresh download
still tests that its steps are complete, in the right order and match the
screen.
