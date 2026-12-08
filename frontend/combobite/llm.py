"""Talking to the LLM (task 2.2, use case 2).

ComboBite uses an LLM for one job: turning a request in plain English into a
target. This module only sends text and gets text back; writing the
instructions (task 2.3) and checking the reply (task 2.4) happen elsewhere.

What the rules in use case 2 mean here:

- It sends only what it's given: the request text and menu names. Never
  prices, never anything about the customer, and never the API key in
  anything printed or raised.
- The whole call has 10 seconds, counting the backup. With no reply by then,
  or no internet, or missing or wrong keys, it raises LLMUnavailable with a
  message a person can act on, and ComboBite switches to step-by-step
  questions (task 2.6). Everything else keeps working: menus and the
  optimizer are local.
- It uses only Python's standard library, like the price refresh.

Two services are supported, each with its own key in an environment variable:

1. Groq (GROQ_API_KEY): the main one. Its free plan needs no credit card;
   past the free limits it answers "too many requests" instead of charging.
2. Claude (ANTHROPIC_API_KEY): the backup. Used when Groq isn't set up or
   can't answer (limit reached, down, blocked, too slow).

With both keys set, client_from_env returns a FallbackClient that tries Groq
first and Claude second. With one key, it returns just that client. Tests use
ScriptedClient and a fake network, so they never need a key or the internet.
See docs/llm.md.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Mapping, Protocol

# Groq: OpenAI-compatible chat completions.
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_KEY_ENV_VAR = "GROQ_API_KEY"
GROQ_MODEL_ENV_VAR = "COMBOBITE_GROQ_MODEL"
GROQ_DEFAULT_MODEL = "openai/gpt-oss-120b"  # Groq's replacement for the Llama models it retired on 2026-08-16
GROQ_DEPRECATIONS_URL = "console.groq.com/docs/deprecations"
# GPT-OSS models think before answering, and that hidden reasoning uses tokens
# too. ComboBite asks for low effort, leaves the reasoning out of the reply, and
# adds this many tokens of room for it on top of the answer's max_tokens.
REASONING_ALLOWANCE_TOKENS = 512

# Claude: Anthropic's Messages API.
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
KEY_ENV_VAR = "ANTHROPIC_API_KEY"
MODEL_ENV_VAR = "COMBOBITE_CLAUDE_MODEL"
WORKSPACE_ENV_VAR = "ANTHROPIC_WORKSPACE_ID"  # only needed for keys not tied to one workspace
DEFAULT_MODEL = "claude-haiku-5-5"

# Groq sits behind Cloudflare, which blocks Python's default "Python-urllib"
# user agent (HTTP 403, error 1010). Saying who we are avoids that.
USER_AGENT = "ComboBite/0.1 (Lewis University capstone; Python urllib)"

TIME_LIMIT_SECONDS = 10.0  # use case 2: no reply within 10 seconds counts as unreachable
BACKUP_RESERVE_SECONDS = 4.0  # with a backup, the main service leaves it this much of the 10 seconds
DEFAULT_MAX_TOKENS = 512  # a target is short; this keeps each request small

# Why the LLM couldn't be used. ComboBite falls back to step-by-step questions
# for all of them; the message says what to fix.
NO_KEY = "no_key"            # no API key is set
BAD_KEY = "bad_key"          # the key was rejected
NO_CREDIT = "no_credit"      # billing problem or spend limit
REFUSED = "refused"          # the request was refused (wrong model name, permissions, blocked network)
OFFLINE = "offline"          # couldn't reach the service
TIMEOUT = "timeout"          # no reply within the time limit
BUSY = "busy"                # rate limited, overloaded, or a server error
BAD_REPLY = "bad_reply"      # an answer that couldn't be read


class LLMUnavailable(Exception):
    """The LLM can't be used right now. `reason` is one of the constants above;
    the message says what happened and what to do, and never contains the key."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class LLMReply:
    text: str
    model: str
    seconds: float
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str | None = None
    service: str = ""  # "Groq", "Claude" or "scripted": who answered


class LLMClient(Protocol):
    """Anything that can answer: the real clients or ScriptedClient in tests."""

    model: str

    def complete(
        self,
        system: str,
        messages: list[dict],
        max_tokens: int = DEFAULT_MAX_TOKENS,
        time_limit: float | None = None,
    ) -> LLMReply:
        """`messages` alternate {"role": "user" | "assistant", "content": text},
        starting with "user". `time_limit` overrides the client's own limit (the
        fallback uses it to share the 10 seconds). Raises LLMUnavailable."""
        ...


# ------------------------------------------------------------- transport ---

# Sends one HTTPS POST: (url, headers, body, timeout seconds) -> (status, body).
# Raises TimeoutError when there's no answer in time and OSError when the
# server can't be reached. Swapped out in tests.
Transport = Callable[[str, Mapping[str, str], bytes, float], "tuple[int, bytes]"]


def urllib_transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:  # an answer, just not a good one
        return error.code, error.read()
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise TimeoutError(str(error.reason)) from None
        raise OSError(str(error.reason)) from None


# --------------------------------------------------------------- clients ---


@dataclass(frozen=True)
class _Service:
    """What the messages need to know about a service."""

    name: str
    key_env: str
    model_env: str
    signup: str


GROQ = _Service("Groq", GROQ_KEY_ENV_VAR, GROQ_MODEL_ENV_VAR, "console.groq.com")
CLAUDE = _Service("Claude", KEY_ENV_VAR, MODEL_ENV_VAR, "console.anthropic.com")


class _HttpClient:
    """The parts both real clients share: the key check, the time limit, one
    more try when the service is busy, and turning failures into LLMUnavailable."""

    service: _Service
    url: str

    def __init__(
        self,
        api_key: str,
        model: str,
        time_limit: float = TIME_LIMIT_SECONDS,
        transport: Transport = urllib_transport,
        clock: Callable[[], float] = time.monotonic,
    ):
        if not api_key:
            raise LLMUnavailable(NO_KEY, _no_key_message(self.service))
        self._api_key = api_key
        self.model = model
        self.time_limit = time_limit
        self._transport = transport
        self._clock = clock

    @property
    def name(self) -> str:
        return self.service.name

    def __repr__(self) -> str:  # never show the key
        return f"{type(self).__name__}(model={self.model!r}, time_limit={self.time_limit})"

    def _headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _body(self, system: str, messages: list[dict], max_tokens: int) -> dict:
        raise NotImplementedError

    def _read_reply(self, raw: bytes, seconds: float) -> LLMReply:
        raise NotImplementedError

    def complete(
        self,
        system: str,
        messages: list[dict],
        max_tokens: int = DEFAULT_MAX_TOKENS,
        time_limit: float | None = None,
    ) -> LLMReply:
        _check_messages(messages)
        limit = self.time_limit if time_limit is None else time_limit
        body = json.dumps(self._body(system, messages, max_tokens)).encode("utf-8")
        headers = self._headers()

        start = self._clock()
        deadline = start + limit
        tries = 0
        while True:
            tries += 1
            left = deadline - self._clock()
            if left <= 0:
                raise LLMUnavailable(TIMEOUT, _timeout_message(self.name, limit))
            try:
                status, raw = self._transport(self.url, headers, body, left)
            except TimeoutError:
                raise LLMUnavailable(TIMEOUT, _timeout_message(self.name, limit)) from None
            except OSError as error:
                raise LLMUnavailable(
                    OFFLINE,
                    f"Couldn't reach {self.name} ({error}). Check the internet connection.",
                ) from None
            if status == 200:
                return self._read_reply(raw, self._clock() - start)
            problem = _problem(self.service, status, raw, self.model)
            # A busy or overloaded service often answers a moment later: try
            # once more if there's time left (at least 3 seconds).
            if problem.reason == BUSY and tries == 1 and deadline - self._clock() >= 3.0:
                continue
            raise problem


class GroqClient(_HttpClient):
    """Groq's OpenAI-compatible chat completions API (the free main service)."""

    service = GROQ
    url = GROQ_API_URL

    def __init__(self, api_key: str, model: str = GROQ_DEFAULT_MODEL, **options):
        super().__init__(api_key, model, **options)

    def _headers(self) -> dict[str, str]:
        return {
            "authorization": f"Bearer {self._api_key}",
            "content-type": "application/json",
            "user-agent": USER_AGENT,
        }

    @property
    def reasons_first(self) -> bool:
        """GPT-OSS models reason before they answer."""
        return self.model.startswith("openai/gpt-oss")

    def _body(self, system: str, messages: list[dict], max_tokens: int) -> dict:
        # The OpenAI format puts the instructions in a "system" message first.
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}] + [dict(m) for m in messages],
            "max_completion_tokens": max_tokens,
            "temperature": 0,  # the same request should give the same target
        }
        if self.reasons_first:
            body["max_completion_tokens"] = max_tokens + REASONING_ALLOWANCE_TOKENS
            body["reasoning_effort"] = "low"  # turning words into a target needs little thinking, and it's faster
            body["include_reasoning"] = False  # only the answer comes back
        return body

    def _read_reply(self, raw: bytes, seconds: float) -> LLMReply:
        try:
            data = json.loads(raw.decode("utf-8"))
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
            if not isinstance(text, str):
                raise TypeError("content isn't text")
            usage = data.get("usage") or {}
            return LLMReply(
                text=text,
                model=data.get("model", self.model),
                seconds=seconds,
                input_tokens=int(usage.get("prompt_tokens", 0)),
                output_tokens=int(usage.get("completion_tokens", 0)),
                stop_reason=choice.get("finish_reason"),
                service=self.name,
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMUnavailable(BAD_REPLY, f"{self.name}'s answer couldn't be read.") from None


class AnthropicClient(_HttpClient):
    """Claude through Anthropic's Messages API (the backup service)."""

    service = CLAUDE
    url = API_URL

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, workspace: str | None = None, **options):
        super().__init__(api_key, model, **options)
        self._workspace = workspace

    def _headers(self) -> dict[str, str]:
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
            "user-agent": USER_AGENT,
        }
        if self._workspace:
            headers["anthropic-workspace-id"] = self._workspace
        return headers

    def _body(self, system: str, messages: list[dict], max_tokens: int) -> dict:
        return {"model": self.model, "max_tokens": max_tokens, "system": system, "messages": messages}

    def _read_reply(self, raw: bytes, seconds: float) -> LLMReply:
        try:
            data = json.loads(raw.decode("utf-8"))
            text = "".join(block.get("text", "") for block in data["content"] if block.get("type") == "text")
            usage = data.get("usage", {})
            return LLMReply(
                text=text,
                model=data.get("model", self.model),
                seconds=seconds,
                input_tokens=int(usage.get("input_tokens", 0)),
                output_tokens=int(usage.get("output_tokens", 0)),
                stop_reason=data.get("stop_reason"),
                service=self.name,
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            raise LLMUnavailable(BAD_REPLY, f"{self.name}'s answer couldn't be read.") from None


class FallbackClient:
    """Tries each client in order (Groq, then Claude) and returns the first
    answer. All of them share one time limit: every client but the last stops
    early enough to leave the next one BACKUP_RESERVE_SECONDS. If none answers,
    raises LLMUnavailable with every service's reason. `problems` keeps what
    went wrong with the services skipped on the last call."""

    def __init__(
        self,
        clients: list,
        time_limit: float = TIME_LIMIT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        reserve: float = BACKUP_RESERVE_SECONDS,
    ):
        if not clients:
            raise ValueError("FallbackClient needs at least one client")
        self.clients = list(clients)
        self.time_limit = time_limit
        self._clock = clock
        self._reserve = reserve
        self.problems: list[tuple[str, LLMUnavailable]] = []

    @property
    def model(self) -> str:
        return self.clients[0].model

    def __repr__(self) -> str:
        return f"FallbackClient({', '.join(repr(c) for c in self.clients)})"

    def complete(
        self,
        system: str,
        messages: list[dict],
        max_tokens: int = DEFAULT_MAX_TOKENS,
        time_limit: float | None = None,
    ) -> LLMReply:
        _check_messages(messages)
        limit = self.time_limit if time_limit is None else time_limit
        deadline = self._clock() + limit
        self.problems = []
        for i, client in enumerate(self.clients):
            left = deadline - self._clock()
            last = i == len(self.clients) - 1
            share = left if last else min(left - self._reserve, getattr(client, "time_limit", left))
            if share <= 0:
                problem = LLMUnavailable(TIMEOUT, _timeout_message(_name(client), max(share, 0.0)))
            else:
                try:
                    return client.complete(system, messages, max_tokens, time_limit=share)
                except LLMUnavailable as error:
                    problem = error
            self.problems.append((_name(client), problem))
        raise LLMUnavailable(
            self.problems[0][1].reason,
            " ".join(f"{name}: {problem}" for name, problem in self.problems),
        )


@dataclass
class ScriptedClient:
    """Answers with prepared replies, in order, without any network. Used by tests
    (and the parser's own tests in tasks 2.4 and 9.2). An Exception in the list is
    raised instead of answering. Every call is kept in `calls`."""

    replies: list
    model: str = "scripted"
    calls: list = field(default_factory=list)

    def complete(
        self,
        system: str,
        messages: list[dict],
        max_tokens: int = DEFAULT_MAX_TOKENS,
        time_limit: float | None = None,
    ) -> LLMReply:
        _check_messages(messages)
        self.calls.append({"system": system, "messages": [dict(m) for m in messages], "max_tokens": max_tokens,
                           "time_limit": time_limit})
        if not self.replies:
            raise AssertionError("ScriptedClient ran out of replies")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return LLMReply(text=reply, model=self.model, seconds=0.0, service="scripted")


# --------------------------------------------------- from the environment ---


def clients_from_env(environ: Mapping[str, str] = os.environ, **options) -> list:
    """Every service that has a key set, in the order they're tried: Groq, then
    Claude. Empty when neither key is set. `options` (transport, clock,
    time_limit) go to each client."""
    clients = []
    groq_key = environ.get(GROQ_KEY_ENV_VAR, "").strip()
    if groq_key:
        clients.append(GroqClient(groq_key, model=environ.get(GROQ_MODEL_ENV_VAR, "").strip() or GROQ_DEFAULT_MODEL,
                                  **options))
    claude_key = environ.get(KEY_ENV_VAR, "").strip()
    if claude_key:
        clients.append(AnthropicClient(
            claude_key,
            model=environ.get(MODEL_ENV_VAR, "").strip() or DEFAULT_MODEL,
            workspace=environ.get(WORKSPACE_ENV_VAR, "").strip() or None,
            **options,
        ))
    return clients


def client_from_env(environ: Mapping[str, str] = os.environ, **options) -> LLMClient:
    """The client ComboBite uses: Groq with Claude as the backup when both keys
    are set, otherwise whichever one is set. Raises LLMUnavailable (NO_KEY) when
    neither is."""
    clients = clients_from_env(environ, **options)
    if not clients:
        raise LLMUnavailable(NO_KEY, _no_key_message())
    if len(clients) == 1:
        return clients[0]
    fallback_options = {k: v for k, v in options.items() if k in ("time_limit", "clock")}
    return FallbackClient(clients, **fallback_options)


def check_connection(client: LLMClient) -> LLMReply:
    """A tiny request to see that the LLM answers (`combobite --check-llm`). It
    sends no menu or customer data. Raises LLMUnavailable."""
    return client.complete(
        system="You are a connection check. Reply with the single word: ready",
        messages=[{"role": "user", "content": "Are you there?"}],
        max_tokens=5,
    )


# --------------------------------------------------------------- helpers ---


def _name(client) -> str:
    return getattr(client, "name", type(client).__name__)


def _check_messages(messages: list[dict]) -> None:
    if not messages or messages[0].get("role") != "user":
        raise ValueError("messages must start with a user message")
    for i, message in enumerate(messages):
        expected = "user" if i % 2 == 0 else "assistant"
        if message.get("role") != expected or not isinstance(message.get("content"), str):
            raise ValueError(f"message {i} must be {{'role': '{expected}', 'content': text}}")


def _api_message(raw: bytes) -> str:
    """The service's own short explanation from an error reply, if any."""
    try:
        return str(json.loads(raw.decode("utf-8"))["error"]["message"])
    except (ValueError, KeyError, TypeError):
        text = raw.decode("utf-8", "replace").strip()
        # Cloudflare's block page is plain text like "error code: 1010".
        return text if text.startswith("error code") and len(text) < 40 else ""


def _problem(service: _Service, status: int, raw: bytes, model: str) -> LLMUnavailable:
    name = service.name
    detail = _api_message(raw)
    said = f" (the service said: {detail})" if detail else ""
    if status == 401:
        return LLMUnavailable(
            BAD_KEY, f"{name} didn't accept the API key. Check the {service.key_env} environment variable."
        )
    if status == 402:
        return LLMUnavailable(NO_CREDIT, f"The {name} account has a billing problem or no credit left{said}.")
    if status == 403:
        if service is CLAUDE:
            return LLMUnavailable(
                REFUSED, f"The {name} API key isn't allowed to do this{said}. If the key isn't tied to one "
                f"workspace, set {WORKSPACE_ENV_VAR}."
            )
        return LLMUnavailable(
            REFUSED, f"{name} refused the connection{said}. The key may lack permission, or {name} may be "
            "blocking this network (some school, work and cloud networks are)."
        )
    if status == 404:
        retired = f" {name} retires models often; see {GROQ_DEPRECATIONS_URL}." if service is GROQ else ""
        return LLMUnavailable(
            REFUSED, f"The model '{model}' wasn't found on {name}{said}. Set {service.model_env} to a model "
            f"your account can use.{retired}"
        )
    if status == 429:
        return LLMUnavailable(
            BUSY, f"{name} is limiting requests (free-plan or spend limit reached, or too many at once){said}."
        )
    if status in (498, 500, 502, 503, 529):
        return LLMUnavailable(BUSY, f"{name} is overloaded or having a problem right now.")
    if status == 504:
        return LLMUnavailable(TIMEOUT, f"{name} took too long to answer.")
    if status in (400, 413, 422):
        return LLMUnavailable(REFUSED, f"{name} refused the request{said}.")
    return LLMUnavailable(BAD_REPLY, f"{name} answered with HTTP {status}{said}.")


def _no_key_message(service: _Service | None = None) -> str:
    if service is not None:
        return (
            f"No {service.name} API key is set. Put your key in the {service.key_env} environment variable "
            f'(on Windows: setx {service.key_env} "your-key", then open a new terminal). See docs/llm.md.'
        )
    return (
        f"No LLM API key is set. Get a free Groq key at {GROQ.signup} and put it in the {GROQ_KEY_ENV_VAR} "
        f'environment variable (on Windows: setx {GROQ_KEY_ENV_VAR} "your-key", then open a new terminal). '
        f"A Claude key in {KEY_ENV_VAR} works too, as the main service or as Groq's backup. See docs/llm.md."
    )


def _timeout_message(name: str, limit: float) -> str:
    return f"{name} didn't answer within {limit:.3g} seconds."
