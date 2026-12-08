"""Task 2.4 tests: checking the LLM's reply against the menu, and asking again.

The bad replies are in tests/bad_replies.json (written before the checks).
Everything runs on the real chain data with scripted LLM replies, so no key,
engine or internet is needed."""

import json

import pytest

from combobite import llm, prompt, questions, reply
from combobite.cli import main, parse_request
from combobite.engine import StartupReport
from combobite.target import Target

from chain_menus import CHAINS, ROOT, SAMPLE_CHAIN

CASES = json.loads((ROOT / "tests" / "bad_replies.json").read_text(encoding="utf-8"))["cases"]
SAMPLES = json.loads((ROOT / "tests" / "parser_samples.json").read_text(encoding="utf-8"))["samples"]


def check(text, request, session=None, chains=CHAINS):
    sent = prompt.build_prompt(request, chains, session).menus
    return reply.check_reply(text, request=request, chains=chains, menus_sent=sent, session_chain=session)


def target_json(chain="mcdonalds", items=(), **fields):
    t = {"format_version": 1, "chain": chain, "goal": "cheapest", "max_price_cents": None, "min_calories": None,
         "max_calories": None, "items": list(items), "unsupported": []}
    t.update(fields)
    return t


def item(item_id, quantity=1, size=None, add_ons=()):
    return {"item": item_id, "quantity": quantity, "size": size, "add_ons": list(add_ons)}


TWO_CB = json.dumps({"target": target_json(items=[item("cheeseburger", 2)])})
R = "two cheeseburgers at mcdonalds"


# --------------------------------------------------- the bad replies ------

def test_bad_replies_cover_every_kind_of_mistake():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))
    for group in ("read", "err", "shape", "chain", "item", "num"):
        assert sum(i.startswith(group) for i in ids) >= 5 or group == "chain", group
    kinds = {next(iter(c["expect"])) for c in CASES}
    assert kinds == {"target", "error", "problems", "need_menu"}


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_bad_reply(case):
    chains = CHAINS + [SAMPLE_CHAIN] if case.get("sample_chain") else CHAINS
    found = check(case["reply"], case["request"], case["session_chain"], chains)
    expect = case["expect"]

    if "problems" in expect:
        assert not found.ok and found.problems and found.target is None and found.error is None
        said = " ".join(found.problems).lower()
        for words in expect["problems"]:
            assert words.lower() in said, f"{words!r} not in {found.problems}"
    elif "need_menu" in expect:
        assert not found.ok and found.need_menu == expect["need_menu"] and not found.problems
    else:
        assert found.ok, found.problems
        if "target" in expect:
            assert found.error is None
            assert found.target.to_dict() == Target.from_dict(expect["target"]).to_dict()
        else:
            assert found.target is None
            assert found.error.to_dict() == expect["error"]

    fixed = " ".join(found.fixes).lower()
    for words in case.get("fixes", []):
        assert words.lower() in fixed, f"{words!r} not in {found.fixes}"
    if "fixes" not in case and "problems" not in expect:
        assert found.fixes == []


# ------------------------------------------- right answers pass as-is -----

def _right_answers():
    for sample in SAMPLES:
        expect = sample["expect"]
        answers = [expect] + [{"target": t} for t in sample.get("also_accept", [])]
        for n, answer in enumerate(answers):
            yield pytest.param(sample, answer, id=f"{sample['id']}-{n}")


@pytest.mark.parametrize("sample, answer", list(_right_answers()))
def test_every_right_parser_answer_passes_the_checks(sample, answer):
    """The checks must never reject a right answer (tests/parser_samples.json)."""
    found = check(json.dumps(answer), sample["request"], sample["session_chain"])
    assert found.ok, found.problems
    assert found.fixes == []
    if "target" in answer:
        assert found.target.to_dict() == Target.from_dict(answer["target"]).to_dict()
    else:
        assert found.error.to_dict() == answer


# ------------------------------------------------------ the checks --------

def test_checks_dont_change_the_reply_text_meaning_for_good_replies():
    found = check(TWO_CB, R)
    assert found.ok and found.fixes == [] and found.target.items[0].quantity == 2


def test_several_problems_are_all_reported():
    bad = json.dumps({"target": target_json(items=[item("big_mac_deluxe"), {"category": "pizza", "quantity": 1},
                                                   item("fries", size="huge")])})
    found = check(bad, R)
    said = " ".join(found.problems)
    assert len(found.problems) == 3
    assert "items[0]" in said and "items[1]" in said and "items[2]" in said


def test_a_reply_needing_a_menu_that_was_sent_is_fine():
    found = check(json.dumps({"target": target_json("taco_bell", [item("crunchwrap_supreme")])}),
                  "a crunchwrap at taco bell")
    assert found.ok and found.need_menu is None


def test_fixes_keep_the_customer_wishes():
    raw = target_json(items=[item("Big Mac")], unsupported=["no pickles"])
    found = check(json.dumps({"target": raw}), "a big mac no pickles at mcdonalds")
    assert found.target.unsupported == ["no pickles"] and found.target.items[0].item == "big_mac"


def test_feedback_lists_every_problem():
    text = reply.feedback(["first problem.", "second problem."])
    assert "- first problem.\n- second problem." in text
    assert "exactly one JSON object" in text


# ----------------------------------------------------- asking again -------

def test_a_good_first_reply_needs_one_call():
    client = llm.ScriptedClient([TWO_CB])
    result = reply.interpret(R, CHAINS, client)
    assert result.calls == 1 and result.target.items[0].item == "cheeseburger"
    assert result.to_dict() == {"result": {"target": json.loads(TWO_CB)["target"]}, "calls": 1, "fixes": [],
                                "prompt_version": prompt.PROMPT_VERSION}


def test_a_wrong_reply_is_sent_back_with_its_problems():
    wrong = json.dumps({"target": target_json(items=[item("cheeseburger_deluxe", 2)])})
    client = llm.ScriptedClient([wrong, TWO_CB])
    result = reply.interpret(R, CHAINS, client)

    assert result.calls == 2 and result.target is not None
    first, second = client.calls
    assert second["system"] == first["system"]
    assert second["messages"][0] == first["messages"][0]
    assert second["messages"][1] == {"role": "assistant", "content": wrong}
    assert second["messages"][2]["role"] == "user"
    assert "cheeseburger_deluxe" in second["messages"][2]["content"]
    assert result.attempts[0].problems and not result.attempts[1].problems


def test_wrong_twice_gives_up_so_comboBite_asks_questions():
    wrong = "Sure! Two cheeseburgers."
    client = llm.ScriptedClient([wrong, wrong])
    with pytest.raises(reply.CouldNotInterpret) as gave_up:
        reply.interpret(R, CHAINS, client)
    assert len(gave_up.value.attempts) == 2 and len(client.calls) == 2
    assert isinstance(gave_up.value, reply.USE_QUESTIONS_INSTEAD)
    assert "after 2 tries" in str(gave_up.value) and "isn't JSON" in str(gave_up.value)


def test_an_empty_reply_is_sent_back_as_a_placeholder():
    client = llm.ScriptedClient(["", TWO_CB])
    reply.interpret(R, CHAINS, client)
    assert client.calls[1]["messages"][1] == {"role": "assistant", "content": "(empty reply)"}


def test_a_missing_menu_is_sent_without_using_up_the_retry():
    request = "at wendys... no wait, taco bel. a crunchwrap"
    crunchwrap = json.dumps({"target": target_json("taco_bell", [item("crunchwrap_supreme")])})
    wrong = json.dumps({"target": target_json("taco_bell", [item("crunchwrap")])})
    client = llm.ScriptedClient([crunchwrap, wrong, crunchwrap])
    result = reply.interpret(request, CHAINS, client)

    assert result.calls == 3 and result.target.chain == "taco_bell"
    assert result.attempts[0].need_menu == "taco_bell" and result.attempts[0].menus_sent == ("wendys",)
    second = client.calls[1]
    assert "Taco Bell (id: taco_bell;" in second["system"].split("# Menus", 1)[1]
    assert len(second["messages"]) == 1  # started over with the menu, not a retry
    assert result.attempts[1].menus_sent == ("wendys", "taco_bell")


def test_never_more_than_three_calls():
    request = "at wendys... no wait, taco bel. a crunchwrap"
    crunchwrap = json.dumps({"target": target_json("taco_bell", [item("crunchwrap")])})
    client = llm.ScriptedClient([crunchwrap, crunchwrap, crunchwrap, crunchwrap])
    with pytest.raises(reply.CouldNotInterpret):
        reply.interpret(request, CHAINS, client)
    assert len(client.calls) == 3


def test_an_error_reply_is_an_answer():
    client = llm.ScriptedClient(['{"error": "item_not_on_menu", "chain": "wendys", "item_text": "Big Mac", '
                                 '"fallback_category": "burger"}'])
    result = reply.interpret("a Big Mac at Wendy's", CHAINS, client)
    assert result.target is None and result.error.kind == "item_not_on_menu"
    assert result.to_dict()["result"]["fallback_category"] == "burger"


def test_llm_unavailable_passes_through():
    client = llm.ScriptedClient([llm.LLMUnavailable(llm.OFFLINE, "no internet")])
    with pytest.raises(reply.USE_QUESTIONS_INSTEAD):
        reply.interpret(R, CHAINS, client)


def test_a_too_long_request_never_reaches_the_llm():
    client = llm.ScriptedClient([])
    with pytest.raises(prompt.RequestTooLong):
        reply.interpret("x" * 501, CHAINS, client)
    assert client.calls == []


def test_session_chain_is_used_when_the_llm_leaves_it_out():
    client = llm.ScriptedClient([json.dumps({"target": target_json(None, [item("baconator")])})])
    result = reply.interpret("a baconator", CHAINS, client, session_chain="wendys")
    assert result.target.chain == "wendys" and "session chain" in result.fixes[0]


# ---------------------------------------------------------- --parse -------

@pytest.fixture
def loaded(monkeypatch):
    report = StartupReport(folder="data/chains", chains=CHAINS)
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: report)


def groq(*texts):
    answers = list(texts)

    def transport(url, headers, body, timeout):
        content = answers.pop(0)
        data = {"model": "openai/gpt-oss-120b", "usage": {"prompt_tokens": 2300, "completion_tokens": 80},
                "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}
        return 200, json.dumps(data).encode()
    return transport


KEY = {"GROQ_API_KEY": "gsk_x"}


def test_parse_prints_the_checked_target(loaded, capsys):
    assert parse_request(R, environ=KEY, transport=groq(TWO_CB)) == 0
    out = capsys.readouterr().out
    assert "Call 1: Groq answered in" in out and "menus sent: mcdonalds" in out
    assert "Checked target:" in out and '"item": "cheeseburger"' in out


def test_parse_shows_the_retry_and_the_fixes(loaded, capsys):
    wrong = json.dumps({"target": target_json(items=[item("cheeseburger_deluxe", 2)])})
    fixable = json.dumps({"target": target_json("McDonald's", [item("cheeseburger", 2)])})
    assert parse_request(R, environ=KEY, transport=groq(wrong, fixable)) == 0
    out = capsys.readouterr().out
    assert "Call 1:" in out and "The reply had problems:" in out and "cheeseburger_deluxe" in out
    assert "Call 2:" in out and 'Fixed here: changed chain "McDonald\'s" to its id mcdonalds.' in out


def test_parse_prints_a_request_error(loaded, capsys):
    answer = '{"error": "unknown_chain", "chain_text": "chick-fil-a"}'
    assert parse_request("chick-fil-a sandwich", environ=KEY, transport=groq(answer)) == 0
    assert "The request can't become a target (unknown_chain):" in capsys.readouterr().out


def test_parse_giving_up_points_to_the_questions(loaded, capsys):
    assert parse_request(R, environ=KEY, transport=groq("nope", "still nope"), io=questions.ScriptedIO([])) == 2
    captured = capsys.readouterr()
    assert "Call 2:" in captured.out and "after 2 tries" in captured.err and "step-by-step" in captured.err


def test_parse_without_a_key(loaded, capsys):
    assert parse_request(R, environ={}, io=questions.ScriptedIO([])) == 2
    assert "step-by-step" in capsys.readouterr().err


def test_parse_option(loaded, monkeypatch, capsys):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(["--parse", "a baconator", "--session-chain", "wendys"]) == 2
    assert "No LLM API key is set" in capsys.readouterr().err
