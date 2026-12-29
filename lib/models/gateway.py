"""
Model access (plan component 14): one small client for every provider that speaks the OpenAI chat format
(OpenRouter by default; DeepSeek, Gemini and a local Ollama through the same code). `models.json` holds each role's
model; a run's config may pin other ones.

Every call, also a failed or refused one, becomes a CallRecord with its tokens, cost and time, handed to whoever is
recording (the run log). A call is refused before it is sent when the run has no budget left.

    BUILDER_PROVIDER       openrouter (default) | deepseek | gemini | ollama
    BUILDER_MODEL_<ROLE>   a model for one role, e.g. BUILDER_MODEL_BUILDER
"""
import base64
import json
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from lib import settings  # noqa: F401  (loads .env before any key is read)

T = TypeVar("T", bound=BaseModel)
_MODELS = json.loads(Path(__file__).with_name("models.json").read_text(encoding="utf-8"))
ROLES = tuple(_MODELS["roles"])
_TRANSIENT = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}
_BACKOFF = (1.5, 4.0)                    # waits before the 2nd and 3rd attempt on one model
TIMEOUT_S = 180


class ModelCallError(Exception):
    """The model could not be reached, or refused."""
    status: int | None = None


class InvalidOutputError(ModelCallError):
    """The reply did not match what was asked for, also after one correction."""


class BudgetExceededError(ModelCallError):
    """The run has no budget left; nothing was sent."""


# ---------------------------------------------------------------- records
@dataclass
class CallRecord:
    task: str
    provider: str
    model: str
    model_used: str = ""
    attempt: int = 1
    is_fallback: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    cost_source: str = "none"            # provider | price_list | none
    status: str = "ok"                   # ok | error | invalid | budget_blocked
    error: str = ""
    latency_ms: int = 0


@dataclass
class CallUsage:
    calls: int = 0
    cost_usd: float = 0.0

    def add(self, record: CallRecord) -> None:
        if record.status != "budget_blocked":
            self.calls += 1
            self.cost_usd += record.cost_usd


_recorder: ContextVar[Callable[[CallRecord], None] | None] = ContextVar("recorder", default=None)
_PINNED: ContextVar[tuple[dict[str, str], bool] | None] = ContextVar("pinned", default=None)


@contextmanager
def recording(recorder: Callable[[CallRecord], None]) -> Iterator[None]:
    token = _recorder.set(recorder)
    try:
        yield
    finally:
        _recorder.reset(token)


@contextmanager
def pinned_models(models: dict[str, str], fallbacks: bool = True) -> Iterator[None]:
    """Inside the block each role in `models` uses that model; with `fallbacks` off no other model is ever tried."""
    token = _PINNED.set((dict(models), fallbacks))
    try:
        yield
    finally:
        _PINNED.reset(token)


def _emit(record: CallRecord) -> None:
    if recorder := _recorder.get():
        recorder(record)


def _new_record(model: str, task: str, attempt: int = 1, is_fallback: bool = False) -> CallRecord:
    return CallRecord(task, provider(), model, attempt=attempt, is_fallback=is_fallback)


# ---------------------------------------------------------------- which model
def provider() -> str:
    name = os.getenv("BUILDER_PROVIDER", "openrouter").lower()
    if name not in _MODELS["providers"]:
        raise ModelCallError(f"unknown BUILDER_PROVIDER: {name}")
    return name


def model_for(task: str) -> str:
    pinned = _PINNED.get()
    if pinned and task in pinned[0]:
        return pinned[0][task]
    return os.getenv(f"BUILDER_MODEL_{task.upper()}") or _MODELS["roles"][task]["model"]


def _fallback_model(task: str) -> str | None:
    pinned = _PINNED.get()
    if pinned and not pinned[1]:
        return None
    return _MODELS["roles"][task].get("fallback") if provider() == "openrouter" else None


def key_problem() -> str:
    """Why no model can be called, in plain words; empty when the key is there."""
    env = _MODELS["providers"][provider()]["key_env"]
    return "" if not env or os.getenv(env) else f"{env} is not set. Add it to .env and start the server again."


# ---------------------------------------------------------------- one request
def _post(model: str, task: str, body: dict, attempt: int, is_fallback: bool, usage: CallUsage) -> dict:
    """Send one chat request and record it. Returns the first choice's message (a dict)."""
    conf = _MODELS["providers"][provider()]
    record = _new_record(model, task, attempt, is_fallback)
    body = {"model": model, "max_tokens": _MODELS["roles"][task]["max_tokens"], **body}
    if provider() == "openrouter":
        body["usage"] = {"include": True}                   # the reply then carries what the call cost
    headers = {"Authorization": f"Bearer {os.getenv(conf['key_env'], '') if conf['key_env'] else 'none'}"}
    started = time.perf_counter()
    try:
        if problem := key_problem():
            raise ModelCallError(problem)
        try:
            response = httpx.post(conf["base_url"] + "/chat/completions", json=body, headers=headers, timeout=TIMEOUT_S)
        except httpx.HTTPError as error:
            failure = ModelCallError(f"{type(error).__name__}: {error}"[:300])
            failure.status = 503
            raise failure from None
        data: dict = {}
        try:
            data = response.json()
        except ValueError:
            pass
        problem = data.get("error") if isinstance(data, dict) else None
        if response.status_code >= 400 or problem or not data.get("choices"):
            text = (problem.get("message") if isinstance(problem, dict) else str(problem or "")) or response.text[:300]
            failure = ModelCallError(f"{response.status_code}: {text}"[:400])
            code = problem.get("code") if isinstance(problem, dict) else None
            failure.status = code if isinstance(code, int) else (response.status_code if response.status_code >= 400 else 502)
            raise failure
        used = data.get("usage") or {}
        record.model_used = data.get("model") or model
        record.input_tokens = used.get("prompt_tokens") or 0
        record.output_tokens = used.get("completion_tokens") or 0
        record.cached_tokens = (used.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        record.reasoning_tokens = (used.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        if used.get("cost") is not None:
            record.cost_usd, record.cost_source = float(used["cost"]), "provider"
        elif price := _MODELS["prices_usd_per_million"].get(model):
            record.cost_usd = (record.input_tokens * price[0] + record.output_tokens * price[1]) / 1e6
            record.cost_source = "price_list"
        choice = data["choices"][0]
        message = choice.get("message") or {}
        message["_truncated"] = choice.get("finish_reason") == "length"
        return message
    except ModelCallError as error:
        record.status, record.error = "error", str(error)[:300]
        raise
    finally:
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        usage.add(record)
        _emit(record)


def _send(task: str, body: dict, usage: CallUsage, once: Callable[..., Any] | None = None) -> Any:
    """The role's model, up to three attempts while the failure may pass; then the fallback model once."""
    send = once or (lambda model, attempt, is_fallback: _post(model, task, body, attempt, is_fallback, usage))
    primary, last = model_for(task), None
    for attempt in range(1, len(_BACKOFF) + 2):
        if attempt > 1:
            time.sleep(_BACKOFF[attempt - 2])
        try:
            return send(primary, attempt, False)
        except ModelCallError as error:
            last = error
            if error.status not in _TRANSIENT:
                break
    fallback = _fallback_model(task)
    if fallback and fallback != primary and not isinstance(last, BudgetExceededError):
        return send(fallback, 1, True)
    raise last


def _check_budget(task: str, budget_usd: float | None) -> None:
    if budget_usd is not None and budget_usd <= 0:
        record = _new_record(model_for(task), task)
        record.status, record.error = "budget_blocked", "the run reached its spending limit"
        _emit(record)
        raise BudgetExceededError(record.error)


# ---------------------------------------------------------------- text and typed replies
def call_text(task: str, system: str, user: str, budget_usd: float | None = None) -> tuple[str, CallUsage]:
    _check_budget(task, budget_usd)
    usage = CallUsage()
    message = _send(task, {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, usage)
    return message.get("content") or "", usage


_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def _parse(schema: type[T], text: str) -> T:
    text = _FENCE.sub("", (text or "").strip())
    start, end = text.find("{"), text.rfind("}")
    return schema.model_validate_json(text[start:end + 1] if start >= 0 and end > start else text)


def _typed(task: str, schema: type[T], system: str, content: Any, budget_usd: float | None, quick: bool = False) -> tuple[T, CallUsage]:
    """Ask for JSON matching `schema`. The schema goes in the prompt and the reply is checked here, so it works with
    every provider; a reply that does not match gets one correction."""
    _check_budget(task, budget_usd)
    usage = CallUsage()
    system = (f"{system}\n\nReply with one JSON object and nothing else. It must match this JSON schema:\n"
              f"{json.dumps(schema.model_json_schema(), ensure_ascii=False)}")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
    effort = {"reasoning": {"effort": "low"}} if quick and provider() == "openrouter" else {}
    problem = ""
    for _ in range(2):
        reply = _send(task, {"messages": messages, "response_format": {"type": "json_object"}, **effort}, usage).get("content") or ""
        try:
            return _parse(schema, reply), usage
        except ValueError as error:
            problem = str(error)[:800]
            messages += [{"role": "assistant", "content": reply or "(empty)"},
                         {"role": "user", "content": f"That did not match the schema:\n{problem}\nSend the corrected JSON object only."}]
    raise InvalidOutputError(f"the {task} reply did not match what was asked: {problem[:200]}")


def call_structured(task: str, schema: type[T], system: str, user: str,
                    budget_usd: float | None = None, quick: bool = False) -> tuple[T, CallUsage]:
    """`quick`: the model thinks little before it answers, for a simple choice the owner waits for."""
    return _typed(task, schema, system, user, budget_usd, quick)


def call_vision(task: str, schema: type[T], system: str, user: str, images: list[bytes],
                budget_usd: float | None = None) -> tuple[T, CallUsage]:
    """`call_structured` with PNG pictures after the text (the QA judge reads screenshots)."""
    content = [{"type": "text", "text": user}]
    content += [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(i).decode()}}
                for i in images]
    return _typed(task, schema, system, content, budget_usd)


# ---------------------------------------------------------------- the tool loop's step
@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class AgentMessage:
    role: str                            # user | assistant | tool
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str = ""
    name: str = ""
    raw: Any = None                      # the provider's own assistant message, sent back unchanged


@dataclass
class AgentReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None
    truncated: bool = False


@dataclass
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]


@dataclass
class ToolResult:
    content: str
    ends_turn: bool = False


def _wire(message: AgentMessage) -> dict:
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    if message.role == "assistant":
        if message.raw:
            return message.raw
        out: dict = {"role": "assistant", "content": message.content or None}
        if message.tool_calls:
            out["tool_calls"] = [{"id": c.id, "type": "function", "function":
                                  {"name": c.name, "arguments": json.dumps(c.arguments)}} for c in message.tool_calls]
        return out
    return {"role": "user", "content": message.content}


def _agent_once(model: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str,
                usage: CallUsage, attempt: int = 1, is_fallback: bool = False) -> AgentReply:
    body = {"messages": [{"role": "system", "content": system}, *map(_wire, messages)],
            "tools": [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                        "parameters": t.args.model_json_schema()}} for t in tools]}
    message = _post(model, task, body, attempt, is_fallback, usage)
    calls = []
    for n, call in enumerate(message.get("tool_calls") or []):
        function = call.get("function") or {}
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except ValueError:
            arguments = {"_unreadable": (function.get("arguments") or "")[:200]}
        calls.append(ToolCall(call.get("id") or f"call_{n}", function.get("name") or "", arguments if isinstance(arguments, dict) else {}))
    truncated = bool(message.pop("_truncated", False))
    return AgentReply(message.get("content") or "", calls, message, truncated)


def _agent_step(system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str, usage: CallUsage) -> AgentReply:
    return _send(task, {}, usage, lambda model, attempt, is_fallback:
                 _agent_once(model, system, messages, tools, task, usage, attempt, is_fallback))


def _run_tool(by_name: dict[str, ToolSpec], run_tool: Callable[[str, BaseModel], ToolResult], call: ToolCall) -> ToolResult:
    spec = by_name.get(call.name)
    if spec is None:
        return ToolResult(f"There is no tool called {call.name}. Use one of: {', '.join(by_name)}.")
    try:
        args = spec.args.model_validate(call.arguments)
    except ValueError as error:
        return ToolResult(f"The arguments of {call.name} are not valid: {str(error)[:600]}")
    try:
        return run_tool(call.name, args)
    except ModelCallError:
        raise
    except Exception as error:
        return ToolResult(f"The tool {call.name} failed ({type(error).__name__}). Try another way.")
