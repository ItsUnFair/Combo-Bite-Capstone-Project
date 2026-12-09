"""Task 9.2 tests: the --test-parser runner.

A pretend LLM answers from the parser samples themselves (perfectly, wrongly,
or not at all), and every answer goes through the real prompt, reply checks
and comparison. So these need no key and no internet, and they show the
runner scores a perfect LLM 30 of 30."""

import json
import re

import pytest

from combobite import llm, parser_tests, prompt
from combobite.cli import main
from combobite.cli import test_parser as run_command
from combobite.engine import StartupReport
from combobite.target import Target

from chain_menus import CHAINS, ROOT

SAMPLES = parser_tests.load_samples(ROOT / "tests" / "parser_samples.json")
BY_REQUEST = {s["request"]: s for s in SAMPLES}
BY_ID = {s["id"]: s for s in SAMPLES}


def right_answer(sample, which=0):
    answer = parser_tests.answers(sample)[which]
    if "target" in answer:
        return json.dumps({"target": Target.from_dict(answer["target"]).to_dict()})
    return json.dumps(answer)


def request_in(messages):
    return re.search(r"<<<(.*)>>>", messages[0]["content"], re.DOTALL).group(1)


class PretendLLM:
    """Answers each request from the parser samples. `script` maps a sample id
    to a list of answers, one per call: a JSON string, an exception, or None
    for the right answer. Samples not in `script` always get the right answer."""

    model = "pretend"

    def __init__(self, script=None, tokens=2600):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.tokens = tokens
        self.calls = []

    def complete(self, system, messages, max_tokens=512, time_limit=None):
        sample = BY_REQUEST[request_in(messages)]
        self.calls.append(sample["id"])
        planned = self.script.get(sample["id"])
        answer = planned.pop(0) if planned else None
        if isinstance(answer, Exception):
            raise answer
        text = right_answer(sample) if answer is None else answer
        return llm.LLMReply(text=text, model="pretend", seconds=0.1, input_tokens=self.tokens - 100,
                            output_tokens=100, service="Pretend")


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(round(seconds, 1))
        self.now += seconds


def run(samples, client, runs=3, **options):
    clock = Clock()
    report = parser_tests.run_parser_tests(samples, CHAINS, client, runs, clock=clock, sleep=clock.sleep, **options)
    return report, clock


def status_of(report, sample_id):
    return next(r for r in report.results if r.sample["id"] == sample_id)


# ------------------------------------------------- a perfect LLM scores 30/30

def test_a_perfect_llm_matches_every_sample_every_run():
    report, _ = run(SAMPLES, PretendLLM())
    assert report.count("pass") == len(SAMPLES) == 30
    assert report.runs_matched == report.runs_done == 90
    assert report.calls == 90 and report.ok and report.stopped is None


def test_every_also_accept_answer_matches_too():
    script = {s["id"]: [right_answer(s, n) for n in range(1, len(parser_tests.answers(s)))]
              for s in SAMPLES if s.get("also_accept")}
    assert script  # s04 and q02 have other fair readings
    report, _ = run([BY_ID[i] for i in script], PretendLLM(script), runs=1)
    assert report.count("pass") == len(script)


# -------------------------------------------------------- what's reported --

def target(**fields):
    t = {"format_version": 1, "chain": "mcdonalds", "goal": "cheapest", "max_price_cents": None,
         "min_calories": None, "max_calories": None, "items": [], "unsupported": []}
    t.update(fields)
    return json.dumps({"target": t})


ONE_CHEESEBURGER = target(items=[{"item": "cheeseburger", "quantity": 1, "size": None, "add_ons": []},
                                 {"item": "fries", "quantity": 1, "size": "large", "add_ons": []}])


def test_a_wrong_field_is_named():
    report, _ = run([BY_ID["p03"]], PretendLLM({"p03": [ONE_CHEESEBURGER] * 3}))
    result = status_of(report, "p03")
    assert result.status == "fail" and result.matched == 0
    assert result.runs[0].differences == ["items: wanted 2 x cheeseburger, got 1"]
    lines = parser_tests.sample_lines(result, 3)
    assert "FAIL" in lines[0] and "0 of 3" in lines[0]
    assert lines[1].strip() == "runs 1 and 2 and 3: items: wanted 2 x cheeseburger, got 1"
    assert not report.ok


def test_matching_only_sometimes_is_reported_as_2_of_3():
    report, _ = run([BY_ID["p03"]], PretendLLM({"p03": [None, ONE_CHEESEBURGER, None]}))
    result = status_of(report, "p03")
    assert result.status == "inconsistent" and result.matched == 2
    lines = parser_tests.sample_lines(result, 3)
    assert "SOMETIMES" in lines[0] and "2 of 3" in lines[0]
    assert lines[1].strip().startswith("run 2: items:")


def test_a_reply_that_cant_be_used_is_a_failure_and_is_printed():
    report, _ = run([BY_ID["p01"]], PretendLLM({"p01": ["Sure! Under $10 at McDonald's.", "Still prose."] * 3}))
    result = status_of(report, "p01")
    assert result.status == "fail" and all(r.status == "bad_reply" for r in result.runs)
    lines = "\n".join(parser_tests.sample_lines(result, 3))
    assert "couldn't be used after 2 tries" in lines
    assert "reply 1: Sure! Under $10 at McDonald's." in lines and "reply 2: Still prose." in lines


def test_a_match_after_asking_again_is_a_match_but_noted():
    report, _ = run([BY_ID["p01"]], PretendLLM({"p01": ["not json", None, None, None]}))
    result = status_of(report, "p01")
    assert result.status == "pass" and result.runs[0].retried and result.runs[0].calls == 2
    assert "(run 1 matched after the LLM was asked again)" in parser_tests.sample_lines(result, 3)[-1]


def test_a_wrong_error_kind():
    wrong = json.dumps({"error": "unknown_chain", "chain_text": "Wendy's"})
    report, _ = run([BY_ID["e01"]], PretendLLM({"e01": [wrong] * 6}), runs=1)
    # "Wendy's" is a chain ComboBite covers, so the reply checks send it back
    # twice, then it counts as a reply that can't be used.
    assert status_of(report, "e01").runs[0].status == "bad_reply"
    wrong = json.dumps({"error": "not_food"})
    report, _ = run([BY_ID["e01"]], PretendLLM({"e01": [wrong]}), runs=1)
    assert status_of(report, "e01").runs[0].differences == ["error: wanted item_not_on_menu, got not_food"]


# -------------------------------------------------- can't reach the LLM ----

def test_offline_from_the_start_skips_everything():
    report, _ = run(SAMPLES, PretendLLM({"p01": [llm.LLMUnavailable(llm.OFFLINE, "Couldn't reach Groq.")]}))
    assert report.count("skipped") == 30 and report.calls == 0
    assert report.ok  # skipped isn't failed
    assert "can't be reached" in report.stopped
    assert parser_tests.sample_lines(report.results[0], 3)[0].split()[1:3] == ["skip", "skipped"]


def test_offline_part_way_skips_the_rest():
    script = {"p03": [None, llm.LLMUnavailable(llm.OFFLINE, "Couldn't reach Groq.")]}
    report, _ = run(SAMPLES[:6], PretendLLM(script))
    assert [r.status for r in report.results] == ["pass", "pass", "pass", "skipped", "skipped", "skipped"]
    p03 = status_of(report, "p03")
    assert p03.matched == 1 and len(p03.done) == 1  # 1 of 1, 2 skipped
    assert "1 of 1 (2 skipped)" in parser_tests.sample_lines(p03, 3)[0]
    assert "Stopped early" in parser_tests.summary_lines(report)[0]


def test_no_key_skips_everything_with_no_calls():
    no_key = llm.LLMUnavailable(llm.NO_KEY, "No LLM API key is set.")
    report, _ = run(SAMPLES[:3], PretendLLM({s["id"]: [no_key] for s in SAMPLES[:3]}))
    assert report.count("skipped") == 3 and report.calls == 0


def test_a_timeout_skips_one_run_only():
    report, _ = run([BY_ID["p01"], BY_ID["p02"]],
                    PretendLLM({"p01": [None, llm.LLMUnavailable(llm.TIMEOUT, "slow"), None]}))
    p01 = status_of(report, "p01")
    assert [r.status for r in p01.runs] == ["match", "skipped", "match"] and p01.status == "pass"
    assert status_of(report, "p02").status == "pass" and report.stopped is None


def test_too_many_requests_waits_and_carries_on():
    busy = llm.LLMUnavailable(llm.BUSY, "Groq is limiting requests.")
    report, clock = run([BY_ID["p01"]], PretendLLM({"p01": [busy, None, None, None]}))
    assert status_of(report, "p01").status == "pass" and 30.0 in clock.sleeps


def test_the_daily_limit_stops_the_run():
    busy = llm.LLMUnavailable(llm.BUSY, "Groq is limiting requests.")
    report, clock = run(SAMPLES[:3], PretendLLM({"p01": [busy] * 3}))
    assert 30.0 in clock.sleeps and 60.0 in clock.sleeps
    assert report.count("skipped") == 3 and "daily free limit" in report.stopped


# ---------------------------------------------------------------- pacing --

def test_calls_stay_under_the_tokens_per_minute_budget():
    report, clock = run(SAMPLES[:4], PretendLLM(tokens=2600), runs=1)
    # 3 calls fit in 8,000 tokens; the 4th waits for the first to leave the minute.
    assert report.calls == 4
    assert clock.sleeps[:3] == [2.0, 2.0, 2.0] and clock.sleeps[3] > 50


def test_the_budget_can_be_changed():
    report, clock = run(SAMPLES[:4], PretendLLM(tokens=2600), runs=1, tokens_per_minute=100_000)
    assert all(s <= 2.0 for s in clock.sleeps)


def test_the_estimate_warns_about_the_daily_limit():
    assert "more than the free 200,000 tokens a day" in parser_tests.estimate_line(30, 3)
    assert "more than" not in parser_tests.estimate_line(4, 3)
    assert "30 samples x 3 runs = 90 calls" in parser_tests.estimate_line(30, 3)


# -------------------------------------------------------------- comparing --

def tgt(**fields):
    return {"target": {"format_version": 1, **fields}}


@pytest.mark.parametrize("want, got, differences", [
    (tgt(chain="wendys"), tgt(chain="wendys"), []),
    (tgt(chain="wendys"), tgt(chain="mcdonalds"), ["chain: wanted 'wendys', got 'mcdonalds'"]),
    (tgt(max_price_cents=1000), tgt(max_price_cents=1200), ["budget (cents): wanted 1000, got 1200"]),
    (tgt(min_calories=700, max_calories=900), tgt(min_calories=700),
     ["max calories: wanted 900, got None"]),
    (tgt(items=[{"item": "big_mac"}, {"item": "fries"}]), tgt(items=[{"item": "fries"}, {"item": "big_mac"}]), []),
    (tgt(items=[{"item": "fries", "size": "large"}]), tgt(items=[{"item": "fries"}]),
     ["items: missing 1 x fries (large)", "items: extra 1 x fries"]),
    (tgt(items=[{"category": "drink"}]), tgt(items=[{"category": "drink"}, {"item": "fries"}]),
     ["items: extra 1 x fries"]),
    (tgt(items=[{"item": "a", "quantity": 1}, {"item": "a", "quantity": 1}]), tgt(items=[{"item": "a", "quantity": 2}]),
     []),
    (tgt(unsupported=["no pickles"]), tgt(unsupported=["No Pickles please"]), []),
    (tgt(unsupported=["no pickles"]), tgt(unsupported=["pickles"]), ["flagged parts: missing 'no pickles'",
                                                                     "flagged parts: extra 'pickles'"]),
    (tgt(), tgt(unsupported=["cheap"]), ["flagged parts: extra 'cheap'"]),
    ({"error": "item_not_on_menu", "chain": "wendys", "item_text": "Big Mac", "fallback_category": "burger"},
     {"error": "item_not_on_menu", "chain": "wendys", "item_text": "a big mac", "fallback_category": "burger"}, []),
    ({"error": "item_not_on_menu", "chain": "wendys", "item_text": "Big Mac", "fallback_category": "burger"},
     {"error": "item_not_on_menu", "chain": "wendys", "item_text": "Big Mac", "fallback_category": None},
     ["fallback_category: wanted 'burger', got None"]),
    ({"error": "multiple_chains", "chains": ["mcdonalds", "wendys"]},
     {"error": "multiple_chains", "chains": ["wendys", "mcdonalds"]}, []),
    ({"error": "unknown_chain", "chain_text": "chick-fil-a"}, {"error": "unknown_chain", "chain_text": "Chick-fil-A"},
     []),
    ({"error": "item_not_on_menu", "chain": "wendys", "item_text": "Big Mac", "fallback_category": "burger"},
     {"error": "item_not_on_menu", "chain": "wendys", "item_text": "Whopper", "fallback_category": "burger"},
     ["item_text: wanted 'Big Mac', got 'Whopper'"]),
    ({"error": "unknown_chain", "chain_text": "chick-fil-a"}, {"error": "unknown_chain", "chain_text": "Arby's"},
     ["chain_text: wanted 'chick-fil-a', got \"Arby's\""]),
    ({"error": "multiple_chains", "chains": ["wendys", "mcdonalds"]},
     {"error": "multiple_chains", "chains": ["mcdonalds", "wendys"]}, []),
    ({"error": "contradiction"}, {"error": "contradiction", "explain": "anything"}, []),
    ({"error": "not_food"}, tgt(chain="wendys"), ["wanted error not_food, got a target"]),
    (tgt(chain="wendys"), {"error": "item_not_on_menu", "chain": "wendys", "item_text": "bacanator",
                           "fallback_category": "burger"},
     ['wanted a target, got error item_not_on_menu ("bacanator")']),
    (tgt(chain="wendys"), {"error": "unknown_chain", "chain_text": "Arby's"},
     ['wanted a target, got error unknown_chain ("Arby\'s")']),
    (tgt(chain="wendys"), {"error": "not_food"}, ["wanted a target, got error not_food"]),
])
def test_compare(want, got, differences):
    assert parser_tests.compare(want, got) == differences


def test_judge_reports_the_closest_answer():
    sample = BY_ID["s04"]  # a whopper meal: three fair readings
    got = tgt(chain="burger_king", items=[{"item": "whopper"}, {"item": "fries"}, {"item": "sprite"}])
    differences = parser_tests.judge(sample, got)
    # The first also_accept reading (whopper, fries, any drink) is as close as any.
    assert differences == ["items: missing 1 x any drink", "items: extra 1 x sprite"]


# ------------------------------------------------------- choosing samples --

def test_choose():
    assert len(parser_tests.choose(SAMPLES)) == 30
    assert [s["id"] for s in parser_tests.choose(SAMPLES, ids=["p01", "e05"])] == ["p01", "e05"]
    assert {s["kind"] for s in parser_tests.choose(SAMPLES, kinds=["typo"])} == {"typo"}
    assert len(parser_tests.choose(SAMPLES, ids=["p01"], kinds=["typo"])) == 4
    with pytest.raises(ValueError, match="no sample zz9"):
        parser_tests.choose(SAMPLES, ids=["zz9"])
    with pytest.raises(ValueError, match="no kind silly"):
        parser_tests.choose(SAMPLES, kinds=["silly"])


# ------------------------------------------------------------ the command --

@pytest.fixture
def loaded(monkeypatch):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: StartupReport(folder="x", chains=CHAINS))


def groq_from_samples(wrong=None, models=None):
    """A pretend Groq server that answers from the samples."""
    def transport(url, headers, body, timeout):
        sent = json.loads(body)
        if models is not None:
            models.append(sent["model"])
        sample = BY_REQUEST[request_in(sent["messages"][1:])]
        content = (wrong or {}).get(sample["id"]) or right_answer(sample)
        data = {"model": sent["model"], "usage": {"prompt_tokens": 2400, "completion_tokens": 120},
                "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}
        return 200, json.dumps(data).encode()
    return transport


def no_waiting():
    clock = Clock()
    return {"clock": clock, "sleep": clock.sleep}


def test_command_runs_the_samples(loaded, capsys):
    code = run_command(samples=["p01", "e05"], environ={"GROQ_API_KEY": "gsk_x"},
                       transport=groq_from_samples(), **no_waiting())
    out = capsys.readouterr().out
    assert code == 0
    assert f"Parser tests (task 9.2): prompt version {prompt.PROMPT_VERSION}, model openai/gpt-oss-120b." in out
    assert "2 samples x 3 runs = 6 calls" in out
    assert "  p01  pass      3 of 3" in out and "  e05  pass      3 of 3" in out
    assert "Samples: 2 matched every run, 0 sometimes, 0 never, 0 skipped." in out
    assert "Runs matched: 6 of 6 (100%). 6 LLM calls, about 15,120 tokens" in out


def test_command_fails_when_a_sample_doesnt_match(loaded, capsys):
    code = run_command(samples=["p03"], runs=1, environ={"GROQ_API_KEY": "gsk_x"},
                       transport=groq_from_samples({"p03": ONE_CHEESEBURGER}), **no_waiting())
    assert code == 1 and "FAIL" in capsys.readouterr().out


def test_command_offline_marks_everything_skipped(loaded, capsys):
    def offline(url, headers, body, timeout):
        raise OSError("Name or service not known")

    code = run_command(kinds=["error"], environ={"GROQ_API_KEY": "gsk_x"}, transport=offline, **no_waiting())
    out = capsys.readouterr().out
    assert code == 0
    assert out.count(" skip ") == 5 and "0 never, 5 skipped" in out and "0 LLM calls" in out
    assert "Couldn't reach Groq" in out


def test_command_without_a_key(loaded, capsys):
    assert run_command(samples=["p01"], environ={}, **no_waiting()) == 0
    out = capsys.readouterr().out
    assert "model none" in out and "No LLM API key is set" in out and "1 skipped" in out


def test_command_tests_another_model(loaded, capsys):
    models = []
    run_command(samples=["p01"], runs=1, model="openai/gpt-oss-20b", environ={"GROQ_API_KEY": "gsk_x"},
                transport=groq_from_samples(models=models), **no_waiting())
    assert models == ["openai/gpt-oss-20b"]
    assert "model openai/gpt-oss-20b" in capsys.readouterr().out


def test_command_saves_the_results(loaded, tmp_path, capsys):
    saved = tmp_path / "results.json"
    run_command(samples=["p03"], environ={"GROQ_API_KEY": "gsk_x"},
                transport=groq_from_samples({"p03": ONE_CHEESEBURGER}), save=str(saved), **no_waiting())
    data = json.loads(saved.read_text())
    assert data["prompt_version"] == prompt.PROMPT_VERSION and data["model"] == "openai/gpt-oss-120b"
    assert data["samples"] == {"pass": 0, "inconsistent": 0, "fail": 1, "skipped": 0}
    assert data["runs_matched"] == 0 and data["runs_done"] == 3
    assert data["results"][0]["differences"][0] == ["items: wanted 2 x cheeseburger, got 1"]
    assert f"Saved the results to {saved}." in capsys.readouterr().out


def test_command_unknown_sample(loaded, capsys):
    assert run_command(samples=["zz9"], environ={}) == 2
    assert "no sample zz9" in capsys.readouterr().err


def test_parser_options_need_test_parser(capsys):
    for args in (["--sample", "p01"], ["--kind", "typo"], ["--runs", "1"], ["--model", "x"], ["--save", "x.json"]):
        with pytest.raises(SystemExit):
            main(args)
    with pytest.raises(SystemExit):
        main(["--test-parser", "--runs", "0"])


# ------------------------------------------- combining saved results (9.3) -

def saved(results, version=1, model="openai/gpt-oss-120b", tokens=1000):
    return {"prompt_version": version, "model": model, "tokens": tokens, "results": [
        {"id": i, "status": st, "matched": m, "runs": 0 if st == "skipped" else 3, "differences": d, "bad_replies": []}
        for i, st, m, d in results]}


DAY1 = saved([("p01", "pass", 3, []), ("p02", "pass", 3, [])])
DAY2 = saved([("c02", "inconsistent", 2, [["items: missing 1 x fries", "items: extra 1 x any side"]]),
              ("e01", "pass", 3, [])])


def test_combine_two_days():
    total = parser_tests.combine([DAY1, DAY2])
    assert total["samples"] == {"pass": 3, "inconsistent": 1, "fail": 0, "skipped": 0}
    assert (total["runs_matched"], total["runs_done"], total["tokens"]) == (11, 12, 2000)
    lines = parser_tests.combined_lines(total)
    assert "  c02: 2 of 3" in lines and "      items: missing 1 x fries; items: extra 1 x any side" in lines
    assert lines[-1] == ("  Prompt v1 (openai/gpt-oss-120b): 3 of 4 samples matched every run; 11 of 12 runs "
                         "matched (91.7%).")


def test_a_rerun_sample_counts_from_the_last_file():
    rerun = saved([("c02", "pass", 3, [])])
    assert parser_tests.combine([DAY2, rerun])["samples"]["pass"] == 2


@pytest.mark.parametrize("other", [saved([], version=2), saved([], model="openai/gpt-oss-20b")])
def test_different_prompts_or_models_dont_add_up(other):
    with pytest.raises(ValueError, match="different prompts or models"):
        parser_tests.combine([DAY1, other])


def test_skipped_samples_dont_count_as_run():
    total = parser_tests.combine([saved([("p01", "pass", 3, []), ("p02", "skipped", 0, [])])])
    assert parser_tests.combined_lines(total)[-1].endswith("1 of 1 samples matched every run; 3 of 3 runs matched "
                                                           "(100.0%).")


def test_combine_results_command(tmp_path, capsys):
    a, b = tmp_path / "day1.json", tmp_path / "day2.json"
    a.write_text(json.dumps(DAY1)), b.write_text(json.dumps(DAY2))
    assert main(["--combine-results", str(a), str(b)]) == 0
    assert "Runs matched: 11 of 12 (91.7%)." in capsys.readouterr().out
    assert main(["--combine-results", str(tmp_path / "missing.json")]) == 2
    assert "Couldn't combine those results" in capsys.readouterr().err
