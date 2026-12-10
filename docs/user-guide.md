# ComboBite user guide

ComboBite finds the cheapest way to order fast food for what you want to eat.
Tell it what you're hungry for, like "two cheeseburgers and a large fries at
mcdonalds", and it checks every combo, deal and single item on that chain's
menu, then shows the cheapest order and why it wins.

It covers **McDonald's, Burger King, Wendy's and Taco Bell**, and runs in a
terminal window on Windows.

This guide takes you from nothing installed to your first order. Setting up
takes about 30 to 45 minutes the first time, mostly waiting for downloads.
After that, starting ComboBite takes a few seconds.

## What you need

- A Windows 10 or 11 computer, with internet for the setup.
- About 10 GB of free space (most of it is Visual Studio).
- **Optional:** a free Groq account, so you can type requests in plain
  English. Without it, ComboBite asks you four short questions instead
  (step 6).

## Setting up

### 1. Install Python

1. Go to [python.org/downloads](https://www.python.org/downloads/) and click
   the yellow **Download Python** button (any version 3.10 or newer).
2. Run the installer. On the first screen, **check "Add python.exe to
   PATH"** at the bottom, then click **Install Now**.
3. When it says "Setup was successful", click **Close**.

### 2. Install Visual Studio 2022

ComboBite's search engine is written in C++, and Visual Studio builds it.

1. Go to [visualstudio.microsoft.com](https://visualstudio.microsoft.com/)
   and download **Visual Studio 2022 Community** (free).
2. Run the installer. On the **Workloads** tab, check **Desktop development
   with C++**, then click **Install**. This is the long download.
3. When it finishes, you can close the installer. You don't need to sign in
   to Visual Studio; if it asks, choose **Skip this for now**.

### 3. Get ComboBite

1. Open the project's GitHub page:
   [github.com/ItsUnFair/Combo-Bite-Capstone-Project](https://github.com/ItsUnFair/Combo-Bite-Capstone-Project)
2. Click the green **Code** button, then **Download ZIP**.
3. Open your Downloads folder, right-click the ZIP file and choose **Extract
   All**, then **Extract**. Move the extracted folder somewhere you'll find
   it again, such as **Documents**. Don't move it again after step 5.

### 4. Build the engine

1. Open **Visual Studio 2022**. On the start screen, click **Open a local
   folder** and pick the ComboBite folder from step 3 (the one with
   `README.md` and `CMakePresets.json` in it).
2. Wait while Visual Studio reads the project. The **Output** window at the
   bottom says **CMake generation finished** when it's ready. The first time
   takes a minute or two, because it downloads one small library.
3. In the toolbar at the top, check that the box next to the green arrow
   says **Default (Debug)**.
4. Click **Build → Build All** (or press **Ctrl + Shift + B**). When the
   Output window says **Build All succeeded**, the engine is ready.

Keep Visual Studio open for the next step.

### 5. Install the ComboBite command

1. In Visual Studio, click **View → Terminal**. A terminal opens at the bottom,
   already in the ComboBite folder.
2. Type these two lines, pressing **Enter** after each. The second one takes
   about a minute:

   ```
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e .
   ```

   (The dot at the very end of the second line is part of it.)
3. Check it worked:

   ```
   .\.venv\Scripts\combobite.exe --version
   ```

   It should print `combobite 0.1.0`.

### 6. Optional: plain English with a free Groq key

ComboBite uses an AI model at Groq to read requests like "a Whopper meal from
BK". Groq is free and needs no credit card. Skip this step to use the four
questions instead; everything else works the same.

1. Go to [console.groq.com](https://console.groq.com), sign up, and click
   **API Keys → Create API Key**. Copy the key it shows (it starts with
   `gsk_`). Treat it like a password: don't share it, and don't put it in a
   screenshot.
2. In the Visual Studio terminal, type this, pasting your key between the
   quotes:

   ```
   setx GROQ_API_KEY "paste-your-key-here"
   ```

   It should say `SUCCESS: Specified value was saved.`
3. **Close Visual Studio completely and open it again** (with the same
   folder), then open the terminal again with **View → Terminal**. A saved key
   only reaches programs started after it was saved.
4. Check it:

   ```
   .\.venv\Scripts\combobite.exe --check-llm
   ```

   A working key prints a line like `Groq (main): openai/gpt-oss-120b
   answered in 0.42 seconds`. Ignore the line about Claude; it's an optional
   paid backup you don't need.

### 7. Start ComboBite

In the Visual Studio terminal:

```
.\.venv\Scripts\combobite.exe
```

It lists the chains it loaded and asks what you're hungry for:

```
ComboBite 0.1.0
Loaded 4 chains: Burger King, McDonald's, Taco Bell and Wendy's.

Hi! I find the cheapest way to order fast food.
Tell me what you're hungry for, the way you'd say it to a friend. For example:
  "two cheeseburgers and a large fries at mcdonalds"
Type "help" for more examples, or "quit" to leave.

>
```

**Next time**, you only need this step: open Visual Studio, open the
ComboBite folder (it's listed under **Open recent**), click **View →
Terminal**, and run the line above.

## Using ComboBite

### Asking for food

Type what you want after the `>` and press Enter. Name the chain, the food,
and a budget or calorie limit if you have one, in any order:

| You type | ComboBite looks for |
|---|---|
| `two cheeseburgers and a large fries at mcdonalds` | The cheapest way to get exactly that |
| `a Whopper meal from BK` | A Whopper with any side and any drink |
| `what can I get for $8 at Taco Bell` | The most food for $8 |
| `under $10, at least 600 calories at McDonald's` | The cheapest order that reaches 600 calories, up to $10 |
| `a baconator and a medium frosty at wendys` | Exactly those two |
| `a spicy chicken sandwich and fries under 900 calories at Wendy's` | Those two, 900 calories or fewer in total |

Nicknames and typos are fine ("mickey d's", "BK", "chesseburger"). Once you
name a chain, ComboBite remembers it, so the next request can just be
"a frosty".

### Reading the answer

```
> two cheeseburgers and a large fries at mcdonalds
Looking for: McDonald's, 2 x Cheeseburger, large World Famous Fries
Order this:
  2 x Cheeseburger
  1 x large World Famous Fries
Total: $9.47, 1,080 calories
Why this order:
  - No combo or deal helps here; ordering these separately is cheapest.
  - The next-best order costs $6.31 more ($15.78): the large McCrispy Meal and 2
    x Cheeseburger.
McDonald's prices were last checked on October 25, 2026. Prices vary by location
and don't include tax, so the total at the register may differ.
```

- **Looking for** is how ComboBite understood you. If it's wrong, just type
  the request again in other words.
- **Order this** is what to say at the counter or tap in the app, one line
  each. A combo or bundle shows what's in it underneath, so you know which
  side and drink to pick.
- **Total** is the price before tax, and the calories.
- **Why this order** explains the choice with real numbers: what a deal
  saves, anything included that you didn't ask for (like a drink in a
  meal), and what the next-best order would cost.
- The last line says when the prices were checked. They're averages, not
  your store's exact prices, so treat the total as a close estimate.

When a meal is the better deal, it says so:

```
Order this:
  1 x Whopper Meal
          Whopper, medium Classic Fries, medium Coca-Cola
Total: $11.49, 1,380 calories
Why this order:
  - Ordered one at a time, these items would cost $15.57, so the Whopper Meal
    saves you $4.08.
```

If you ask for something ComboBite can't change, like "no pickles" or
"vegetarian", it tells you it ignored that, so you can ask for it when you
order.

### When nothing fits

If no order meets everything you asked for, ComboBite says which part can't
be met and shows the closest orders, each with one limit dropped:

```
> 1500 calories for $5 at bk
Looking for: Burger King, $5.00 max, 1,500+ calories
Nothing on this menu reaches 1,500 calories for $5.00 or less.
Each of these drops one limit:
  $8.58 over the budget: $13.58 for 1,540 calories
  ...
  1,070 calories short: $4.19 for 430 calories
  ...
```

If you ask for something a chain doesn't sell, like a Big Mac at Wendy's, it
offers the closest kind of food instead ("Search for any burger at Wendy's
instead? (yes/no)").

### Without a Groq key: four questions

With no key, no internet, or if Groq is busy, ComboBite asks four short
questions instead. Press **Enter** to skip one, or type `cancel` to stop:

```
> a big mac and fries under 900 calories at mcdonalds
No LLM is set up, so I can't read requests in plain English. Let's do it step by
step instead (type "cancel" to stop).
Chains: 1. Burger King  2. McDonald's  3. Taco Bell  4. Wendy's
1. Which chain? [Enter for McDonald's]
2. What do you want? (e.g. "2 cheeseburgers, large fries"; "menu" to see it;
   Enter to skip)
   big mac, fries
3. Budget? (e.g. 10 or $8.50; Enter for none)
4. Calories? (e.g. "at least 800", "under 1200", "700-900"; Enter for none)
   under 900
Looking for: McDonald's, Big Mac, World Famous Fries, up to 900 calories
```

Type `menu` at question 2 to see what that chain sells.

### Commands

| Type | What it does |
|---|---|
| `help` | Example requests and these commands |
| `chains` | The chains as a numbered list; type a number to switch |
| `quit` | Leave (so does **Ctrl + Z** then Enter) |

### Good to know

- **One chain at a time.** Ask "Wendy's or McDonald's?" and it asks you to
  pick one.
- **Up to 10 items** per order.
- **It doesn't filter by ingredients, allergies or diets.** Words like
  "vegetarian" or "gluten free" are ignored and it tells you so.
- **Prices are estimates.** They're national averages checked on the date
  shown, before tax. Your store may differ.
- **Big "most food" requests can take a few seconds.** For the most food
  with a large budget (around $25 or more) and several specific items,
  ComboBite stops after about five seconds and says there may be a better
  order.

## If something goes wrong

| What you see | What to do |
|---|---|
| `'py' is not recognized` or `'python' is not recognized` | Python isn't installed, or "Add python.exe to PATH" wasn't checked. Run the Python installer again, choose **Modify**, then **Next** and check **Add Python to environment variables**. Then close and reopen Visual Studio. |
| `The ComboBite engine hasn't been built yet` | Do step 4 again and wait for **Build All succeeded**. |
| `.\.venv\Scripts\combobite.exe` is not recognized | Step 5 isn't done, or the terminal isn't in the ComboBite folder. In Visual Studio's terminal, the folder name should show before the `>`. |
| `No LLM is set up` but you did step 6 | Close Visual Studio completely and open it again, so it sees the saved key. Then run `--check-llm`. |
| `The LLM is busy or its free limit is used up for now` | Groq's free plan has a daily limit. Answer the four questions instead, or try again later. |
| `Skipping taco_bell.json: 1 data error` | That chain's file was changed and has a mistake. The other chains still work. Download the project again to get a clean copy. |
| CMake errors in the Output window in step 4 | Check that the **Desktop development with C++** workload is installed (open **Visual Studio Installer → Modify**). The first build also needs internet. |

## Removing ComboBite

Delete the ComboBite folder. To remove the saved Groq key too, open **Start**,
search for **Edit environment variables for your account**, select
`GROQ_API_KEY` and click **Delete**.

## For developers

To run the tests, check the menu data or change the code, see the
[README](../README.md).
