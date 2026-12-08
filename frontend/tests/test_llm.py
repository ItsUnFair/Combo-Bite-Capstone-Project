"""Task 2.2 tests: the LLM clients (Groq first, Claude as the backup). A fake
network stands in for the internet, so these never need an API key."""

import json
import os

import pytest

from combobite import llm
from combobite.cli import check_llm, main

KEY = "sk-ant-test-key-do-not-print"
GROQ_KEY = "gsk_test-key-do-not-print"


class FakeTransport:
    """Answers each POST from a list of (status, body) pairs or exceptions, and
    remembers what was sent."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.sent = []

    def __call__(self, url, headers, body, timeout):
        self.sent.append({"url": url, "headers": dict(headers), "body": json.loads(body), "timeout": timeout})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, data = answer
        return status, json.dumps(data).encode("utf-8") if not isinstance(data, bytes) else data


class Network:
    """Sends Groq requests to one FakeTransport and Claude requests to another."""

    def __init__(self, groq=None, claude=None):
        self.groq = groq or FakeTransport()
        self.claude = claude or FakeTransport()
        self.order = []

    def __call__(self, url, headers, body, timeout):
        if "groq.com" in url:
            self.order.append("Groq")
            return self.groq(url, headers, body, timeout)
        self.order.append("Claude")
        return self.claude(url, headers, body, timeout)


class FakeClock:
    """Time that moves only when told to."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def ok(text="ready", model="claude-haiku-5-5"):
    return 200, {"model": model, "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                 "usage": {"input_tokens": 12, "output_tokens": 3}}


def groq_ok(text="ready", model="openai/gpt-oss-120b"):
    return 200, {"id": "chatcmpl-1", "object": "chat.completion", "model": model,
                 "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                              "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 20, "completion_tokens": 2, "total_tokens": 22}}


def error(status, kind, message):
    return status, {"type": "error", "error": {"type": kind, "message": message}, "request_id": "req_1"}


def groq_error(status, message, kind="invalid_request_error"):
    return status, {"error": {"message": message, "type": kind}}


def client(transport, **options):
    return llm.AnthropicClient(KEY, transport=transport, **options)


def groq(transport, **options):
    return llm.GroqClient(GROQ_KEY, transport=transport, **options)


USER = [{"role": "user", "content": "two Big Macs under $12"}]
BOTH_KEYS = {"GROQ_API_KEY": GROQ_KEY, "ANTHROPIC_API_KEY": KEY}


# ------------------------------------------------------------------ Groq ---

def test_groq_sends_the_openai_style_request_and_reads_the_reply():
    transport = FakeTransport(groq_ok('{"chain": "mcdonalds"}'))
    reply = groq(transport).complete("You turn requests into targets.", USER, max_tokens=300)

    assert reply.text == '{"chain": "mcdonalds"}'
    assert (reply.service, reply.model) == ("Groq", "openai/gpt-oss-120b")
    assert (reply.input_tokens, reply.output_tokens, reply.stop_reason) == (20, 2, "stop")
    sent = transport.sent[0]
    assert sent["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert sent["headers"]["authorization"] == f"Bearer {GROQ_KEY}"
    assert sent["headers"]["content-type"] == "application/json"
    assert sent["body"] == {
        "model": "openai/gpt-oss-120b",
        "messages": [{"role": "system", "content": "You turn requests into targets."}] + USER,
        "max_completion_tokens": 300 + llm.REASONING_ALLOWANCE_TOKENS,
        "temperature": 0,
        "reasoning_effort": "low",
        "include_reasoning": False,
    }
    assert sent["timeout"] == pytest.approx(10.0)


def test_reasoning_settings_only_for_models_that_reason():
    transport = FakeTransport(groq_ok(model="qwen/qwen3.8-27b"))
    groq(transport, model="qwen/qwen3.8-27b").complete("s", USER, max_tokens=300)
    body = transport.sent[0]["body"]
    assert body["max_completion_tokens"] == 300
    assert "reasoning_effort" not in body and "include_reasoning" not in body


def test_groq_default_is_not_a_retired_model():
    # Groq shut down llama-3.3-70b-versatile and llama-3.1-8b-instant on 2026-08-16.
    assert llm.GROQ_DEFAULT_MODEL == "openai/gpt-oss-120b"
    assert not llm.GROQ_DEFAULT_MODEL.startswith("llama-3")


def test_groq_gets_a_user_agent_so_cloudflare_doesnt_block_it():
    # Cloudflare in front of Groq blocks Python's default "Python-urllib" agent.
    transport = FakeTransport(groq_ok())
    groq(transport).complete("s", USER)
    agent = transport.sent[0]["headers"]["user-agent"]
    assert agent.startswith("ComboBite/") and "Python-urllib" not in agent


@pytest.mark.parametrize(
    "answer, reason, words",
    [
        (groq_error(401, "Invalid API Key", "invalid_api_key"), llm.BAD_KEY, "GROQ_API_KEY"),
        (groq_error(404, "The model `nope` does not exist"), llm.REFUSED, "COMBOBITE_GROQ_MODEL"),
        (groq_error(404, "The model `nope` does not exist"), llm.REFUSED, "docs/deprecations"),
        (groq_error(429, "Rate limit reached for model", "tokens"), llm.BUSY, "free-plan"),
        (groq_error(400, "messages: bad"), llm.REFUSED, "messages: bad"),
        (groq_error(413, "Request too large"), llm.REFUSED, "too large"),
        (groq_error(503, "Service Unavailable"), llm.BUSY, "overloaded"),
        (groq_error(498, "Flex tier at capacity"), llm.BUSY, "overloaded"),
        ((403, b"error code: 1010"), llm.REFUSED, "error code: 1010"),
        ((200, {"choices": []}), llm.BAD_REPLY, "couldn't be read"),
        ((200, b"<html>"), llm.BAD_REPLY, "couldn't be read"),
    ],
)
def test_groq_errors_become_plain_reasons(answer, reason, words):
    with pytest.raises(llm.LLMUnavailable) as problem:
        groq(FakeTransport(answer, answer)).complete("s", USER)
    assert problem.value.reason == reason
    assert words in str(problem.value)
    assert "Groq" in str(problem.value)


def test_groq_blocked_network_is_explained():
    with pytest.raises(llm.LLMUnavailable) as problem:
        groq(FakeTransport(groq_error(403, "Access denied. Please check your network settings."))).complete("s", USER)
    assert "blocking this network" in str(problem.value)


def test_groq_free_limit_is_tried_once_more_then_gives_up():
    limit = groq_error(429, "Rate limit reached", "tokens")
    transport = FakeTransport(limit, groq_ok("second try"))
    assert groq(transport).complete("s", USER).text == "second try"
    with pytest.raises(llm.LLMUnavailable) as problem:
        groq(FakeTransport(limit, limit)).complete("s", USER)
    assert problem.value.reason == llm.BUSY


def test_groq_empty_content_is_an_empty_answer():
    answer = groq_ok()
    answer[1]["choices"][0]["message"]["content"] = None
    assert groq(FakeTransport(answer)).complete("s", USER).text == ""


def test_groq_model_from_the_environment():
    c = llm.client_from_env({"GROQ_API_KEY": GROQ_KEY, "COMBOBITE_GROQ_MODEL": "openai/gpt-oss-20b"})
    assert isinstance(c, llm.GroqClient) and c.model == "openai/gpt-oss-20b"
    assert llm.client_from_env({"GROQ_API_KEY": GROQ_KEY}).model == llm.GROQ_DEFAULT_MODEL


# ------------------------------------------------------------- Claude -----

def test_sends_the_documented_request_and_reads_the_reply():
    transport = FakeTransport(ok('{"chain": "mcdonalds"}'))
    reply = client(transport).complete("You turn requests into targets.", USER, max_tokens=300)

    assert reply.text == '{"chain": "mcdonalds"}'
    assert reply.service == "Claude"
    assert (reply.input_tokens, reply.output_tokens, reply.stop_reason) == (12, 3, "end_turn")
    sent = transport.sent[0]
    assert sent["url"] == "https://api.anthropic.com/v1/messages"
    assert sent["headers"]["x-api-key"] == KEY
    assert sent["headers"]["anthropic-version"] == "2023-06-01"
    assert sent["headers"]["content-type"] == "application/json"
    assert sent["headers"]["user-agent"].startswith("ComboBite/")
    assert "anthropic-workspace-id" not in sent["headers"]
    assert sent["body"] == {"model": "claude-haiku-5-5", "max_tokens": 300,
                            "system": "You turn requests into targets.", "messages": USER}


def test_the_whole_call_gets_ten_seconds():
    transport = FakeTransport(ok())
    client(transport).complete("s", USER)
    assert transport.sent[0]["timeout"] == pytest.approx(10.0)


def test_text_from_several_blocks_is_joined():
    transport = FakeTransport((200, {"content": [{"type": "text", "text": "ab"}, {"type": "text", "text": "cd"}]}))
    assert client(transport).complete("s", USER).text == "abcd"


def test_workspace_header_only_when_set():
    transport = FakeTransport(ok())
    client(transport, workspace="wrkspc_1").complete("s", USER)
    assert transport.sent[0]["headers"]["anthropic-workspace-id"] == "wrkspc_1"


@pytest.mark.parametrize(
    "answer, reason, words",
    [
        (error(401, "authentication_error", "invalid x-api-key"), llm.BAD_KEY, "ANTHROPIC_API_KEY"),
        (error(402, "billing_error", "Your credit balance is too low"), llm.NO_CREDIT, "credit balance is too low"),
        (error(403, "permission_error", "not allowed"), llm.REFUSED, "isn't allowed"),
        (error(404, "not_found_error", "model: nope"), llm.REFUSED, "COMBOBITE_CLAUDE_MODEL"),
        (error(400, "invalid_request_error", "max_tokens too large"), llm.REFUSED, "max_tokens too large"),
        (error(504, "timeout_error", "timed out"), llm.TIMEOUT, "too long"),
        ((418, b"teapot"), llm.BAD_REPLY, "HTTP 418"),
        ((200, b"not json"), llm.BAD_REPLY, "couldn't be read"),
        ((200, {"content": "wrong shape"}), llm.BAD_REPLY, "couldn't be read"),
    ],
)
def test_errors_become_plain_reasons(answer, reason, words):
    with pytest.raises(llm.LLMUnavailable) as problem:
        client(FakeTransport(answer)).complete("s", USER)
    assert problem.value.reason == reason
    assert words in str(problem.value)


def test_no_internet_and_no_reply_in_time():
    with pytest.raises(llm.LLMUnavailable) as problem:
        client(FakeTransport(OSError("Name or service not known"))).complete("s", USER)
    assert problem.value.reason == llm.OFFLINE and "internet" in str(problem.value)

    with pytest.raises(llm.LLMUnavailable) as problem:
        client(FakeTransport(TimeoutError("timed out"))).complete("s", USER)
    assert problem.value.reason == llm.TIMEOUT and "10 seconds" in str(problem.value)


def test_busy_service_is_tried_once_more_when_there_is_time():
    transport = FakeTransport(error(529, "overloaded_error", "Overloaded"), ok("second try"))
    assert client(transport).complete("s", USER).text == "second try"
    assert len(transport.sent) == 2


def test_busy_twice_gives_up():
    transport = FakeTransport(error(529, "overloaded_error", "Overloaded"), error(529, "overloaded_error", "Overloaded"))
    with pytest.raises(llm.LLMUnavailable) as problem:
        client(transport).complete("s", USER)
    assert problem.value.reason == llm.BUSY and len(transport.sent) == 2


def test_no_second_try_without_three_seconds_left():
    clock = FakeClock()

    def slow_busy(url, headers, body, timeout):
        clock.now += 8.0  # the first answer took 8 of the 10 seconds
        return 529, b'{"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}'

    with pytest.raises(llm.LLMUnavailable) as problem:
        llm.AnthropicClient(KEY, transport=slow_busy, clock=clock).complete("s", USER)
    assert problem.value.reason == llm.BUSY


def test_rate_limit_is_busy():
    transport = FakeTransport(error(429, "rate_limit_error", "slow down"), error(429, "rate_limit_error", "slow down"))
    with pytest.raises(llm.LLMUnavailable) as problem:
        client(transport).complete("s", USER)
    assert problem.value.reason == llm.BUSY and "slow down" in str(problem.value)


def test_claude_settings_come_from_the_environment():
    c = llm.client_from_env({"ANTHROPIC_API_KEY": " sk-ant-x ", "COMBOBITE_CLAUDE_MODEL": "claude-sonnet-5-5",
                             "ANTHROPIC_WORKSPACE_ID": "wrkspc_2"})
    assert isinstance(c, llm.AnthropicClient) and c.model == "claude-sonnet-5-5"
    assert llm.client_from_env({"ANTHROPIC_API_KEY": "sk-ant-x"}).model == llm.DEFAULT_MODEL


# -------------------------------------------------- Groq, then Claude ------

def test_both_keys_give_groq_first_and_claude_second():
    c = llm.client_from_env(BOTH_KEYS)
    assert isinstance(c, llm.FallbackClient)
    assert [type(x) for x in c.clients] == [llm.GroqClient, llm.AnthropicClient]
    assert c.model == llm.GROQ_DEFAULT_MODEL


def test_groq_answers_and_claude_is_never_called():
    network = Network(groq=FakeTransport(groq_ok("from groq")))
    reply = llm.client_from_env(BOTH_KEYS, transport=network).complete("s", USER)
    assert (reply.text, reply.service) == ("from groq", "Groq")
    assert network.order == ["Groq"]


@pytest.mark.parametrize(
    "groq_answer",
    [
        groq_error(429, "Rate limit reached for requests per day"),   # free daily limit used up
        groq_error(401, "Invalid API Key"),                          # key deleted
        (403, b"error code: 1010"),                                    # blocked network
        OSError("Name or service not known"),                          # Groq unreachable
        TimeoutError("timed out"),                                     # too slow
        (200, b"garbled"),                                             # unreadable answer
    ],
)
def test_claude_answers_when_groq_cant(groq_answer):
    network = Network(groq=FakeTransport(groq_answer, groq_answer), claude=FakeTransport(ok("from claude")))
    c = llm.client_from_env(BOTH_KEYS, transport=network)
    reply = c.complete("s", USER)
    assert (reply.text, reply.service) == ("from claude", "Claude")
    assert network.order[0] == "Groq" and network.order[-1] == "Claude"
    assert [name for name, _ in c.problems] == ["Groq"]
    # Claude gets the same instructions and conversation Groq got.
    assert network.claude.sent[0]["body"]["system"] == "s"
    assert network.claude.sent[0]["body"]["messages"] == USER


def test_both_failing_gives_every_reason():
    network = Network(groq=FakeTransport(groq_error(401, "Invalid API Key")),
                      claude=FakeTransport(error(402, "billing_error", "Your credit balance is too low")))
    with pytest.raises(llm.LLMUnavailable) as problem:
        llm.client_from_env(BOTH_KEYS, transport=network).complete("s", USER)
    text = str(problem.value)
    assert problem.value.reason == llm.BAD_KEY  # Groq's reason comes first
    assert "Groq: Groq didn't accept the API key" in text and "Claude: " in text and "credit balance" in text
    assert GROQ_KEY not in text and KEY not in text


def test_groq_leaves_claude_time_inside_the_ten_seconds():
    network = Network(groq=FakeTransport(groq_ok()))
    llm.client_from_env(BOTH_KEYS, transport=network).complete("s", USER)
    assert network.groq.sent[0]["timeout"] == pytest.approx(10.0 - llm.BACKUP_RESERVE_SECONDS)


def test_claude_gets_only_what_is_left_of_the_ten_seconds():
    clock = FakeClock()

    def slow_groq(url, headers, body, timeout):
        clock.now += timeout  # Groq uses its whole share and never answers
        raise TimeoutError("timed out")

    claude = FakeTransport(ok("in time"))

    def network(url, headers, body, timeout):
        return slow_groq(url, headers, body, timeout) if "groq.com" in url else claude(url, headers, body, timeout)

    start = clock.now
    reply = llm.client_from_env(BOTH_KEYS, transport=network, clock=clock).complete("s", USER)
    assert reply.service == "Claude"
    assert claude.sent[0]["timeout"] == pytest.approx(llm.BACKUP_RESERVE_SECONDS)
    assert clock.now - start + claude.sent[0]["timeout"] == pytest.approx(llm.TIME_LIMIT_SECONDS)


def test_fallback_works_with_any_clients():
    first = llm.ScriptedClient([llm.LLMUnavailable(llm.BUSY, "busy")], model="a")
    second = llm.ScriptedClient(["answer"], model="b")
    reply = llm.FallbackClient([first, second]).complete("s", USER)
    assert reply.text == "answer"
    assert first.calls[0]["time_limit"] == pytest.approx(10.0 - llm.BACKUP_RESERVE_SECONDS)
    with pytest.raises(ValueError):
        llm.FallbackClient([])


# ------------------------------------------------------------- the keys ---

def test_missing_keys_say_how_to_get_a_free_one():
    with pytest.raises(llm.LLMUnavailable) as problem:
        llm.client_from_env({})
    text = str(problem.value)
    assert problem.value.reason == llm.NO_KEY
    assert "GROQ_API_KEY" in text and "console.groq.com" in text and "setx" in text
    assert "ANTHROPIC_API_KEY" in text
    assert llm.clients_from_env({"GROQ_API_KEY": "  "}) == []
    with pytest.raises(llm.LLMUnavailable):
        llm.AnthropicClient("")
    with pytest.raises(llm.LLMUnavailable) as problem:
        llm.GroqClient("")
    assert "GROQ_API_KEY" in str(problem.value)


def test_the_keys_never_appear_in_messages_or_repr():
    assert KEY not in repr(client(FakeTransport()))
    assert GROQ_KEY not in repr(groq(FakeTransport()))
    assert KEY not in repr(llm.client_from_env(BOTH_KEYS)) and GROQ_KEY not in repr(llm.client_from_env(BOTH_KEYS))
    for answer in [error(401, "authentication_error", "bad"), OSError("offline"), TimeoutError(), (500, b"")]:
        for make, key in [(client, KEY), (groq, GROQ_KEY)]:
            with pytest.raises(llm.LLMUnavailable) as problem:
                make(FakeTransport(answer, answer)).complete("s", USER)
            assert key not in str(problem.value) and key not in repr(problem.value)


# ------------------------------------------------------ messages, scripts --

def test_messages_must_alternate_starting_with_the_customer():
    for c in (client(FakeTransport(ok())), groq(FakeTransport(groq_ok())), llm.client_from_env(BOTH_KEYS)):
        with pytest.raises(ValueError):
            c.complete("s", [])
        with pytest.raises(ValueError):
            c.complete("s", [{"role": "assistant", "content": "hi"}])
        with pytest.raises(ValueError):
            c.complete("s", [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}])


def test_a_retry_conversation_can_be_sent():
    # Task 2.4 will send the first reply back with what was wrong with it.
    convo = USER + [{"role": "assistant", "content": "not json"},
                    {"role": "user", "content": "That wasn't valid JSON. Reply with JSON only."}]
    transport = FakeTransport(ok("fixed"))
    assert client(transport).complete("s", convo).text == "fixed"
    assert transport.sent[0]["body"]["messages"] == convo
    transport = FakeTransport(groq_ok("fixed"))
    assert groq(transport).complete("s", convo).text == "fixed"
    assert transport.sent[0]["body"]["messages"][1:] == convo


def test_scripted_client_for_tests():
    scripted = llm.ScriptedClient(["first", llm.LLMUnavailable(llm.OFFLINE, "no internet")])
    assert scripted.complete("rules", USER).text == "first"
    with pytest.raises(llm.LLMUnavailable):
        scripted.complete("rules", USER)
    assert scripted.calls[0]["system"] == "rules" and scripted.calls[0]["messages"] == USER


# --------------------------------------------------------- --check-llm ----

def test_check_llm_with_both_services(capsys):
    network = Network(groq=FakeTransport(groq_ok()), claude=FakeTransport(ok()))
    assert check_llm(environ=BOTH_KEYS, transport=network) == 0
    out = capsys.readouterr().out
    assert "Groq (main): openai/gpt-oss-120b answered in" in out
    assert "Claude (backup): claude-haiku-5-5 answered in" in out
    assert "tries Groq first and uses Claude if Groq can't answer" in out
    # Each service is checked on its own, and the check sends nothing about menus or customers.
    assert network.order == ["Groq", "Claude"]
    for sent in network.groq.sent + network.claude.sent:
        assert "Big Mac" not in json.dumps(sent["body"])
    assert network.groq.sent[0]["body"]["max_completion_tokens"] == 5 + llm.REASONING_ALLOWANCE_TOKENS
    assert network.claude.sent[0]["body"]["max_tokens"] == 5


def test_check_llm_with_groq_only(capsys):
    assert check_llm(environ={"GROQ_API_KEY": GROQ_KEY}, transport=FakeTransport(groq_ok())) == 0
    out = capsys.readouterr().out
    assert "Groq (main):" in out and "Claude: not set up (optional backup" in out


def test_check_llm_with_claude_only(capsys):
    assert check_llm(environ={"ANTHROPIC_API_KEY": KEY}, transport=FakeTransport(ok())) == 0
    out = capsys.readouterr().out
    assert "Claude (main): claude-haiku-5-5 answered in" in out
    assert "Groq: not set up. It's free" in out


def test_check_llm_when_groq_fails_but_claude_works(capsys):
    network = Network(groq=FakeTransport(groq_error(401, "Invalid API Key"), groq_error(401, "Invalid API Key")),
                      claude=FakeTransport(ok()))
    assert check_llm(environ=BOTH_KEYS, transport=network) == 0
    out = capsys.readouterr().out
    assert "Groq (main, openai/gpt-oss-120b): can't be used. Groq didn't accept the API key" in out
    assert "Claude (backup): claude-haiku-5-5 answered in" in out


def test_check_llm_when_nothing_works(capsys):
    network = Network(groq=FakeTransport(OSError("offline")), claude=FakeTransport(OSError("offline")))
    assert check_llm(environ=BOTH_KEYS, transport=network) == 2
    captured = capsys.readouterr()
    assert captured.out.count("can't be used") == 2
    assert "step-by-step" in captured.err


def test_check_llm_without_a_key(capsys):
    assert check_llm(environ={}) == 2
    err = capsys.readouterr().err
    assert "No LLM API key is set" in err and "step-by-step" in err


def test_check_llm_option_is_wired_up(monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert main(["--check-llm"]) == 2
    assert "No LLM API key is set" in capsys.readouterr().err


# --------------------------------------------------- a real call (optional) --

LIVE = os.environ.get("COMBOBITE_LIVE_LLM")


@pytest.mark.skipif(not (LIVE and os.environ.get("GROQ_API_KEY")),
                    reason="set GROQ_API_KEY and COMBOBITE_LIVE_LLM=1 to call Groq for real")
def test_live_groq():
    reply = llm.check_connection(llm.clients_from_env({"GROQ_API_KEY": os.environ["GROQ_API_KEY"]})[0])
    assert reply.service == "Groq" and reply.text.strip()


@pytest.mark.skipif(not (LIVE and os.environ.get("ANTHROPIC_API_KEY")),
                    reason="set ANTHROPIC_API_KEY and COMBOBITE_LIVE_LLM=1 to call Claude for real")
def test_live_claude():
    reply = llm.check_connection(llm.clients_from_env({"ANTHROPIC_API_KEY": os.environ["ANTHROPIC_API_KEY"]})[0])
    assert reply.service == "Claude" and reply.text.strip()
