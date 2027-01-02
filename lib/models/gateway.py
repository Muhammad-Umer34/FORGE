"""
Model access (plan component 14): the Claude API through Anthropic's own package (the default), and one small client for every provider that speaks
the OpenAI chat format (OpenRouter, DeepSeek, Gemini and a local Ollama). `models.json` holds each role's model, or one model for a whole provider;
a run's config may pin other ones.

Every call, also a failed or refused one, becomes a CallRecord with its tokens, cost and time, handed to whoever is
recording (the run log). A call is refused before it is sent when the run has no budget left.

    BUILDER_PROVIDER       claude (default) | openrouter | deepseek | gemini | ollama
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
from lib.models import spend

T = TypeVar("T", bound=BaseModel)
_MODELS = json.loads(Path(__file__).with_name("models.json").read_text(encoding="utf-8"))
ROLES = tuple(_MODELS["roles"])
_TRANSIENT = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}
_BACKOFF = (1.5, 4.0)                    # waits before the 2nd and 3rd attempt on one model
TIMEOUT_S = 180
STOP_BELOW = 0.25                        # dollars: with less than this under the cap no new run starts, because one step of the Builder may not fit
IMAGE_TOKENS = 5000                      # more than any picture FORGE sends


NO_CREDIT = "FORGE's account with the AI service has no credit left. Nothing was lost. Once credit is added, press Try again"


class ModelCallError(Exception):
    """The model could not be reached, or refused."""
    status: int | None = None
    wait: float = 0.0                    # seconds the provider asks to wait before the next try


class InvalidOutputError(ModelCallError):
    """The reply did not match what was asked for, also after one correction."""


class BudgetExceededError(ModelCallError):
    """There is no money for the call: the run's budget, the provider's cap, or the credit at the provider is used up."""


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
    cached_tokens: int = 0               # part of input_tokens: read from the provider's cache
    cache_write_tokens: int = 0          # part of input_tokens: written to it
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    cost_source: str = "none"            # provider | price_list | estimate | none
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
    name = os.getenv("BUILDER_PROVIDER", "claude").lower()
    if name not in _MODELS["providers"]:
        raise ModelCallError(f"unknown BUILDER_PROVIDER: {name}")
    return name


def model_for(task: str) -> str:
    pinned = _PINNED.get()
    if pinned and task in pinned[0]:
        return pinned[0][task]
    return os.getenv(f"BUILDER_MODEL_{task.upper()}") or _MODELS["providers"][provider()].get("model") or _MODELS["roles"][task]["model"]


def _fallback_model(task: str) -> str | None:
    pinned = _PINNED.get()
    if pinned and not pinned[1]:
        return None
    return _MODELS["roles"][task].get("fallback") if provider() == "openrouter" else None


def key_problem() -> str:
    """Why no run can start, in plain words: no key, or the spending cap is reached. Empty when nothing is wrong."""
    cap = _MODELS["providers"][provider()].get("cap_usd")
    return _key_missing() or (_cap_reached(cap) if cap is not None and cap - spend.spent(provider()) < STOP_BELOW else "")


def _key_missing() -> str:
    env = _MODELS["providers"][provider()]["key_env"]
    return "" if not env or os.getenv(env) else f"{env} is not set. Add it to .env and start the server again."


def _cap_reached(cap: float) -> str:
    return f"FORGE has reached its spending limit of ${cap:.2f} for the AI service, so it has stopped. Nothing you made is lost"


def _rates(model: str, prompt_tokens: float) -> list[float] | None:
    """The model's line in the price list; for a long prompt the line "<model> over <tokens>", when there is one."""
    prices = _MODELS["prices_usd_per_million"]
    for name, rates in prices.items():
        start, _, limit = name.partition(" over ")
        if start == model and limit and prompt_tokens > int(limit):
            return rates
    return prices.get(model)


def _price(record: CallRecord, model: str) -> float | None:
    """What the record's tokens cost by the price list. None: the model is not in it."""
    price = _rates(model, record.input_tokens)
    if not price:
        return None
    read, write = (price[2], price[3]) if len(price) > 2 else (price[0], price[0])
    plain = record.input_tokens - record.cached_tokens - record.cache_write_tokens
    return (plain * price[0] + record.cached_tokens * read + record.cache_write_tokens * write + record.output_tokens * price[1]) / 1e6


# ---------------------------------------------------------------- one request
def _post(model: str, task: str, body: dict, attempt: int, is_fallback: bool, usage: CallUsage) -> dict:
    """Send one chat request and record it. Returns the reply as an OpenAI chat message (a dict)."""
    conf = _MODELS["providers"][provider()]
    record = _new_record(model, task, attempt, is_fallback)
    body = {"model": model, "max_tokens": _MODELS["roles"][task]["max_tokens"], **body}
    started, held = time.perf_counter(), None
    try:
        if problem := _key_missing():
            raise ModelCallError(problem)
        if cap := conf.get("cap_usd"):
            held = _hold(model, body, cap)
        return (_ask_claude if conf.get("api") == "anthropic" else _ask_openai)(conf, body, record)
    except ModelCallError as error:
        record.status, record.error = "error", record.error or str(error)[:300]
        raise
    finally:
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        if held is not None:
            spend.settle(held, record.cost_usd)
        usage.add(record)
        _emit(record)


def _hold(model: str, body: dict, cap: float) -> int:
    """Put aside the most this call can cost. A token is two characters or more, and a picture counts by itself."""
    pictures = 0

    def size(part: Any) -> int:
        nonlocal pictures
        if isinstance(part, dict):
            if part.get("type") == "image_url":
                pictures += 1
                return 0
            return sum(len(str(k)) + size(v) for k, v in part.items())
        return sum(map(size, part)) if isinstance(part, list) else len(str(part))

    tokens = size(body) / 2 + pictures * IMAGE_TOKENS
    price = _rates(model, tokens)
    if not price:
        raise BudgetExceededError(f"There is no price for {model} in models.json, so the spending limit cannot be kept")
    held = spend.hold(provider(), model, (tokens * max(price[0], *price[3:]) + body["max_tokens"] * price[1]) / 1e6, cap)
    if held is None:
        raise BudgetExceededError(_cap_reached(cap))
    return held


def _ask_openai(conf: dict, body: dict, record: CallRecord) -> dict:
    if provider() == "openrouter":
        body["usage"] = {"include": True}                   # the reply then carries what the call cost
    headers = {"Authorization": f"Bearer {os.getenv(conf['key_env'], '') if conf['key_env'] else 'none'}"}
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
        record.error = f"{response.status_code}: {text}"[:300]                  # the log keeps the provider's own words
        if response.status_code == 402:
            raise BudgetExceededError(NO_CREDIT)
        failure = ModelCallError(f"{response.status_code}: {text}"[:400])
        code = problem.get("code") if isinstance(problem, dict) else None
        failure.status = code if isinstance(code, int) else (response.status_code if response.status_code >= 400 else 502)
        raise failure
    used = data.get("usage") or {}
    record.model_used = data.get("model") or body["model"]
    record.input_tokens = used.get("prompt_tokens") or 0
    record.output_tokens = used.get("completion_tokens") or 0
    record.cached_tokens = (used.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    record.reasoning_tokens = (used.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    if used.get("cost") is not None:
        record.cost_usd, record.cost_source = float(used["cost"]), "provider"
    elif (cost := _price(record, body["model"])) is not None:
        record.cost_usd, record.cost_source = cost, "price_list"
    choice = data["choices"][0]
    message = choice.get("message") or {}
    message["_truncated"] = choice.get("finish_reason") == "length"
    return message


# ---------------------------------------------------------------- the Claude API
def _for_claude(messages: list[dict]) -> list[dict]:
    """OpenAI chat messages as Claude wants them: all results of one step, and what is said after them, in one user message."""
    out: list[dict] = []
    for m in messages:
        if m["role"] == "assistant":
            blocks = m.get("_blocks") or [{"type": "text", "text": m.get("content") or "(empty)"}]
            out.append({"role": "assistant", "content": blocks})
            continue
        if m["role"] == "tool":
            blocks = [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"] or "(empty)"}]
        else:
            parts = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
            blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": p["image_url"]["url"].partition(",")[2]}}
                      if p["type"] == "image_url" else p for p in parts]
        if out and out[-1]["role"] == "user":
            out[-1]["content"] += blocks
        else:
            out.append({"role": "user", "content": list(blocks)})
    return out


def _count(record: CallRecord, used: Any) -> None:
    record.cached_tokens = used.cache_read_input_tokens or 0
    record.cache_write_tokens = used.cache_creation_input_tokens or 0
    record.input_tokens = (used.input_tokens or 0) + record.cached_tokens + record.cache_write_tokens      # Claude counts the three apart
    record.output_tokens = used.output_tokens or 0                                                         # thinking is part of it


def _ask_claude(conf: dict, body: dict, record: CallRecord) -> dict:
    import anthropic
    model, system = body["model"], "\n\n".join(m["content"] for m in body["messages"] if m["role"] == "system")
    ask: dict = {"model": model, "max_tokens": body["max_tokens"], "system": system, "output_config": {"effort": conf["effort"]},
                 "messages": _for_claude([m for m in body["messages"] if m["role"] != "system"]),
                 # The Builder's tools change after its plan and old steps are dropped. Claude refuses its own thinking in a changed conversation, unless told to leave it out.
                 "thinking": {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
                 "betas": ["thinking-binding-controls-2026-08-01"]}
    if tools := body.get("tools"):
        ask["tools"] = [{"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]} for t in tools]
        ask["cache_control"] = {"type": "ephemeral"}        # every step sends the steps before it again
    client, stream = anthropic.Anthropic(api_key=os.environ[conf["key_env"]], max_retries=0, timeout=TIMEOUT_S), None
    try:
        with client.beta.messages.stream(**ask) as stream:
            reply = stream.get_final_message()
    except anthropic.APIError as error:
        try:                                                # it broke off in the middle: what was written until then is paid too
            part = stream.current_message_snapshot
            _count(record, part.usage)
            record.output_tokens = max(record.output_tokens, len(str(part.content)) // 3)
            record.cost_usd, record.cost_source = _price(record, model) or 0.0, "estimate"
        except (AttributeError, AssertionError):
            pass
        status = getattr(error, "status_code", None)
        record.error = f"{status or type(error).__name__}: {error}"[:300]
        if status == 402 or "credit balance" in str(error):
            raise BudgetExceededError(NO_CREDIT) from None
        failure = ModelCallError(record.error)
        failure.status = status if status and status >= 400 else 529        # no answer, or an error inside the stream
        wait = error.response.headers.get("retry-after", "") if isinstance(error, anthropic.RateLimitError) else ""
        failure.wait = min(float(wait), 60.0) if wait.isdigit() else 0.0
        raise failure from None
    record.model_used = reply.model
    _count(record, reply.usage)
    record.cost_usd, record.cost_source = _price(record, model) or 0.0, "price_list"
    if reply.stop_reason == "refusal":
        raise ModelCallError("the model declined this request")
    whole = reply.stop_reason == "tool_use"                 # cut off at max_tokens, the last call's arguments may end in the middle of a file
    blocks = [b.model_dump(mode="json", exclude_none=True) for b in reply.content]
    return {"role": "assistant", "content": "".join(b.text for b in reply.content if b.type == "text"), "_blocks": blocks,
            "tool_calls": [{"id": b.id, "type": "function", "function": {"name": b.name, "arguments": json.dumps(b.input) if whole else "(cut off)"}}
                           for b in reply.content if b.type == "tool_use"], "_truncated": reply.stop_reason == "max_tokens"}


def _send(task: str, body: dict, usage: CallUsage, once: Callable[..., Any] | None = None) -> Any:
    """The role's model, up to three attempts while the failure may pass; then the fallback model once."""
    send = once or (lambda model, attempt, is_fallback: _post(model, task, body, attempt, is_fallback, usage))
    primary, last = model_for(task), None
    for attempt in range(1, len(_BACKOFF) + 2):
        if attempt > 1:
            time.sleep(max(_BACKOFF[attempt - 2], last.wait))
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
    shape = {} if _MODELS["providers"][provider()].get("api") == "anthropic" else {"response_format": {"type": "json_object"}}
    problem = ""
    for _ in range(2):
        reply = _send(task, {"messages": messages, **shape, **effort}, usage).get("content") or ""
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
