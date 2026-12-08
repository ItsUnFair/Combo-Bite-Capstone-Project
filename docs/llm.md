# The LLM connection (task 2.2)

ComboBite uses an LLM for one job: turning a request in plain English, like
"two Big Macs and a Coke under $12", into a target the optimizer can search
(use case 2). Everything else (the menus, the checks and the optimizer) runs
locally in the C++ engine and never needs the internet.

This page covers the connection: `frontend/combobite/llm.py`. Writing the
instructions sent with each request is task 2.3, and checking the reply is
task 2.4.

## Two services: Groq first, Claude as the backup

| Order | Service | Key variable | Default model | Cost |
|---|---|---|---|---|
| 1 (main) | Groq | `GROQ_API_KEY` | `openai/gpt-oss-120b` | Free plan, no credit card. Past the free limits Groq answers "too many requests" instead of charging. |
| 2 (backup) | Claude (Anthropic) | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` | Prepaid credits; a fraction of a cent per request. Optional. |

- **Both keys set:** every request goes to Groq. If Groq can't answer (free
  limit used up, key rejected, network blocked, down, unreadable answer or
  too slow), the same request goes to Claude.
- **One key set:** that service alone.
- **No key:** ComboBite asks step-by-step questions instead
  ([step-by-step.md](step-by-step.md)).

Both share the same **10 seconds** (use case 2). With a backup set up, Groq
gets at most 6 seconds so Claude always has at least 4. Groq usually answers
in well under a second.

## What gets sent

- The request text and the menu's item and category names: nothing else.
- Never prices (the LLM only interprets words; the engine does the math).
- Never anything about the customer.
- Never an API key in anything ComboBite prints or logs.

## Setting up Groq (free)

1. Go to **console.groq.com** and sign up (email, Google or GitHub). No
   credit card is asked for.
2. Open **API Keys** and choose **Create API Key**. Name it `ComboBite`.
   Copy the key (it starts with `gsk_`); Groq shows it only once.
3. Save it in an environment variable, never in a file in this folder. In
   PowerShell:

   ```
   setx GROQ_API_KEY "paste-your-key-here"
   ```

   Then close Visual Studio and open it again, so its terminal sees the new
   variable.
4. Check that it works:

   ```
   .\.venv\Scripts\combobite.exe --check-llm
   ```

Your exact free limits are on the **Limits** page in the Groq console.
ComboBite sends one small request per order, so they're far more than it
needs.

## Adding Claude as the backup (optional)

1. Go to **console.anthropic.com**, add a small amount of credit, and create
   an API key. It starts with `sk-ant-`.
2. Save it:

   ```
   setx ANTHROPIC_API_KEY "paste-your-key-here"
   ```

   Then close and reopen Visual Studio.
3. Run `--check-llm` again. It checks each service on its own:

   ```
   Groq (main): openai/gpt-oss-120b answered in 0.45 seconds (80 + 20 tokens).
   Claude (backup): claude-haiku-5-5 answered in 0.82 seconds (21 + 4 tokens).
   ComboBite tries Groq first and uses Claude if Groq can't answer.
   ```

To stop using a key, delete the variable: Windows Settings > search
"environment variables" > Edit environment variables for your account.

## The Groq model

The default is `openai/gpt-oss-120b`. Groq shut down the Llama models most
tutorials still use (`llama-3.3-70b-versatile` and `llama-3.1-8b-instant`)
for free accounts on August 16, 2026, and names GPT-OSS 120B as the
replacement. If a model is retired later, `--check-llm` says "wasn't found"
and points to Groq's Deprecations page; set `COMBOBITE_GROQ_MODEL` to the
replacement listed there.

GPT-OSS models reason before they answer. ComboBite asks for low reasoning
effort (faster, and enough for reading an order), leaves the reasoning out of
the reply, and adds 512 tokens of room for it.

## Optional settings

| Variable | What it does |
|---|---|
| `COMBOBITE_GROQ_MODEL` | A different Groq model, for example `openai/gpt-oss-20b`. Use a production model from Groq's Models page; Groq retires models often (its Deprecations page lists them). |
| `COMBOBITE_CLAUDE_MODEL` | A different Claude model, for example `claude-sonnet-5-5`. |
| `ANTHROPIC_WORKSPACE_ID` | Only needed if your Claude key isn't tied to one workspace; the service says so if it is. |

## When the LLM can't be used

When a service can't be used, ComboBite says why in plain words. If the
backup can't answer either, it gives both reasons and switches to short
step-by-step questions ([step-by-step.md](step-by-step.md)) that build the same
target without an LLM.

| What happened | What ComboBite says |
|---|---|
| No key set | No LLM API key is set, with where to get a free Groq key |
| A key was rejected (401) | Check that service's key variable |
| No internet | Couldn't reach the service; check the connection |
| No answer in time | The service didn't answer within its seconds |
| Free-plan or spend limit reached (429) | The service is limiting requests (tried once more if 3 seconds are left) |
| Groq blocks the network (403) | Groq refused the connection; some school, work and cloud networks are blocked |
| Out of Claude credit (402) | The account has a billing problem, with the service's own words |
| Wrong model name (404) | The model wasn't found; set the model variable |
| Overloaded or a server error (498, 500, 502, 503, 529) | Tried once more if at least 3 seconds are left, then says it's overloaded |

ComboBite sends its own User-Agent with every request. Groq sits behind
Cloudflare, which blocks Python's default `Python-urllib` agent with
"error code: 1010".

## Testing without a key

The tests (`frontend/tests/test_llm.py`) swap the network for a fake one
that returns prepared answers, so they check every case above, including
the switch from Groq to Claude and the shared 10 seconds, without a key or
the internet. `ScriptedClient` does the same for the parser's tests in
tasks 2.4 and 9.2.

To also make one real call to each service whose key is set:

```
$env:COMBOBITE_LIVE_LLM = "1"
.\.venv\Scripts\pytest.exe frontend/tests/test_llm.py
```

## Using a different LLM

Everything else in ComboBite only uses `complete(system, messages)` and the
`LLMUnavailable` error. To add another provider, write a class like
`GroqClient` (about 50 lines: headers, request body and reading the reply)
and add it to `clients_from_env` in the order it should be tried.
