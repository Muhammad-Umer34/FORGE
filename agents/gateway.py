# D:\FYP\FORGE-1\agents\gateway.py
"""
Minimal LLM gateway (decisions D-128, D-138). Every model call made by an agent goes through
call_structured(), so agents contain no provider code. The gateway:
  * picks the model for a task from the environment (the single FORGE-1/.env),
  * sends every call to one provider, chosen by one line, LLM_PROVIDER (D-184, D-258, D-272): OpenRouter (many
    makers' models with one key; Sonnet 5.5 and GPT-6 Luna by default), Vertex AI (Gemini on Google Cloud credits),
    the Google AI Studio API, or Claude (the Anthropic API, official SDK); each provider has its own models, so
    switching never mixes them,
  * asks for structured output that matches a Pydantic schema,
  * retries an invalid output once, sending the parse error back to the model,
  * retries transient provider errors (HTTP 429/5xx, timeouts) with backoff, then tries
    the fallback model once (D-121, D-140),
  * returns the usage of the call (tokens, latency, cost) for the run's usage totals; on OpenRouter the cost is the
    real charge it reports with every reply, elsewhere an estimate from PRICES,
  * refuses a call once the run has spent its budget (D-216).

Every attempt (retries and fallbacks included, failed ones too) becomes a CallRecord, handed to the recorder that the
API layer sets for the run with `recording()`; the API layer writes it to the database (D-133, D-273). Without a
recorder (scripts, tests) nothing is written and everything else works the same.
"""
import contextvars
import hashlib
import json
import random
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)

# task -> environment variable holding its model id
_TASK_MODEL_ENV = {
    "clarification": "CLARIFICATION_MODEL",
    "clarification_chat": "CLARIFICATION_CHAT_MODEL",   # the chat agent (forge-chatbot plan): judgement and tools
    "planning": "PLANNING_MODEL",            # design and text calls: the strongest model (plan v2 §1)
    "planning_fix": "PLANNING_FIX_MODEL",    # fix rounds and plan changes: a faster model
    "frontend_custom": "FRONTEND_MODEL",     # custom parts, the only model-written code (D-228)
    "frontend_fix": "FRONTEND_FIX_MODEL",    # build-gate fix rounds on those parts (D-230)
    "frontend_variant": "FRONTEND_VARIANT_MODEL",   # a patch for a customised library component (D-285)
}
# a task with no model of its own uses another task's: code is written by the strongest model unless set apart
_TASK_FALLBACK = {"frontend_custom": "planning", "frontend_fix": "frontend_custom", "frontend_variant": "frontend_custom"}
_TASK_DEFAULT_MODEL: dict[str, str] = {}
_TRANSIENT_CODES = {408, 429, 500, 502, 503, 504}
_BACKOFF_SECONDS = (1.0, 3.0)          # PLACEHOLDER: waits before the 2nd and 3rd attempt


def _is_rate_limit(error: Exception | None) -> bool:
    text = str(error or "")
    return "RESOURCE_EXHAUSTED" in text or " 429" in text or "RateLimit" in type(error).__name__ if error else False


def _wait_before_retry(attempt: int, error: Exception | None) -> None:
    """Wait a little longer, and a little differently each time, before trying the same model again (D-327): a throttled
    model (429) gets twice the wait, and the wait carries some jitter so several runs do not retry in step."""
    seconds = _BACKOFF_SECONDS[attempt - 1] * (2 if _is_rate_limit(error) else 1)
    time.sleep(seconds * (0.75 + 0.5 * random.random()))


def _stay_on_model(attempt: int, error: Exception) -> bool:
    """False once a throttled model has been tried twice: the fallback model answers sooner than a third wait (D-327)."""
    return not (_is_rate_limit(error) and attempt >= 1)
# PLACEHOLDER: longest reply a call may write, thinking included. The longest real one (a site's text) is far below;
# an OpenRouter reply once ran to 131,072 tokens and failed (KI-23).
MAX_OUTPUT_TOKENS = 32_768

# Model tables and prices live in agents/models.json (D-404, FR-07: models and prices change without changing code).
# USD per 1M tokens (input, output); sources and dates in D-216, D-258, D-272. scripts/openrouter_prices.py shows
# any OpenRouter price that has changed since.
MODELS_FILE = Path(__file__).with_name("models.json")
_MODELS = json.loads(MODELS_FILE.read_text(encoding="utf-8"))
PRICES = {model: tuple(price) for model, price in _MODELS["prices"].items()}
# cache read and 5-minute cache write, as a share of the input price (Anthropic prompt-caching docs, OpenRouter)
CACHE_READ_SHARE = dict(_MODELS["cache_read_share"])
CACHE_WRITE_SHARE = float(_MODELS["cache_write_share"])
_DEFAULT_MODEL = _MODELS["default_model"]
_UNKNOWN_PRICE = max(PRICES.values(), key=lambda p: p[1])     # an unlisted model is priced like the dearest one


class ModelCallError(Exception):
    """The call failed for good. Nodes turn this into a FAILED run with category 'system'."""


class InvalidOutputError(ModelCallError):
    """The model returned output that does not match the schema, twice."""


class ModelRefusedError(ModelCallError):
    """Claude declined the request (stop_reason "refusal"); retrying the same model will not change it."""


SPENDING_LIMIT = "the run reached its spending limit"
SPENDING_LIMIT_MESSAGE = ("This request used up its AI budget before it finished. Please start again with a "
                          "shorter description.")


class BudgetExceededError(InvalidOutputError):
    """The run has spent its budget. Steps handle it like output that failed twice: the run ends as failed
    (not paused), because continuing it would only hit the same limit again (D-216)."""


# ---------------------------------------------------------------- one record per attempt (D-273)
AGENT_OF_TASK = {"clarification": "clarification", "clarification_chat": "clarification", "planning": "planning", "planning_fix": "planning",
                 "frontend_custom": "frontend", "frontend_fix": "frontend", "frontend_variant": "frontend",
                 # the agentic pipeline (agents/agentic/config.py TASKS)
                 "agentic_router": "router", "agentic_planner": "planner", "agentic_builder": "builder",
                 "agentic_judge": "qa", "agentic_reviewer": "reviewer"}


@dataclass
class CallRecord:
    """One attempt sent to a provider (or refused by the spending cap before it was sent). No prompt or reply text.
    status: ok | invalid_output (the reply did not match the schema or file format) | error | refused |
    budget_blocked. cost_source: provider (the charge OpenRouter reported) | estimate (PRICES)."""
    task: str
    provider: str
    model: str
    agent: str = ""
    step: str | None = None
    attempt: int = 1
    is_fallback: bool = False
    model_used: str | None = None
    input_tokens: int | None = None          # None: the provider gave no count
    output_tokens: int | None = None
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    cost_source: str = "estimate"
    price_in: float | None = None            # USD per 1M tokens used for an estimate, kept so old rows stay right
    price_out: float | None = None
    price_cache_read: float | None = None
    status: str = "ok"
    error: str | None = None
    provider_call_id: str | None = None
    latency_ms: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None


_recorder: contextvars.ContextVar[Callable[[CallRecord], None] | None] = contextvars.ContextVar(
    "forge_call_recorder", default=None)


@contextmanager
def recording(recorder: Callable[[CallRecord], None]) -> Iterator[None]:
    """Hand every CallRecord made inside this block (in this thread, the graph's step threads and parallel calls) to
    `recorder`. The API layer wraps each run step in it; the recorder knows the request, project and owner."""
    token = _recorder.set(recorder)
    try:
        yield
    finally:
        _recorder.reset(token)


def _emit(record: CallRecord) -> None:
    recorder = _recorder.get()
    if recorder is None:
        return
    try:
        recorder(record)
    except Exception:                    # a record that cannot be saved must never stop the run
        logger.exception("Could not record a model call (%s, %s)", record.task, record.model)


def _current_step() -> str | None:
    """The LangGraph step making the call, e.g. "design_site"; None outside a graph."""
    try:
        from langgraph.config import get_config
        return (get_config().get("metadata") or {}).get("langgraph_node")
    except Exception:
        return None


def _new_record(model: str, task: str, attempt: int = 1, is_fallback: bool = False) -> CallRecord:
    price_in, price_out = PRICES.get(model, _UNKNOWN_PRICE)
    return CallRecord(task=task, provider=provider(), model=model, agent=AGENT_OF_TASK.get(task, task),
                      step=_current_step(), attempt=attempt, is_fallback=is_fallback, price_in=price_in,
                      price_out=price_out, price_cache_read=price_in * CACHE_READ_SHARE.get(model, 1.0))


def _short(error: object) -> str:
    return f"{type(error).__name__}: {error}"[:500] if isinstance(error, BaseException) else str(error)[:500]


@dataclass
class CallUsage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    unknown_token_calls: int = 0
    latency_ms: int = 0
    cost_usd: float = 0.0
    models: list[str] = field(default_factory=list)

    def add(self, record: CallRecord) -> None:
        if record.status == "budget_blocked":
            return
        self.calls += 1
        self.latency_ms += record.latency_ms
        self.models.append(record.model)
        if record.input_tokens is None:
            self.unknown_token_calls += 1
        else:
            self.prompt_tokens += record.input_tokens
            self.completion_tokens += record.output_tokens or 0
        self.cost_usd += record.cost_usd


def usage_of(error: BaseException) -> CallUsage:
    """What a failed call_structured / call_files spent before it raised (D-273): the tokens are billed anyway."""
    return getattr(error, "usage", None) or CallUsage()


def cost_of(model: str, prompt_tokens: int, completion_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float:
    """`prompt_tokens` are uncached input; cache reads and writes are billed at their own shares of the input price."""
    price_in, price_out = PRICES.get(model, _UNKNOWN_PRICE)
    cached = cache_read * CACHE_READ_SHARE.get(model, 1.0) + cache_write * CACHE_WRITE_SHARE
    return ((prompt_tokens + cached) * price_in + completion_tokens * price_out) / 1_000_000


# Claude per task (D-258): model, effort, output cap (thinking included), thinking off. D-402: a custom part is first
# written by the cheap model; only a gate failure sends its fix round to the strong one. Each can be overridden in
# .env: CLAUDE_<TASK>_MODEL, CLAUDE_<TASK>_EFFORT.
CLAUDE_TASKS = {task: (t["model"], t["effort"], int(t["max_tokens"]), bool(t["thinking_off"]))
                for task, t in _MODELS["claude_tasks"].items()}
CLAUDE_FALLBACK_MODEL = _MODELS["claude_fallback_model"]
CLAUDE_TIMEOUT_SECONDS = 120          # a high-effort code call can pass Gemini's 60 s


# OpenRouter per task (D-272, D-333, D-341, D-402): (model, fallback model, reasoning effort). GPT-6 Luna for
# everything but custom parts (Haiku first, cheap tier). Overridable in .env: OPENROUTER_<TASK>_MODEL,
# OPENROUTER_<TASK>_FALLBACK, OPENROUTER_<TASK>_EFFORT.
OPENROUTER_TASKS = {task: (t["model"], t["fallback"], t["effort"]) for task, t in _MODELS["openrouter_tasks"].items()}
OPENROUTER_URL = "https://openrouter.ai/api/v1"
OPENROUTER_TIMEOUT_SECONDS = int(_MODELS["timeouts_seconds"]["default"])


def task_timeout(task: str) -> int:
    """Seconds an OpenRouter or Claude call of this task may take (D-404, models.json): a cheap custom part that hangs
    for 45 s is cut off and retried, then goes to its fallback model, instead of holding the build for 2 minutes."""
    return int(_MODELS["timeouts_seconds"].get(task, OPENROUTER_TIMEOUT_SECONDS))


def _openrouter_task(task: str) -> tuple[str, str, str]:
    return OPENROUTER_TASKS.get(task, OPENROUTER_TASKS["planning"])


# Models pinned for one run (agents/agentic/config.py): task -> model, and whether the fallback model may step in.
# An evaluation arm pins every role and switches fallbacks off, so no call is quietly answered by another model.
_PINNED: contextvars.ContextVar[tuple[dict[str, str], bool] | None] = contextvars.ContextVar("forge_pinned_models", default=None)


@contextmanager
def pinned_models(models: dict[str, str], fallbacks: bool = True) -> Iterator[None]:
    token = _PINNED.set((dict(models), fallbacks))
    try:
        yield
    finally:
        _PINNED.reset(token)


def model_for(task: str) -> str:
    pinned = _PINNED.get()
    if pinned and task in pinned[0]:
        return pinned[0][task]
    if provider() == "openrouter":
        return os.getenv(f"OPENROUTER_{task.upper()}_MODEL") or _openrouter_task(task)[0]
    if provider() == "claude":
        return os.getenv(f"CLAUDE_{task.upper()}_MODEL") or CLAUDE_TASKS.get(task, CLAUDE_TASKS["planning"])[0]
    own = os.getenv(_TASK_MODEL_ENV.get(task, ""), "")
    return own or (model_for(_TASK_FALLBACK[task]) if task in _TASK_FALLBACK else _TASK_DEFAULT_MODEL.get(task, _DEFAULT_MODEL))


def effort_for(task: str) -> str:
    """Claude and OpenRouter: how hard the model thinks (low | medium | high | xhigh | max)."""
    if provider() == "openrouter":
        return os.getenv(f"OPENROUTER_{task.upper()}_EFFORT") or _openrouter_task(task)[2]
    return os.getenv(f"CLAUDE_{task.upper()}_EFFORT") or CLAUDE_TASKS.get(task, CLAUDE_TASKS["planning"])[1]


def provider() -> str:
    """'openrouter', 'vertex', 'studio' or 'claude' (D-258, D-272). LLM_PROVIDER decides; if it is not set, Vertex AI is used whenever
    VERTEX_API_KEY or VERTEX_PROJECT exists. Primary and fallback model always use the same provider, so all spending
    lands on one bill (D-184)."""
    chosen = os.getenv("LLM_PROVIDER", "").strip().lower()
    if chosen in ("openrouter", "vertex", "studio", "claude"):
        return chosen
    return "vertex" if os.getenv("VERTEX_API_KEY") or os.getenv("VERTEX_PROJECT") else "studio"


def vertex_adc_project() -> str:
    """The Google Cloud project when Vertex AI is used with Application Default Credentials (`gcloud auth
    application-default login`): VERTEX_PROJECT is set and there is no VERTEX_API_KEY. "" otherwise."""
    return "" if os.getenv("VERTEX_API_KEY") else os.getenv("VERTEX_PROJECT", "").strip()


# The Google SDK reads these two by itself and, in Vertex mode, prefers them over the key we pass,
# so the AI Studio key is stored as STUDIO_API_KEY instead (D-184).
_SDK_KEY_VARIABLES = ("GOOGLE_API_KEY", "GEMINI_API_KEY")
# Clients are built one at a time: in Vertex mode the Google SDK puts the key in GOOGLE_API_KEY while it builds a
# client, and a check running in another thread at that moment would refuse (seen in the first parallel eval run).
_CLIENT_LOCK = threading.Lock()


_KEY_VARIABLE = {"vertex": "VERTEX_API_KEY", "studio": "STUDIO_API_KEY", "claude": "CLAUDE_API_KEY",
                 "openrouter": "OPENROUTER_API_KEY"}


def api_key() -> str:
    if provider() == "openrouter":       # either spelling works in .env
        return os.getenv("OPENROUTER_API_KEY") or os.getenv("OPEN_ROUTER_API_KEY", "")
    return os.getenv(_KEY_VARIABLE[provider()], "")


def _check_vertex_environment() -> None:
    found = [name for name in _SDK_KEY_VARIABLES if os.getenv(name)]
    if found:
        raise ModelCallError(
            f"{' and '.join(found)} is set, so the Google SDK would use it instead of "
            f"{'your Google login (ADC)' if vertex_adc_project() else 'VERTEX_API_KEY'}. "
            "Rename it to STUDIO_API_KEY in FORGE-1/.env (or remove it)."
        )


def _fallback_model(task: str) -> str | None:
    pinned = _PINNED.get()
    if pinned and not pinned[1]:
        return None
    if provider() == "openrouter":       # each task has its own: Luna falls back to Sonnet, Sonnet to Opus
        return os.getenv(f"OPENROUTER_{task.upper()}_FALLBACK") or _openrouter_task(task)[1]
    if provider() == "claude":
        return os.getenv("CLAUDE_FALLBACK_MODEL") or CLAUDE_FALLBACK_MODEL
    return os.getenv("FALLBACK_MODEL") or None


def _is_transient(error: Exception) -> bool:
    if isinstance(error, ModelRefusedError) or "enforced_spend_limit" in str(error):
        return False      # a refusal or the account's monthly spend cap: the same call would fail again
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    if isinstance(code, int) and code in _TRANSIENT_CODES:
        return True
    name = type(error).__name__
    if "RateLimit" in name or "Timeout" in name or "Connection" in name or isinstance(error, TimeoutError):
        return True
    text = str(error)
    return any(s in text for s in ("UNAVAILABLE", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED", " 503", " 429"))


# One client per (provider, model, task effort) is built once and reused (D-327). A new client per call cost about 2.4 s
# each (Google login, set-up, a new secure connection). The clients hold no per-call state, and every call is made with
# max_retries=0, so sharing them between the graph's threads is safe.
_CLIENTS: dict[tuple, object] = {}


def chat_thinking_level() -> str | None:
    """How hard a Gemini model thinks in the chat (D-327). "low" took one chat call from about 25 s to about 3 s in
    Muhammad's own timing. CHAT_THINKING_LEVEL in .env: minimal, low, medium, high, or "default" for the model's own."""
    level = os.getenv("CHAT_THINKING_LEVEL", "low").strip().lower()
    return level if level in ("minimal", "low", "medium", "high") else None


_CLIENTS_LOCK = threading.Lock()     # parallel parts and texts build clients at the same time (D-404)


def _llm(model: str, task: str = "planning"):
    key = (provider(), model, os.getenv("VERTEX_PROJECT"), os.getenv("VERTEX_LOCATION"),
           effort_for(task) if provider() == "openrouter" else (
               chat_thinking_level() if task == "clarification_chat" else None),
           task_timeout(task) if provider() == "openrouter" else None)
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(key)
        if client is None:
            client = _CLIENTS[key] = _new_llm(model, task)
    return client


def _new_llm(model: str, task: str = "planning"):
    if provider() == "openrouter":
        return _openrouter_client(model, task)
    # Vertex AI with an API key bound to the project ("express mode"): the key carries the project,
    # and project/location would require a service-account login instead of a key.
    with _CLIENT_LOCK:   # the Google SDK sets GOOGLE_API_KEY for a moment while it builds a Vertex client
        if provider() == "vertex":
            _check_vertex_environment()
        return _google_client(model, task)


def _openrouter_client(model: str, task: str):
    """OpenRouter speaks the OpenAI API, so the OpenAI LangChain client is used with OpenRouter's address (D-218,
    D-272). No temperature: OpenRouter lists none for these models (Claude 5 refuses it, D-258)."""
    from langchain_openai import ChatOpenAI   # imported here: only needed when OpenRouter is the provider

    return ChatOpenAI(
        model=model,
        api_key=api_key(),
        base_url=OPENROUTER_URL,
        max_tokens=MAX_OUTPUT_TOKENS,
        max_retries=0,          # retries are handled here
        timeout=task_timeout(task),
        # "none": no thinking at all; otherwise how hard the model thinks
        extra_body={"reasoning": {"enabled": False} if effort_for(task) == "none" else {"effort": effort_for(task)}},
        stream_usage=True,      # a streamed reply (the chat) still reports its tokens and cost
        http_socket_options=(),  # keep the system proxy settings (langchain-openai drops them otherwise)
    )


def _google_client(model: str, task: str = "planning"):
    # Imported here so modules that never call a model (and unit tests) do not need the provider package.
    from langchain_google_genai import ChatGoogleGenerativeAI

    if provider() == "vertex" and vertex_adc_project():
        # Vertex AI with Application Default Credentials: project and location instead of a key (no key is read).
        # "global" is priced like AI Studio; a regional location costs 10% more.
        return ChatGoogleGenerativeAI(
            model=model,
            project=vertex_adc_project(),
            location=os.getenv("VERTEX_LOCATION", "global").strip() or "global",
            vertexai=True,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            temperature=0,
            max_retries=0,
            timeout=_timeout(task),
            **_thinking(task),
        )
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key(),
        vertexai=provider() == "vertex",
        max_output_tokens=MAX_OUTPUT_TOKENS,
        temperature=0,          # extraction should be repeatable (D-127)
        max_retries=0,          # retries are handled here
        timeout=_timeout(task),
        **_thinking(task),
    )


def _timeout(task: str) -> int:
    """Seconds a call may wait before it counts as failed (D-327). A throttled or hung call used to hold the chat for a
    full minute before the retry or the fallback model started; a chat reply is short, so it is cut off sooner."""
    return int(os.getenv("CHAT_TIMEOUT_SECONDS", "30")) if task == "clarification_chat" else 60


def _thinking(task: str) -> dict:
    """Only the chat is told how hard to think; planning and building keep the model's own setting (quality)."""
    level = chat_thinking_level() if task == "clarification_chat" else None
    return {"thinking_level": level} if level else {}


def _invoke_once(model: str, schema: type[T] | None, messages: list, usage: CallUsage, task: str = "planning",
                 attempt: int = 1, is_fallback: bool = False) -> dict:
    """One attempt. With a schema: structured output; without (file-output mode): the reply as plain text in "parsed".
    Whatever happens, the attempt is added to `usage` and handed to the run's recorder."""
    record = _new_record(model, task, attempt, is_fallback)
    started = time.perf_counter()
    try:
        once = _claude_once if provider() == "claude" else _langchain_once
        result = once(model, schema, messages, task, record)
        if schema is not None and result.get("parsed") is None:
            record.status, record.error = "invalid_output", _short(result.get("parsing_error") or "no output")
        elif schema is None:
            try:
                parse_files(result.get("parsed") or "")
            except ValueError as error:
                record.status, record.error = "invalid_output", _short(error)
        return result
    except Exception as error:
        record.status = "refused" if isinstance(error, ModelRefusedError) else "error"
        record.error = _short(error)
        raise
    finally:
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        record.finished_at = datetime.now(timezone.utc)
        usage.add(record)
        _emit(record)


def warm_up(tasks: tuple[str, ...] = ("clarification_chat", "planning")) -> list[str]:
    """Build the clients and open the first connection to Google before the first owner message (D-327). In Muhammad's
    timing the first call of a fresh process took 5 to 6 s (Google login, secure connection) and later calls on the same
    client 1 to 2 s, so without this the first owner after a restart waits for it. One tiny call per model, about
    $0.0001 each. Never raises: a failure here only means the first real call pays the set-up. WARM_UP=off turns it off."""
    if os.getenv("WARM_UP", "on").strip().lower() in ("off", "0", "false") or provider() in ("claude",):
        return []
    done: list[str] = []
    for task in tasks:
        try:
            model = model_for(task)
            client = _llm(model, task)
            if provider() != "openrouter":
                client.invoke([("user", "Reply with the single word: ok")])
            done.append(model)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("[warm_up] %s: %s", task, _short(error))
    return done


_LAST = threading.local()


def last_answer_preview() -> str:
    """The start of the last model answer on this thread, as the model sent it (tool-call arguments or text), for the log
    when a design comes back empty (D-327). Never stored: only printed by the caller, cut short."""
    return getattr(_LAST, "preview", "")


def _remember_answer(raw) -> None:
    try:
        calls = getattr(raw, "tool_calls", None) or []
        body = json.dumps(calls[0].get("args"), ensure_ascii=False, default=str) if calls else (getattr(raw, "text", "") or "")
    except Exception:  # noqa: BLE001  (a log helper must never break a call)
        body = ""
    _LAST.preview = body[:3000]


def _langchain_once(model: str, schema: type[T] | None, messages: list, task: str, record: CallRecord) -> dict:
    """Gemini (Vertex, AI Studio) and OpenRouter, through LangChain."""
    llm = _llm(model, task)
    if schema and provider() == "openrouter" and model.startswith("anthropic/"):
        # Claude refuses a forced tool choice and rejects a big strict schema ("compiled grammar is too large": the
        # planning designs). So: JSON mode with the schema in the prompt, checked by Pydantic; a wrong answer gets
        # the usual corrective retry in `_structured` (D-275).
        rule = "Reply with ONE JSON object that validates against this JSON Schema, and nothing else: " + json.dumps(schema.model_json_schema())
        first = messages[0]
        has_system = isinstance(first, SystemMessage)
        head = [SystemMessage(content=(first.content + " " + rule) if has_system else rule)]
        rest = messages[1:] if has_system else messages
        result = llm.with_structured_output(schema, include_raw=True, method="json_mode").invoke(
            _cache_breakpoint(model, head + rest))
    elif schema:
        result = llm.with_structured_output(schema, include_raw=True).invoke(_cache_breakpoint(model, messages))
    else:
        raw = llm.invoke(_cache_breakpoint(model, messages))
        result = {"raw": raw, "parsed": raw.text}
    _fill_langchain_record(model, result.get("raw"), record)
    _remember_answer(result.get("raw"))
    return result


_CACHE_MARKED = ("anthropic/", "google/")


def _cache_breakpoint(model: str, messages: list) -> list:
    """On OpenRouter, Claude and Gemini cache a prompt only where a breakpoint says so (D-404); OpenAI models (Luna)
    cache on their own. The system prompt (rules, library) is the stable prefix, so it carries the breakpoint and
    the variable parts come after it."""
    if provider() != "openrouter" or not model.startswith(_CACHE_MARKED) or not messages:
        return messages
    first = messages[0]
    if not isinstance(first, SystemMessage) or not isinstance(first.content, str):
        return messages
    marked = SystemMessage(content=[{"type": "text", "text": first.content, "cache_control": {"type": "ephemeral"}}])
    return [marked, *messages[1:]]


def _one_name(name: str | None) -> str | None:
    """A streamed reply is the sum of its chunks, and LangChain joins their model names: "m" + "m" -> "mm". Undo that."""
    if not name:
        return name
    for size in range(1, len(name) // 2 + 1):
        if len(name) % size == 0 and name[:size] * (len(name) // size) == name:
            return name[:size]
    return name


def _fill_langchain_record(model: str, raw, record: CallRecord) -> None:
    """Model, call id, token counts and cost of a LangChain reply, onto the attempt's record."""
    meta = getattr(raw, "usage_metadata", None) or {}
    response = getattr(raw, "response_metadata", None) or {}
    record.model_used = _one_name(response.get("model_name"))
    record.provider_call_id = response.get("id")
    if meta:
        details = meta.get("input_token_details") or {}
        record.input_tokens, record.output_tokens = int(meta.get("input_tokens") or 0), int(meta.get("output_tokens") or 0)
        record.cached_tokens = int(details.get("cache_read") or 0)
        record.cache_write_tokens = int(details.get("cache_creation") or 0)
        record.reasoning_tokens = int((meta.get("output_token_details") or {}).get("reasoning") or 0)
        record.cost_usd, record.cost_source = reply_cost(model, meta, response)


def reply_cost(model: str, meta: dict, response_metadata: dict) -> tuple[float, str]:
    """(cost, source). OpenRouter: the real charge it reports with the reply (`usage.cost`), source "provider".
    Otherwise, and if that is missing, an estimate from PRICES; OpenAI-style input counts include the cached tokens,
    so those are priced apart."""
    if provider() == "openrouter":
        charged = (response_metadata.get("token_usage") or {}).get("cost")
        if isinstance(charged, (int, float)) and not isinstance(charged, bool):
            return float(charged), "provider"
        details = meta.get("input_token_details") or {}
        read, write = int(details.get("cache_read") or 0), int(details.get("cache_creation") or 0)
        uncached = max(int(meta.get("input_tokens") or 0) - read - write, 0)
        return cost_of(model, uncached, int(meta.get("output_tokens") or 0), read, write), "estimate"
    return cost_of(model, int(meta.get("input_tokens") or 0), int(meta.get("output_tokens") or 0)), "estimate"


# ---------------------------------------------------------------- Claude (D-258)
# Strict structured outputs allow at most 24 optional and 16 union-typed fields per request (Anthropic docs,
# 2026-11-27). Schemas within that get constrained decoding; bigger ones (the planning designs and patches) are
# sent as a tool's input schema and checked with Pydantic, with the usual corrective retry.
STRICT_MAX_OPTIONAL, STRICT_MAX_UNIONS = 24, 16
ANSWER_TOOL = "answer"
_claude_client = None
# Schemas the API refused to compile although within the counts: measured 2026-11-27, IntakeOutput took 87 s and then
# "Schema is too complex" (a 2-minute first call after every restart). Any new one is added at run time as well.
_too_complex: set[str] = {"IntakeOutput"}


def schema_counts(schema: type[BaseModel]) -> tuple[int, int]:
    """(optional properties, union-typed properties) across the schema, each definition counted once."""
    js = schema.model_json_schema()
    defs, seen, counts = js.get("$defs", {}), set(), [0, 0]

    def visit(node):
        if not isinstance(node, dict):
            return
        if "$ref" in node:
            name = node["$ref"].split("/")[-1]
            if name not in seen:
                seen.add(name)
                visit(defs.get(name, {}))
            return
        required = set(node.get("required", []))
        for key, prop in node.get("properties", {}).items():
            counts[0] += key not in required
            counts[1] += "anyOf" in prop or isinstance(prop.get("type"), list)
            visit(prop)
        for key in ("items", "anyOf", "allOf"):
            sub = node.get(key)
            for part in sub if isinstance(sub, list) else [sub] if sub else []:
                visit(part)
        if isinstance(node.get("additionalProperties"), dict):
            visit(node["additionalProperties"])

    visit(js)
    return counts[0], counts[1]


def fits_strict(schema: type[BaseModel]) -> bool:
    optional, unions = schema_counts(schema)
    return optional <= STRICT_MAX_OPTIONAL and unions <= STRICT_MAX_UNIONS and schema.__name__ not in _too_complex


def _claude():
    global _claude_client
    if _claude_client is None:
        import anthropic          # imported here: only needed when Claude is the provider
        _claude_client = anthropic.Anthropic(api_key=api_key(), max_retries=0,   # retries are handled here
                                             timeout=CLAUDE_TIMEOUT_SECONDS)
    return _claude_client


def _claude_request(model: str, messages: list, task: str) -> dict:
    """The parts every Claude call shares. No temperature: Claude 5 models refuse it (400)."""
    system = "\n\n".join(m.content for m in messages if isinstance(m, SystemMessage))
    turns = [{"role": "user", "content": m.content} for m in messages if not isinstance(m, SystemMessage)]
    _, _, max_tokens, thinking_off = CLAUDE_TASKS.get(task, CLAUDE_TASKS["planning"])
    effort = effort_for(task)
    request = {"model": model, "max_tokens": max_tokens, "system": system, "messages": turns,
               "output_config": {"effort": effort}, "timeout": task_timeout(task),
               "extra_body": {"cache_control": {"type": "ephemeral"}}}   # long prompts reused across a run's calls
    if thinking_off and effort in ("low", "medium", "high"):
        if model.startswith("claude-sonnet"):
            request["thinking"] = {"type": "between_tools"}    # Sonnet 5.5 refuses "disabled"
        elif model.startswith("claude-haiku"):
            request["thinking"] = {"type": "disabled"}
    return request


def _count_claude(model: str, reply, record: CallRecord) -> None:
    u = reply.usage
    read, write = u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0
    record.input_tokens, record.output_tokens = u.input_tokens + read + write, u.output_tokens  # thinking is output
    record.cached_tokens, record.cache_write_tokens = read, write
    record.cost_usd = cost_of(model, u.input_tokens, u.output_tokens, read, write)
    record.model_used, record.provider_call_id = getattr(reply, "model", None), getattr(reply, "id", None)


def _claude_once(model: str, schema: type[T] | None, messages: list, task: str, record: CallRecord) -> dict:
    import anthropic
    request = _claude_request(model, messages, task)
    if schema is None:
        reply = _claude().messages.create(**request)
    elif fits_strict(schema):
        try:
            reply = _claude().messages.parse(**request, output_format=schema)
        except anthropic.BadRequestError as error:
            if "complex" not in str(error).lower():
                raise
            _too_complex.add(schema.__name__)              # e.g. the grammar is too large: use the checked way
            return _claude_once(model, schema, messages, task, record)
    else:
        request["system"] += f"\n\nAnswer only by calling the {ANSWER_TOOL} tool, with the whole answer."
        reply = _claude().messages.create(**request, tool_choice={"type": "auto"}, tools=[{
            "name": ANSWER_TOOL, "description": "Your whole answer, in the required structure.",
            "input_schema": schema.model_json_schema()}])
    _count_claude(model, reply, record)
    if reply.stop_reason == "refusal":
        category = getattr(getattr(reply, "stop_details", None), "category", None)
        raise ModelRefusedError(f"Claude declined the request ({category or 'no category'})")
    cut = reply.stop_reason == "max_tokens"
    if schema is None:
        return {"raw": reply, "parsed": "".join(b.text for b in reply.content if b.type == "text")}
    if cut:
        return {"raw": reply, "parsed": None, "parsing_error": "the answer was cut off before it ended; answer more briefly"}
    if hasattr(reply, "parsed_output"):
        return {"raw": reply, "parsed": reply.parsed_output,
                "parsing_error": None if reply.parsed_output is not None else "no structured output returned"}
    called = next((b.input for b in reply.content if b.type == "tool_use" and b.name == ANSWER_TOOL), None)
    if called is None:
        return {"raw": reply, "parsed": None, "parsing_error": f"you did not call the {ANSWER_TOOL} tool"}
    try:
        return {"raw": reply, "parsed": schema.model_validate(called), "parsing_error": None}
    except ValueError as error:
        return {"raw": reply, "parsed": None, "parsing_error": str(error)}


def _invoke_with_retries(schema: type[T] | None, messages: list, task: str, usage: CallUsage) -> dict:
    """Primary model: up to 3 attempts while errors are transient. Then the fallback model once."""
    primary = model_for(task)
    last_error: Exception | None = None

    for attempt in range(len(_BACKOFF_SECONDS) + 1):
        if attempt:
            _wait_before_retry(attempt, last_error)
        try:
            return _invoke_once(primary, schema, messages, usage, task, attempt + 1)
        except Exception as error:  # provider SDKs raise many types; classified by _is_transient
            last_error = error
            if not _is_transient(error) or not _stay_on_model(attempt, error):
                break  # bad request, auth or unknown model, or a throttled model tried twice: go to the fallback

    fallback = _fallback_model(task)
    if fallback and fallback != primary:
        try:
            return _invoke_once(fallback, schema, messages, usage, task, 1, is_fallback=True)
        except Exception as error:
            last_error = error

    raise ModelCallError(f"{type(last_error).__name__}: {last_error}") from last_error


# ---------------------------------------------------------------- spend the saved run does not know (KI-45, D-404)
_unsaved_spend: contextvars.ContextVar[float] = contextvars.ContextVar("forge_unsaved_spend", default=0.0)


@contextmanager
def counting_unsaved_spend(amount_usd: float) -> Iterator[None]:
    """Calls made inside this block see `amount_usd` less budget. The API layer passes what a paused run's failed step
    spent: those calls are in llm_calls, but the step's state was never saved, so the run's own total misses them."""
    token = _unsaved_spend.set(max(float(amount_usd or 0.0), 0.0))
    try:
        yield
    finally:
        _unsaved_spend.reset(token)


def _left(budget_usd: float | None) -> float | None:
    return None if budget_usd is None else budget_usd - _unsaved_spend.get()


# ---------------------------------------------------------------- reply cache for fix calls (D-404)
# A fix round or a plan change asked again with the very same input (a retried step, a resumed run, the same change
# twice) gets the earlier answer for free. Only fix tasks: a first design should be free to differ between runs.
# REPLY_CACHE=off turns it off.
_REPLY_CACHE_TASKS = {"planning_fix", "frontend_fix"}
_REPLY_CACHE: dict[str, tuple[float, object]] = {}
_REPLY_CACHE_LOCK = threading.Lock()
_REPLY_CACHE_MAX = 128


def _reply_key(task: str, kind: str, system: str, user: str) -> str | None:
    if task not in _REPLY_CACHE_TASKS or os.getenv("REPLY_CACHE", "on").strip().lower() in ("off", "0", "false"):
        return None
    parts = [provider(), model_for(task), effort_for(task), task, kind, system, user]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _reply_get(key: str | None, task: str):
    if not key:
        return None
    with _REPLY_CACHE_LOCK:
        hit = _REPLY_CACHE.get(key)
        if hit is not None and time.time() - hit[0] > _AGENT_CACHE_TTL_SECONDS:
            _REPLY_CACHE.pop(key, None)
            hit = None
    if hit is None:
        return None
    record = _new_record(model_for(task), task)
    record.model_used, record.input_tokens, record.output_tokens = "cache", 0, 0
    record.finished_at = datetime.now(timezone.utc)
    _emit(record)
    return hit[1]


def _reply_put(key: str | None, value) -> None:
    if not key:
        return
    with _REPLY_CACHE_LOCK:
        if len(_REPLY_CACHE) >= _REPLY_CACHE_MAX:
            _REPLY_CACHE.pop(min(_REPLY_CACHE, key=lambda k: _REPLY_CACHE[k][0]))
        _REPLY_CACHE[key] = (time.time(), value)


def call_structured(task: str, schema: type[T], system: str, user: str,
                    budget_usd: float | None = None) -> tuple[T, CallUsage]:
    """
    Ask the model for output matching `schema`. Raises ModelCallError (provider failure),
    InvalidOutputError (schema not met after one corrective retry) or BudgetExceededError (`budget_usd`,
    what the run may still spend, is used up).
    """
    budget_usd = _left(budget_usd)
    if budget_usd is not None and budget_usd <= 0:
        raise _budget_blocked(task)
    key = _reply_key(task, schema.__name__, system, user)
    if (cached := _reply_get(key, task)) is not None:
        return schema.model_validate(cached), CallUsage()
    usage = CallUsage()
    try:
        result, usage = _structured(task, schema, system, user, usage)
    except ModelCallError as error:
        error.usage = usage             # spent before it failed: still billed, still counted (D-273)
        raise
    if isinstance(result, BaseModel):
        _reply_put(key, result.model_dump(mode="json"))
    return result, usage


def call_vision(task: str, schema: type[T], system: str, user: str, images: list[bytes],
                budget_usd: float | None = None) -> tuple[T, CallUsage]:
    """`call_structured` with PNG pictures after the text (the QA judge reads screenshots). The pictures go as data
    URLs in the OpenAI message format, which OpenRouter and the Google clients accept.
    shortcut: not for LLM_PROVIDER=claude (its request builder takes text only); add image blocks there when needed."""
    import base64
    if provider() == "claude":
        raise ModelCallError("picture input is not set up for the Claude provider")
    budget_usd = _left(budget_usd)
    if budget_usd is not None and budget_usd <= 0:
        raise _budget_blocked(task)
    content: list = [{"type": "text", "text": user}]
    content += [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(i).decode()}}
                for i in images]
    usage = CallUsage()
    try:
        return _invoke_with_retries(schema, [SystemMessage(content=system), HumanMessage(content=content)], task, usage)["parsed"], usage
    except ModelCallError as error:
        error.usage = usage
        raise


def _budget_blocked(task: str) -> BudgetExceededError:
    """The call was not sent: the run's budget is used up. Recorded too, so a run's records show why it stopped."""
    record = _new_record(model_for(task), task)
    record.status, record.error, record.finished_at = "budget_blocked", SPENDING_LIMIT, record.started_at
    _emit(record)
    return BudgetExceededError(SPENDING_LIMIT)


def _structured(task: str, schema: type[T], system: str, user: str, usage: CallUsage) -> tuple[T, CallUsage]:
    messages = [SystemMessage(content=system), HumanMessage(content=user)]
    result = _invoke_with_retries(schema, messages, task, usage)

    if result.get("parsed") is None:
        error = result.get("parsing_error") or "no structured output returned"
        retry_messages = messages + [HumanMessage(content=(
            "Your previous answer did not match the required JSON schema. "
            f"Error: {str(error)[:500]}. Answer again using exactly the schema."
        ))]
        result = _invoke_with_retries(schema, retry_messages, task, usage)
        if result.get("parsed") is None:
            raise InvalidOutputError(f"invalid structured output: {str(result.get('parsing_error'))[:300]}")

    return result["parsed"], usage


# ---------------------------------------------------------------- agent turns with tools (forge-chatbot Day 2)
@dataclass
class ToolSpec:
    """A tool the model may call. `args` is the Pydantic model of its arguments: it gives the model the JSON schema
    and checks what the model sends before the tool runs."""
    name: str
    description: str
    args: type[BaseModel]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class ToolResult:
    """What a tool tells the model. `ends_turn`: the turn stops after this tool (the message for the owner is ready)."""
    content: str
    ends_turn: bool = False


@dataclass
class AgentMessage:
    """One message of an agent conversation, the same for every provider. `raw` is the provider's own reply, kept so
    the next step can send it back untouched (Claude's thinking blocks must be returned as they came)."""
    role: str                                   # user | assistant | tool
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None
    raw: object = None


@dataclass
class AgentReply:
    text: str
    tool_calls: list[ToolCall]
    raw: object = None
    truncated: bool = False                     # the reply hit the output limit before it ended


@dataclass
class AgentTurn:
    """What one turn did. stopped_by: tool (a tool ended the turn: `ender`), text (the model answered without a tool),
    step_limit or budget (code stopped it). `messages` are the ones this turn added, to keep in the chat."""
    messages: list[AgentMessage]
    stopped_by: str
    ender: str | None
    text: str
    steps: int
    usage: CallUsage


def _tool_schema(tool: ToolSpec) -> dict:
    return tool.args.model_json_schema()


def to_langchain_messages(system: str, messages: list[AgentMessage]) -> list:
    """Agent messages as LangChain messages (OpenRouter, Vertex, AI Studio)."""
    from langchain_core.messages import AIMessage, ToolMessage
    out: list = [SystemMessage(content=system)]
    for m in messages:
        if m.role == "user":
            out.append(HumanMessage(content=m.content))
        elif m.role == "assistant":
            out.append(m.raw if isinstance(m.raw, AIMessage) else AIMessage(
                content=m.content, tool_calls=[{"id": c.id, "name": c.name, "args": c.arguments, "type": "tool_call"}
                                                for c in m.tool_calls]))
        else:
            out.append(ToolMessage(content=m.content, tool_call_id=m.tool_call_id or "", name=m.name))
    return out


def to_claude_messages(messages: list[AgentMessage]) -> list[dict]:
    """Agent messages for the Claude API: tool results go back in one user message after the assistant's tool calls."""
    out: list[dict] = []
    for m in messages:
        if m.role == "user":
            out.append({"role": "user", "content": m.content})
        elif m.role == "assistant":
            blocks = m.raw if isinstance(m.raw, list) and m.raw else (
                ([{"type": "text", "text": m.content}] if m.content else [])
                + [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m.tool_calls])
            out.append({"role": "assistant", "content": blocks})
        else:
            block = {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
    return out


# Words of the agent's reply as they arrive (D-336): run_agent_turn sets (tool name, argument, callback); the step then
# streams and sends the text so far of that one argument (ask_owner's message), or plain text before any tool call.
_AGENT_STREAM: contextvars.ContextVar[tuple[str, str, Callable[[str], None]] | None] = contextvars.ContextVar(
    "agent_stream", default=None)
_JSON_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


def partial_json_string(text: str, key: str) -> str | None:
    """The value of string `key` in JSON that may still be arriving: '{"message": "Hel' gives 'Hel'. None until the
    value starts. An escape cut in half is left out until its rest arrives."""
    match = re.search(r'"' + re.escape(key) + r'"\s*:\s*"', text)
    if not match:
        return None
    out, i = [], match.end()
    while i < len(text):
        ch = text[i]
        if ch == '"':
            break
        if ch == "\\":
            if i + 1 >= len(text):
                break
            nxt = text[i + 1]
            if nxt == "u":
                if i + 6 > len(text):
                    break
                try:
                    out.append(chr(int(text[i + 2:i + 6], 16)))
                except ValueError:
                    pass
                i += 6
                continue
            out.append(_JSON_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _stream_agent_reply(llm, messages: list, target: tuple[str, str, Callable[[str], None]]):
    """Stream one step and send the reply's words as they come; returns the whole message, as invoke would."""
    tool_name, key, on_text = target
    whole, args, names, shown = None, {}, {}, ""
    for chunk in llm.stream(messages):
        whole = chunk if whole is None else whole + chunk
        for part in getattr(chunk, "tool_call_chunks", None) or []:
            n = part.get("index") or 0
            names[n] = names.get(n) or part.get("name") or ""
            args[n] = args.get(n, "") + (part.get("args") or "")
        if names:
            text = next((partial_json_string(args[n], key) for n in sorted(names) if names[n] == tool_name), None)
        else:
            text = whole.text if whole is not None else ""
        if text and text != shown:
            shown = text
            try:
                on_text(text)
            except Exception:                            # the screen going away never stops the reply
                pass
    if whole is None:
        raise RuntimeError("the model sent an empty stream")
    return whole


def _langchain_agent_once(model: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str,
                          record: CallRecord) -> AgentReply:
    llm = _llm(model, task).bind_tools([{"type": "function", "function": {
        "name": t.name, "description": t.description, "parameters": _tool_schema(t)}} for t in tools])
    target = _AGENT_STREAM.get()
    prepared = to_langchain_messages(system, messages)
    raw = _stream_agent_reply(llm, prepared, target) if target else llm.invoke(prepared)
    _fill_langchain_record(model, raw, record)
    calls = [ToolCall(id=str(c.get("id") or f"call_{n}"), name=c["name"], arguments=c.get("args") or {})
             for n, c in enumerate(getattr(raw, "tool_calls", None) or [])]
    cut = (getattr(raw, "response_metadata", None) or {}).get("finish_reason") == "length"
    return AgentReply(text=raw.text or "", tool_calls=calls, raw=raw, truncated=cut)


def _claude_agent_once(model: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str,
                       record: CallRecord) -> AgentReply:
    request = _claude_request(model, [SystemMessage(content=system)], task)
    request["messages"] = to_claude_messages(messages)
    reply = _claude().messages.create(**request, tool_choice={"type": "auto"}, tools=[
        {"name": t.name, "description": t.description, "input_schema": _tool_schema(t)} for t in tools])
    _count_claude(model, reply, record)
    if reply.stop_reason == "refusal":
        category = getattr(getattr(reply, "stop_details", None), "category", None)
        raise ModelRefusedError(f"Claude declined the request ({category or 'no category'})")
    calls = [ToolCall(id=b.id, name=b.name, arguments=dict(b.input or {})) for b in reply.content if b.type == "tool_use"]
    text = "".join(b.text for b in reply.content if b.type == "text")
    return AgentReply(text=text, tool_calls=calls, raw=list(reply.content), truncated=reply.stop_reason == "max_tokens")


def _agent_once(model: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str, usage: CallUsage,
                attempt: int = 1, is_fallback: bool = False) -> AgentReply:
    """One step's attempt. Like `_invoke_once`: whatever happens it is added to `usage` and handed to the recorder."""
    record = _new_record(model, task, attempt, is_fallback)
    started = time.perf_counter()
    try:
        once = _claude_agent_once if provider() == "claude" else _langchain_agent_once
        return once(model, system, messages, tools, task, record)
    except Exception as error:
        record.status = "refused" if isinstance(error, ModelRefusedError) else "error"
        record.error = _short(error)
        raise
    finally:
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        record.finished_at = datetime.now(timezone.utc)
        usage.add(record)
        _emit(record)


# An identical step is answered from memory (D-330). The key is everything the model sees: provider, model, thinking
# setting, the instructions (which carry the draft), the messages with their tool calls and results, and the tools. The
# same input gives the same answer (temperature 0), so a repeat costs no tokens and no wait. Only whole-input matches
# hit; nothing is guessed from similar words. Kept in this process only, for a day, at most 256 entries, never written
# anywhere. AGENT_CACHE=off turns it off. Tool calls in a cached answer still go through the checking code every time.
_AGENT_CACHE: dict[str, tuple[float, AgentReply]] = {}
_AGENT_CACHE_TTL_SECONDS = 24 * 3600
_AGENT_CACHE_MAX = 256


def _agent_cache_key(model: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str) -> str | None:
    if task != "clarification_chat" or os.getenv("AGENT_CACHE", "on").strip().lower() in ("off", "0", "false"):
        return None
    parts = [provider(), model, str(chat_thinking_level()), system,
             [[m.role, m.content, m.name, [[c.name, c.arguments] for c in m.tool_calls]] for m in messages],
             [[t.name, t.description] for t in tools]]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def _agent_cache_get(key: str | None) -> AgentReply | None:
    hit = _AGENT_CACHE.get(key) if key else None
    if hit is None:
        return None
    if time.time() - hit[0] > _AGENT_CACHE_TTL_SECONDS:
        _AGENT_CACHE.pop(key, None)
        return None
    return hit[1]


def _agent_cache_put(key: str | None, reply: AgentReply) -> None:
    if not key or reply.truncated:
        return
    if len(_AGENT_CACHE) >= _AGENT_CACHE_MAX:
        _AGENT_CACHE.pop(min(_AGENT_CACHE, key=lambda k: _AGENT_CACHE[k][0]))
    _AGENT_CACHE[key] = (time.time(), reply)


def _agent_step(system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str, usage: CallUsage) -> AgentReply:
    """Primary model up to 3 attempts while errors are transient, then the fallback model once (as `_invoke_with_retries`)."""
    primary = model_for(task)
    key = _agent_cache_key(primary, system, messages, tools, task)
    if (cached := _agent_cache_get(key)) is not None:
        record = _new_record(primary, task)
        record.model_used, record.input_tokens, record.output_tokens = "cache", 0, 0     # a free call; the table allows only provider|estimate
        record.finished_at = datetime.now(timezone.utc)
        usage.add(record)
        _emit(record)
        return cached
    reply = _agent_step_uncached(primary, system, messages, tools, task, usage)
    _agent_cache_put(key, reply)
    return reply


def _agent_step_uncached(primary: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec], task: str,
                         usage: CallUsage) -> AgentReply:
    last_error: Exception | None = None
    for attempt in range(len(_BACKOFF_SECONDS) + 1):
        if attempt:
            _wait_before_retry(attempt, last_error)
        try:
            return _agent_once(primary, system, messages, tools, task, usage, attempt + 1)
        except Exception as error:
            last_error = error
            if not _is_transient(error) or not _stay_on_model(attempt, error):
                break
    fallback = _fallback_model(task)
    if fallback and fallback != primary:
        try:
            return _agent_once(fallback, system, messages, tools, task, usage, 1, is_fallback=True)
        except Exception as error:
            last_error = error
    raise ModelCallError(f"{type(last_error).__name__}: {last_error}") from last_error


ALONE_NOTE = ("Not run: this tool must be alone in its step, so it waited for the other tools. Read their answers, "
              "then call it again by itself.")
TOO_LONG_NOTE = "Your last message was cut off because it was too long. Say it again more briefly."


LAST_STEP_NOTE = ("This is your last step for this message. Use one of these tools now: {tools}. If something is "
                  "still unclear or was refused, tell the owner plainly what you have and ask one short question.")
REPEAT_NOTE = ("Not run again: you already made this exact call in this turn. Its answer was: {answer} "
               "Do something different, or tell the owner and ask.")


def run_agent_turn(task: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec],
                   run_tool: Callable[[str, BaseModel], ToolResult], max_steps: int = 8,
                   budget_usd: float | None = None, last_step_tools: set[str] | None = None,
                   stream_to: tuple[str, str, Callable[[str], None]] | None = None,
                   ender_shares_step: bool = False, on_step: Callable[[int], None] | None = None) -> AgentTurn:
    """
    One turn of a conversation with tools: the model answers, calls tools, sees their results, and so on until a tool
    ends the turn, it answers without a tool, or code stops it (`max_steps`; `budget_usd`, what the run may still
    spend). `messages` are the chat so far; the turn does not change that list: `AgentTurn.messages` are the ones it
    added.

    Code stays in charge of the tools: unknown tool names and arguments that do not match the tool's Pydantic model
    come back to the model as the tool's answer (it can correct itself inside the step limit); a tool that raises
    gives the model a plain failure. A ModelCallError raised by a tool (it may call a model itself) or by a step
    (provider failure, after retries and the fallback) is not caught: `error.usage` holds what was spent, and the
    caller must drop what the tools changed, because the turn will be run again from the saved chat.

    Two guards keep a turn from running out of steps with nothing said (D-335): the same tool call with the same
    arguments is not run twice in one turn (the model is told its earlier answer instead; tools that end the turn
    are exempt, their checks may pass on a second try), and on the last step only
    `last_step_tools` (the tools that end a turn) are offered, with a note that this is the last step.

    `stream_to` = (tool, argument, callback): the words of that tool argument (the message to the owner) are sent to
    the callback as the model writes them (D-336). A step answered from the cache is not streamed.

    `ender_shares_step` (D-467, Plan B): a turn-ending tool called together with others runs last in the same step
    instead of being held for the next step, so a typical owner message costs one request. The caller's tool decides
    whether it may end the turn after what the others answered. `on_step(n)` is called before step n's tools run.
    """
    token = _AGENT_STREAM.set(stream_to)
    try:
        return _run_agent_turn(task, system, messages, tools, run_tool, max_steps, _left(budget_usd), last_step_tools,
                               ender_shares_step, on_step)
    finally:
        _AGENT_STREAM.reset(token)


def _run_agent_turn(task: str, system: str, messages: list[AgentMessage], tools: list[ToolSpec],
                    run_tool: Callable[[str, BaseModel], ToolResult], max_steps: int, budget_usd: float | None,
                    last_step_tools: set[str] | None, ender_shares_step: bool = False,
                    on_step: Callable[[int], None] | None = None) -> AgentTurn:
    by_name = {t.name: t for t in tools}
    usage, added = CallUsage(), []
    answered: dict[str, str] = {}                       # (tool, arguments) -> what it answered, this turn
    ender, text, stopped, steps = None, "", "step_limit", 0
    for steps in range(1, max_steps + 1):
        if budget_usd is not None and budget_usd - usage.cost_usd <= 0:
            _budget_blocked(task)                          # recorded as budget_blocked; not raised: the turn ends
            stopped, steps = "budget", steps - 1
            break
        offered = tools
        if last_step_tools and steps == max_steps and max_steps > 1:
            offered = [t for t in tools if t.name in last_step_tools] or tools
            added.append(AgentMessage(role="user", content=LAST_STEP_NOTE.format(tools=", ".join(t.name for t in offered))))
        try:
            reply = _agent_step(system, messages + added, offered, task, usage)
        except ModelCallError as error:
            error.usage = usage
            raise
        added.append(AgentMessage(role="assistant", content=reply.text, tool_calls=reply.tool_calls, raw=reply.raw))
        if not reply.tool_calls:
            if reply.truncated:                         # cut off: ask again, briefly (it counts as a step)
                added.append(AgentMessage(role="user", content=TOO_LONG_NOTE))
                continue
            stopped, text = "text", reply.text
            break
        ended = False
        calls = reply.tool_calls
        if on_step:
            on_step(steps)
        if last_step_tools and len(calls) > 1 and any(c.name in last_step_tools for c in calls):
            # an ending tool goes alone in its step (D-343): the others run first and the ending tool waits, because
            # what the owner reads may depend on what those answered ("Not saved ...")
            calls = [c for c in calls if c.name not in last_step_tools] + [c for c in calls if c.name in last_step_tools]
            held = set() if ender_shares_step else {c.id for c in calls if c.name in last_step_tools}
        else:
            held = set()
        for call in calls:
            if call.id in held and len(calls) > len(held):
                added.append(AgentMessage(role="tool", tool_call_id=call.id, name=call.name, content=ALONE_NOTE))
                continue
            if ended:                                    # the turn is over: later calls of the same batch are not run
                added.append(AgentMessage(role="tool", content="Not run: the turn had already ended.",
                                          tool_call_id=call.id, name=call.name))
                continue
            key = f"{call.name}:{json.dumps(call.arguments, sort_keys=True, default=str)}"
            if key in answered and call.name not in (last_step_tools or ()):   # a repeat: the model reads its first answer
                added.append(AgentMessage(role="tool", tool_call_id=call.id, name=call.name,
                                          content=REPEAT_NOTE.format(answer=answered[key])))
                continue
            try:
                result = _run_tool(by_name, run_tool, call)
            except ModelCallError as error:              # a tool that called a model: add its spending to the turn's
                inner = getattr(error, "usage", None)
                if inner:
                    usage.calls += inner.calls
                    usage.prompt_tokens += inner.prompt_tokens
                    usage.completion_tokens += inner.completion_tokens
                    usage.unknown_token_calls += inner.unknown_token_calls
                    usage.latency_ms += inner.latency_ms
                    usage.cost_usd += inner.cost_usd
                    usage.models += inner.models
                error.usage = usage
                raise
            added.append(AgentMessage(role="tool", content=result.content, tool_call_id=call.id, name=call.name))
            answered[key] = result.content
            if result.ends_turn:
                ended, ender = True, call.name
        if ended:
            stopped = "tool"
            break
    return AgentTurn(messages=added, stopped_by=stopped, ender=ender, text=text, steps=steps, usage=usage)


def _run_tool(by_name: dict[str, ToolSpec], run_tool: Callable[[str, BaseModel], ToolResult], call: ToolCall) -> ToolResult:
    spec = by_name.get(call.name)
    if spec is None:
        return ToolResult(f"There is no tool called {call.name}. Use one of: {', '.join(by_name)}.")
    try:
        args = spec.args.model_validate(call.arguments)
    except ValueError as error:                          # pydantic's ValidationError is a ValueError
        return ToolResult(f"The arguments of {call.name} are not valid: {str(error)[:600]}")
    try:
        return run_tool(call.name, args)
    except ModelCallError:
        raise
    except Exception:
        logger.exception("Agent tool %s failed", call.name)
        return ToolResult(f"The tool {call.name} failed. Try another way, or ask the owner.")


# ---------------------------------------------------------------- file-output mode (Phase 3, D-228)
_FILE_BLOCK = re.compile(r'<file path="(?P<path>[^"]+)">\n?(?P<body>.*?)\n?</file>', re.DOTALL)
FILE_FORMAT = ('Answer with the files only, each as <file path="relative/path.tsx">...the whole file...</file>. '
               "No other text and no Markdown code fences.")


def parse_files(text: str) -> dict[str, str]:
    """`<file path="...">` blocks -> {path: content}. Paths must be relative and stay inside the site."""
    files = {}
    for m in _FILE_BLOCK.finditer(text):
        path = m["path"].strip().replace("\\", "/")
        if path.startswith("/") or ".." in path.split("/") or not path:
            raise ValueError(f"file path not allowed: {path!r}")
        body = re.sub(r"^```\w*\n|\n```\s*$", "", m["body"])    # a fence the model added anyway
        files[path] = body if body.endswith("\n") else body + "\n"
    if not files:
        raise ValueError('no <file path="..."> block found')
    return files


def call_files(task: str, system: str, user: str, budget_usd: float | None = None) -> tuple[dict[str, str], CallUsage]:
    """Ask for whole files as `<file path="...">` blocks (code is written more reliably as plain text than inside
    JSON; Bolt and Lovable use the same pattern). One corrective retry when no valid block comes back."""
    budget_usd = _left(budget_usd)
    if budget_usd is not None and budget_usd <= 0:
        raise _budget_blocked(task)
    key = _reply_key(task, "files", system, user)
    if (cached := _reply_get(key, task)) is not None:
        return dict(cached), CallUsage()
    usage = CallUsage()
    try:
        files, usage = _files(task, system, user, usage)
    except ModelCallError as error:
        error.usage = usage
        raise
    if isinstance(files, dict):
        _reply_put(key, dict(files))
    return files, usage


def call_text(task: str, system: str, user: str, budget_usd: float | None = None) -> tuple[str, CallUsage]:
    """A plain-text reply (patch blocks for a customised component, D-285). No retry here: the caller applies the
    patch, and a refused patch is a round of its own."""
    budget_usd = _left(budget_usd)
    if budget_usd is not None and budget_usd <= 0:
        raise _budget_blocked(task)
    usage = CallUsage()
    try:
        return _invoke_with_retries(None, [SystemMessage(content=system), HumanMessage(content=user)], task, usage)["parsed"], usage
    except ModelCallError as error:
        error.usage = usage
        raise


def _files(task: str, system: str, user: str, usage: CallUsage) -> tuple[dict[str, str], CallUsage]:
    messages = [SystemMessage(content=f"{system}\n\n{FILE_FORMAT}"), HumanMessage(content=user)]
    text = _invoke_with_retries(None, messages, task, usage)["parsed"]
    try:
        return parse_files(text), usage
    except ValueError as error:
        retry = messages + [HumanMessage(content=f"Your answer could not be read: {error}. {FILE_FORMAT}")]
        text = _invoke_with_retries(None, retry, task, usage)["parsed"]
        try:
            return parse_files(text), usage
        except ValueError as again:
            raise InvalidOutputError(f"no usable files: {again}") from again


RESERVE_PER_CALL_USD = 0.05          # PLACEHOLDER: held back for each call still running (a custom part on Pro ~ $0.04)
CLAUDE_RESERVE_PER_CALL_USD = 0.15   # a custom part on Sonnet 5.5 at high effort, estimated ~$0.13 (D-258); OpenRouter too


def reserve_per_call() -> float:
    return CLAUDE_RESERVE_PER_CALL_USD if provider() in ("claude", "openrouter") else RESERVE_PER_CALL_USD
MAX_PARALLEL_CALLS = 3               # D-228


def call_files_parallel(jobs: list[tuple[str, str, str]], budget_usd: float,
                        max_parallel: int = MAX_PARALLEL_CALLS) -> list[tuple[dict[str, str] | Exception, CallUsage]]:
    """Several file calls (task, system, user) at once, at most `max_parallel`. The spending cap counts the calls
    still running: each call holds RESERVE_PER_CALL_USD until it ends and then pays its real cost, so parallel
    calls cannot overshoot the budget (D-216, D-228). Results keep the jobs' order; a failed job gives its error."""
    lock, left, reserve = threading.Lock(), [_left(budget_usd)], reserve_per_call()

    def one(job):
        with lock:
            if left[0] - reserve < 0:
                return _budget_blocked(job[0]), CallUsage()
            left[0] -= reserve
        usage = CallUsage()
        try:
            files, usage = call_files(*job)
            return files, usage
        except Exception as error:      # one part failing must not stop the others (fallback section, D-230)
            usage = usage_of(error)
            return error, usage
        finally:
            with lock:
                left[0] += reserve - usage.cost_usd

    # each job runs in a copy of this (the caller's) context, so the run's recorder and step reach the pool's threads
    contexts = [contextvars.copy_context() for _ in jobs]
    with ThreadPoolExecutor(max_workers=max_parallel) as pool:
        return list(pool.map(lambda context, job: context.run(one, job), contexts, jobs))
