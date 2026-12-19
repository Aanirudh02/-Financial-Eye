"""One small interface for the LLM, so the provider can change with an environment variable.

The conversation is kept in provider-neutral turns. A model turn also keeps the provider's raw
content, because some models (Gemini 3) require their own parts, signatures included, to be sent
back unchanged on the next request.

The key stays on the server (LLM_API_KEY in .env). Without one, `client_from_settings` returns None
and the app uses templates; only free-form questions are unavailable.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

import httpx

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)


class LLMUnavailable(Exception):
    """The LLM could not answer: no network, timed out, rate limited, blocked or empty reply."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON schema of an object (OpenAPI subset)


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict
    id: str | None = None


@dataclass(frozen=True)
class UserTurn:
    text: str


@dataclass(frozen=True)
class ModelTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None  # provider content, sent back as is


@dataclass(frozen=True)
class ToolResult:
    call: ToolCall
    content: dict


@dataclass(frozen=True)
class ToolTurn:
    results: list[ToolResult]


Turn = UserTurn | ModelTurn | ToolTurn


class LLMClient(Protocol):
    model: str

    def generate(
        self,
        system: str,
        turns: list[Turn],
        tools: list[ToolSpec] | None = None,
        json_output: bool = False,
    ) -> ModelTurn: ...


# ---------- Gemini ----------

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# An alias Google keeps pointed at its current Flash-Lite model; set LLM_MODEL to pin one.
# The plain Flash alias was much slower (about 55 s for a trivial prompt in December 2026).
GEMINI_DEFAULT_MODEL = "gemini-flash-lite-latest"


RETRY_AFTER_OVERLOAD = 2.0  # seconds before the one retry of a 503


class GeminiClient:
    def __init__(self, api_key: str, model: str = "", timeout: float = 90.0,
                 transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep):  # fmt: skip
        self.model = model or GEMINI_DEFAULT_MODEL
        self._sleep = sleep
        self._client = httpx.Client(
            timeout=timeout, transport=transport, headers={"x-goog-api-key": api_key}
        )

    def generate(
        self,
        system: str,
        turns: list[Turn],
        tools: list[ToolSpec] | None = None,
        json_output: bool = False,
    ) -> ModelTurn:
        config: dict[str, Any] = {"temperature": 0.2}
        if json_output and not tools:  # JSON mode cannot be combined with function calling
            config["responseMimeType"] = "application/json"
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [_gemini_content(turn) for turn in turns],
            "generationConfig": config,
        }
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {"name": t.name, "description": t.description, "parameters": t.parameters}
                        for t in tools
                    ]
                }
            ]
        url = GEMINI_URL.format(model=self.model)
        for attempt in range(2):
            try:
                response = self._client.post(url, json=body)
            except httpx.TimeoutException as error:
                raise LLMUnavailable("the AI service took too long to answer") from error
            except httpx.HTTPError as error:
                reason = type(error).__name__
                raise LLMUnavailable(f"could not reach the AI service ({reason})") from error
            # "overloaded" is common on the free tier and usually passes within seconds
            if response.status_code != 503 or attempt == 1:
                break
            self._sleep(RETRY_AFTER_OVERLOAD)
        if response.status_code == 429:
            raise LLMUnavailable("the AI service's rate limit was reached; try again in a minute")
        if response.status_code >= 400:
            # the body may echo the request, never the key (that is a header); keep it short
            log.warning("Gemini returned %s: %s", response.status_code, response.text[:300])
            raise LLMUnavailable(f"the AI service returned an error ({response.status_code})")
        try:
            data = response.json()
        except ValueError as error:
            raise LLMUnavailable("the AI service sent an unreadable reply") from error
        return _gemini_reply(data)


def _gemini_content(turn: Turn) -> dict:
    if isinstance(turn, UserTurn):
        return {"role": "user", "parts": [{"text": turn.text}]}
    if isinstance(turn, ModelTurn):
        if turn.raw is not None:
            return turn.raw
        parts: list[dict] = [{"text": turn.text}] if turn.text else []
        parts += [{"functionCall": {"name": c.name, "args": c.args}} for c in turn.tool_calls]
        return {"role": "model", "parts": parts}
    parts = []
    for result in turn.results:
        response = {"name": result.call.name, "response": result.content}
        if result.call.id:
            response["id"] = result.call.id
        parts.append({"functionResponse": response})
    return {"role": "user", "parts": parts}


def _gemini_reply(data: dict) -> ModelTurn:
    candidates = data.get("candidates") or []
    content = candidates[0].get("content") if candidates else None
    parts = (content or {}).get("parts") or []
    if not parts:
        reason = (candidates[0].get("finishReason") if candidates else None) or "no answer"
        raise LLMUnavailable(f"the AI service gave no answer ({reason})")
    texts = [p["text"] for p in parts if isinstance(p.get("text"), str) and not p.get("thought")]
    calls = [
        ToolCall(name=p["functionCall"]["name"], args=p["functionCall"].get("args") or {},
                 id=p["functionCall"].get("id"))  # fmt: skip
        for p in parts
        if isinstance(p.get("functionCall"), dict) and p["functionCall"].get("name")
    ]
    if not calls and not "".join(texts).strip():
        raise LLMUnavailable("the AI service gave an empty answer")
    return ModelTurn(text="".join(texts).strip(), tool_calls=calls, raw=content)


# ---------- a scripted client for tests and the offline evaluation ----------

Script = Callable[[str, list[Turn], list[ToolSpec] | None], ModelTurn | str]


class FakeClient:
    """Answers from a script: a list of replies used in order, or a function of the request.

    A reply is a ModelTurn, plain text, or a function of the request giving one of those; an
    exception instance is raised. Every
    request is kept in `calls`, so tests can check what the model was shown.
    """

    def __init__(self, script: list | Script, model: str = "fake-model"):
        self.model = model
        self._script = script
        self.calls: list[dict] = []

    def generate(
        self,
        system: str,
        turns: list[Turn],
        tools: list[ToolSpec] | None = None,
        json_output: bool = False,
    ) -> ModelTurn:
        self.calls.append({"system": system, "turns": list(turns), "tools": tools})
        if callable(self._script):
            reply = self._script(system, turns, tools)
        else:
            if not self._script:
                raise LLMUnavailable("the fake client has no reply left")
            reply = self._script.pop(0)
            if callable(reply):
                reply = reply(system, turns, tools)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, ModelTurn) else ModelTurn(text=reply)


def client_from_settings(settings: Settings) -> LLMClient | None:
    """The configured LLM, or None when no key is set (the app then uses templates)."""
    if not settings.llm_api_key:
        return None
    provider = settings.llm_provider.strip().lower() or "gemini"
    if provider == "gemini":
        return GeminiClient(settings.llm_api_key, settings.llm_model, settings.llm_timeout_seconds)
    log.warning("LLM_PROVIDER %r is not supported; AI answers are off", settings.llm_provider)
    return None


@lru_cache
def _configured() -> LLMClient | None:
    return client_from_settings(get_settings())


def get_llm() -> LLMClient | None:
    """The request dependency: one client per process (it keeps a connection pool)."""
    return _configured()
