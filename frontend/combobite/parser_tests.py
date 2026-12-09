"""The parser tests: `combobite --test-parser` (task 9.2, use case 9).

Each sample request in tests/parser_samples.json (task 9.1) goes through the
same steps as a customer's request: the prompt (2.3), the LLM call (2.2) and
the reply checks with one retry (2.4, 2.5). The checked result is compared
field by field with the sample's answer: chain, goal, budget, calorie range,
items (with quantities, sizes and add-ons) and flagged parts, or the error
kind and its details. An LLM can answer the same request differently from
one run to the next, so each sample runs three times and the report says how
many matched ("2 of 3").

- If the LLM can't be reached, the rest of the samples are "skipped", not
  failed (the optimizer tests don't need the LLM and still run).
- A reply that can't be used even after asking again is a failure, and its
  raw text is printed.
- Groq's free plan allows 8,000 tokens a minute and 200,000 a day per model.
  The runner paces its calls to stay under the minute limit, and when the
  daily limit is reached it stops and marks the rest "skipped". --sample and
  --kind run part of the suite.

See docs/parser-tests.md.
"""

from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from combobite import llm, prompt, reply
from combobite.ignored import _words
from combobite.target import Target

DEFAULT_SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "parser_samples.json"
RUNS = 3
TOKENS_PER_MINUTE = 8_000  # Groq's free plan, per model
TOKENS_PER_DAY = 200_000  # the same
TOKENS_PER_CALL = 2_600  # about: the prompt with one menu, plus the reply and its reasoning
MIN_SECONDS_BETWEEN_CALLS = 2.0  # 30 requests a minute
BUSY_WAITS = (30.0, 60.0)  # when the service says "too many requests": wait, try again, then stop

# Why the LLM can't be used for the rest of the run.
STOP_REASONS = {llm.NO_KEY, llm.BAD_KEY, llm.NO_CREDIT, llm.OFFLINE, llm.REFUSED}


# --------------------------------------------------------------- results ---


@dataclass
class Run:
    """One run of one sample."""

    status: str  # "match", "mismatch", "bad_reply" or "skipped"
    got: dict | None = None  # {"target": ...} or {"error": ...}
    differences: list = field(default_factory=list)
    replies: list = field(default_factory=list)  # every raw reply, for bad replies
    calls: int = 0
    retried: bool = False  # the first reply had problems and the LLM was asked again
    tokens: int = 0
    seconds: float = 0.0
    note: str = ""  # why it was skipped


@dataclass
class SampleResult:
    sample: dict
    runs: list = field(default_factory=list)

    @property
    def done(self) -> list:
        return [r for r in self.runs if r.status != "skipped"]

    @property
    def matched(self) -> int:
        return sum(r.status == "match" for r in self.runs)

    @property
    def status(self) -> str:
        """"pass" (every run matched), "inconsistent" (some did), "fail" (none
        did), or "skipped" (none ran)."""
        if not self.done:
            return "skipped"
        if self.matched == len(self.done):
            return "pass"
        return "inconsistent" if self.matched else "fail"


@dataclass
class Report:
    results: list
    model: str = ""
    service: str = ""
    runs_per_sample: int = RUNS
    stopped: str | None = None  # why the rest were skipped
    seconds: float = 0.0

    def count(self, status: str) -> int:
        return sum(r.status == status for r in self.results)

    @property
    def runs_done(self) -> int:
        return sum(len(r.done) for r in self.results)

    @property
    def runs_matched(self) -> int:
        return sum(r.matched for r in self.results)

    @property
    def calls(self) -> int:
        return sum(run.calls for r in self.results for run in r.runs)

    @property
    def tokens(self) -> int:
        return sum(run.tokens for r in self.results for run in r.runs)

    @property
    def ok(self) -> bool:
        """No sample failed or matched only sometimes (skipped ones don't count)."""
        return self.count("fail") == 0 and self.count("inconsistent") == 0

    def to_dict(self) -> dict:
        """For --save: what 9.3 records after each prompt change."""
        return {
            "prompt_version": prompt.PROMPT_VERSION, "service": self.service, "model": self.model,
            "runs_per_sample": self.runs_per_sample,
            "samples": {s: self.count(s) for s in ("pass", "inconsistent", "fail", "skipped")},
            "runs_matched": self.runs_matched, "runs_done": self.runs_done,
            "calls": self.calls, "tokens": self.tokens, "seconds": round(self.seconds, 1), "stopped": self.stopped,
            "results": [
                {"id": r.sample["id"], "status": r.status, "matched": r.matched, "runs": len(r.done),
                 "differences": [run.differences for run in r.runs if run.status in ("mismatch", "bad_reply")],
                 "bad_replies": [run.replies for run in r.runs if run.status == "bad_reply"]}
                for r in self.results
            ],
        }


# ------------------------------------------------------------- comparing ---


def _entry(raw: dict) -> tuple:
    """An item entry as (name, size, add-ons) and quantity, for comparing."""
    name = raw["item"] if raw.get("item") else f"any {raw['category']}"
    return (name, raw.get("size"), tuple(sorted(raw.get("add_ons") or []))), raw.get("quantity", 1)


def _describe(key: tuple, quantity: int) -> str:
    name, size, add_ons = key
    text = f"{quantity} x {name}" + (f" ({size})" if size else "")
    return text + (f" + {', '.join(add_ons)}" if add_ons else "")


def _items(raw_items: list) -> dict:
    counts: dict = {}
    for raw in raw_items:
        key, quantity = _entry(raw)
        counts[key] = counts.get(key, 0) + quantity
    return counts


def _compare_targets(want: dict, got: dict) -> list:
    want = Target.from_dict(want).to_dict()
    got = Target.from_dict(got).to_dict()
    differences = []
    for name, label in (("chain", "chain"), ("goal", "goal"), ("max_price_cents", "budget (cents)"),
                        ("min_calories", "min calories"), ("max_calories", "max calories")):
        if want[name] != got[name]:
            differences.append(f"{label}: wanted {want[name]!r}, got {got[name]!r}")

    wanted, found = _items(want["items"]), _items(got["items"])
    for key in wanted:
        if key not in found:
            differences.append(f"items: missing {_describe(key, wanted[key])}")
        elif found[key] != wanted[key]:
            differences.append(f"items: wanted {_describe(key, wanted[key])}, got {found[key]}")
    for key in found:
        if key not in wanted:
            differences.append(f"items: extra {_describe(key, found[key])}")

    # Flagged parts match when the reply's phrase contains the expected words.
    flagged = [_words(p) for p in got["unsupported"]]
    used = set()
    for phrase in want["unsupported"]:
        match = next((i for i, f in enumerate(flagged) if i not in used and _words(phrase) in f), None)
        if match is None:
            differences.append(f"flagged parts: missing '{phrase}'")
        else:
            used.add(match)
    for i, phrase in enumerate(got["unsupported"]):
        if i not in used:
            differences.append(f"flagged parts: extra '{phrase}'")
    return differences


def _compare_errors(want: dict, got: dict) -> list:
    if want["error"] != got["error"]:
        return [f"error: wanted {want['error']}, got {got['error']}"]
    differences = []
    for name in ("chain", "fallback_category"):
        if name in want and want[name] != got.get(name):
            differences.append(f"{name}: wanted {want[name]!r}, got {got.get(name)!r}")
    for name in ("item_text", "chain_text"):  # in the customer's words: compared loosely
        if name in want and _words(want[name]) not in _words(got.get(name) or ""):
            differences.append(f"{name}: wanted {want[name]!r}, got {got.get(name)!r}")
    if "chains" in want and sorted(want["chains"]) != sorted(got.get("chains") or []):
        differences.append(f"chains: wanted {sorted(want['chains'])}, got {sorted(got.get('chains') or [])}")
    return differences


def compare(want: dict, got: dict) -> list:
    """The differences between an expected answer and a checked result, both
    {"target": ...} or {"error": ...}. Empty when they match."""
    if "target" in want and "target" in got:
        return _compare_targets(want["target"], got["target"])
    if "error" in want and "error" in got:
        return _compare_errors(want, got)
    wanted = "a target" if "target" in want else f"error {want['error']}"
    found = "a target" if "target" in got else f"error {got['error']}" + _error_detail(got)
    return [f"wanted {wanted}, got {found}"]


def _error_detail(got: dict) -> str:
    """The customer's words an error is about, so a saved result shows what
    the LLM couldn't place ("bacanator"), not just the kind of error."""
    text = got.get("item_text") or got.get("chain_text")
    return f' ("{text}")' if text else ""


def answers(sample: dict) -> list:
    """Every answer that counts as a match: the expected one, then also_accept."""
    return [sample["expect"]] + [{"target": t} for t in sample.get("also_accept", [])]


def judge(sample: dict, got: dict) -> list:
    """Empty when `got` matches any acceptable answer; otherwise the
    differences from the closest one."""
    best = None
    for answer in answers(sample):
        differences = compare(answer, got)
        if not differences:
            return []
        if best is None or len(differences) < len(best):
            best = differences
    return best


# --------------------------------------------------------------- pacing ---


class PacedClient:
    """Wraps an LLM client so calls stay under a tokens-per-minute budget,
    with a short gap between calls."""

    def __init__(self, client, tokens_per_minute: int = TOKENS_PER_MINUTE,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 min_gap: float = MIN_SECONDS_BETWEEN_CALLS):
        self.client = client
        self.model = getattr(client, "model", "")
        self.budget = tokens_per_minute
        self._clock, self._sleep, self._min_gap = clock, sleep, min_gap
        self._recent: deque = deque()  # (time, tokens)
        self._next = TOKENS_PER_CALL
        self._last = None
        self.waited = 0.0
        self.calls = 0
        self.tokens = 0
        self.service = ""

    def _wait(self, seconds: float) -> None:
        if seconds > 0:
            self._sleep(seconds)
            self.waited += seconds

    def pause(self, seconds: float) -> None:
        """Wait (after a "too many requests"), and forget the recent calls."""
        self._wait(seconds)
        self._recent.clear()

    def complete(self, system, messages, max_tokens=llm.DEFAULT_MAX_TOKENS, time_limit=None):
        if self._last is not None:
            self._wait(self._min_gap - (self._clock() - self._last))
        while True:
            now = self._clock()
            while self._recent and now - self._recent[0][0] >= 60.0:
                self._recent.popleft()
            used = sum(tokens for _, tokens in self._recent)
            if not self._recent or used + self._next <= self.budget:
                break
            self._wait(60.0 - (now - self._recent[0][0]) + 0.1)
        self._last = self._clock()
        answer = self.client.complete(system, messages, max_tokens, time_limit=time_limit) \
            if time_limit is not None else self.client.complete(system, messages, max_tokens)
        self.calls += 1  # answered calls only
        used = (answer.input_tokens + answer.output_tokens) or TOKENS_PER_CALL
        self._recent.append((self._last, used))
        self._next = max(used, 1)
        self.tokens += used
        self.service = answer.service or self.service
        self.model = answer.model or self.model
        return answer


# --------------------------------------------------------------- running ---


def load_samples(path: Path = DEFAULT_SAMPLES) -> list:
    return json.loads(Path(path).read_text(encoding="utf-8"))["samples"]


def choose(samples: list, ids=(), kinds=()) -> list:
    """The samples to run: all, or only those with these ids or kinds.
    Raises ValueError for an id or kind that doesn't exist."""
    known_ids = {s["id"] for s in samples}
    known_kinds = {s["kind"] for s in samples}
    for wanted, known, what in ((ids, known_ids, "sample"), (kinds, known_kinds, "kind")):
        unknown = [w for w in wanted if w not in known]
        if unknown:
            raise ValueError(f"no {what} {', '.join(unknown)}; there are: {', '.join(sorted(known))}")
    if not ids and not kinds:
        return list(samples)
    return [s for s in samples if s["id"] in ids or s["kind"] in kinds]


def _one_run(sample: dict, chains, client: PacedClient) -> Run:
    calls_before, tokens_before = client.calls, client.tokens
    start = time.monotonic()
    try:
        result = reply.interpret(sample["request"], chains, client, sample["session_chain"])
    except reply.CouldNotInterpret as gave_up:
        return Run("bad_reply", replies=[a.reply for a in gave_up.attempts],
                   differences=[f"the reply couldn't be used after {len(gave_up.attempts)} tries: "
                                + "; ".join(gave_up.attempts[-1].problems)],
                   calls=client.calls - calls_before, tokens=client.tokens - tokens_before,
                   seconds=time.monotonic() - start)
    got = {"target": result.target.to_dict()} if result.target else result.error.to_dict()
    differences = judge(sample, got)
    return Run("match" if not differences else "mismatch", got=got, differences=differences,
               replies=[a.reply for a in result.attempts], calls=result.calls,
               retried=any(a.problems for a in result.attempts), tokens=client.tokens - tokens_before,
               seconds=time.monotonic() - start)


def run_parser_tests(samples: list, chains, client, runs: int = RUNS, progress: Callable | None = None,
                     tokens_per_minute: int = TOKENS_PER_MINUTE, clock=time.monotonic, sleep=time.sleep) -> Report:
    """Runs every sample `runs` times. `client` is any LLM client (for the real
    thing, llm.client_from_env()). `progress(result)` is called after each sample."""
    paced = client if isinstance(client, PacedClient) else PacedClient(client, tokens_per_minute, clock, sleep)
    report = Report(results=[], model=paced.model, runs_per_sample=runs)
    start = clock()
    for sample in samples:
        result = SampleResult(sample)
        for _ in range(runs):
            if report.stopped:
                result.runs.append(Run("skipped", note=report.stopped))
                continue
            for wait in (*BUSY_WAITS, None):
                try:
                    result.runs.append(_one_run(sample, chains, paced))
                    break
                except llm.LLMUnavailable as problem:
                    if problem.reason == llm.BUSY and wait is not None:
                        paced.pause(wait)
                        continue
                    if problem.reason == llm.BUSY:
                        report.stopped = (f"the LLM is still limiting requests after waiting; its daily free "
                                          f"limit is probably used up ({str(problem).rstrip('.')})")
                    elif problem.reason in STOP_REASONS:
                        report.stopped = f"the LLM can't be reached ({str(problem).rstrip('.')})"
                    result.runs.append(Run("skipped", note=str(problem) if not report.stopped else report.stopped))
                    break
        report.results.append(result)
        if progress:
            progress(result)
    report.seconds = clock() - start
    report.model, report.service = paced.model, paced.service
    return report


# -------------------------------------------------------------- printing ---


def _short(text: str, width: int = 52) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def sample_lines(result: SampleResult, runs: int) -> list:
    """The report lines for one sample: a summary line, then what differed."""
    sample = result.sample
    done = len(result.done)
    if result.status == "skipped":
        score = "skipped"
    else:
        score = f"{result.matched} of {done}" + (f" ({runs - done} skipped)" if done < runs else "")
    mark = {"pass": "pass", "inconsistent": "SOMETIMES", "fail": "FAIL", "skipped": "skip"}[result.status]
    lines = [f"  {sample['id']:<4} {mark:<9} {score:<10} {_short(sample['request'])}"]

    # Runs that went wrong the same way are listed together.
    shown: dict = {}
    for n, run in enumerate(result.runs, 1):
        if run.status in ("mismatch", "bad_reply"):
            shown.setdefault(tuple(run.differences), []).append((n, run))
    for differences, numbered in shown.items():
        which = " and ".join(str(n) for n, _ in numbered)
        label = "run" if len(numbered) == 1 else "runs"
        for difference in differences:
            lines.append(f"         {label} {which}: {difference}")
        run = numbered[0][1]
        if run.status == "bad_reply":
            for i, raw in enumerate(run.replies, 1):
                lines.append(f"           reply {i}: {_short(' '.join(raw.split()) or '(empty)', 100)}")
    retried = [n for n, run in enumerate(result.runs, 1) if run.retried and run.status == "match"]
    if retried:
        lines.append(f"         (run {' and '.join(map(str, retried))} matched after the LLM was asked again)")
    return lines


def summary_lines(report: Report) -> list:
    lines = []
    if report.stopped:
        lines.append(f"Stopped early: {report.stopped}.")
        lines.append("The samples not run are marked skipped, not failed.")
    done, matched = report.runs_done, report.runs_matched
    rate = f" ({matched / done:.0%})" if done else ""
    lines.append(f"Samples: {report.count('pass')} matched every run, {report.count('inconsistent')} sometimes, "
                 f"{report.count('fail')} never, {report.count('skipped')} skipped.")
    lines.append(f"Runs matched: {matched} of {done}{rate}. {report.calls} LLM calls, about {report.tokens:,} "
                 f"tokens, {report.seconds / 60:.1f} minutes.")
    return lines


def estimate_line(samples: int, runs: int) -> str:
    calls = samples * runs
    tokens = calls * TOKENS_PER_CALL
    minutes = tokens / TOKENS_PER_MINUTE
    line = (f"{samples} samples x {runs} runs = {calls} calls, about {tokens:,} tokens and "
            f"{minutes:.0f} minutes at Groq's free rate.")
    if tokens > TOKENS_PER_DAY:
        line += (f" That's more than the free {TOKENS_PER_DAY:,} tokens a day, so the run may stop part way; "
                 "use --kind or --sample to split it across days.")
    return line


# ------------------------------------------- combining saved results (9.3) -


def combine(saved: list) -> dict:
    """Adds up results saved with --save (for example a full suite split over
    two days), so each prompt change gets one pass rate. A sample in more than
    one file counts from the last file. Raises ValueError when the files are
    from different prompt versions or models, since their pass rates don't add."""
    if not saved:
        raise ValueError("no results to combine")
    versions = {d.get("prompt_version") for d in saved}
    models = {d.get("model") for d in saved}
    if len(versions) > 1 or len(models) > 1:
        raise ValueError(f"these results are from different prompts or models (prompt versions "
                         f"{sorted(map(str, versions))}, models {sorted(map(str, models))}); combine one at a time")
    by_id = {}
    for data in saved:
        for result in data["results"]:
            by_id[result["id"]] = result
    results = list(by_id.values())
    count = {status: sum(r["status"] == status for r in results) for status in ("pass", "inconsistent", "fail",
                                                                                  "skipped")}
    return {
        "prompt_version": versions.pop(), "model": models.pop(), "samples": count, "results": results,
        "runs_matched": sum(r["matched"] for r in results), "runs_done": sum(r["runs"] for r in results),
        "tokens": sum(d.get("tokens", 0) for d in saved), "files": len(saved),
    }


def combined_lines(total: dict) -> list:
    """The combined pass rate, what didn't always match, and a line for the work log."""
    count, done, matched = total["samples"], total["runs_done"], total["runs_matched"]
    rate = f"{matched / done:.1%}" if done else "n/a"
    ran = len(total["results"]) - count["skipped"]
    lines = [f"Prompt version {total['prompt_version']}, model {total['model']}, from {total['files']} file(s):",
             f"  Samples: {count['pass']} matched every run, {count['inconsistent']} sometimes, {count['fail']} never, "
             f"{count['skipped']} skipped.",
             f"  Runs matched: {matched} of {done} ({rate})."]
    for r in total["results"]:
        if r["status"] in ("inconsistent", "fail"):
            lines.append(f"  {r['id']}: {r['matched']} of {r['runs']}")
            for differences in r["differences"]:
                lines.append(f"      {'; '.join(differences)}")
    lines.append("For the work log:")
    lines.append(f"  Prompt v{total['prompt_version']} ({total['model']}): {count['pass']} of {ran} samples matched "
                 f"every run; {matched} of {done} runs matched ({rate}).")
    return lines

