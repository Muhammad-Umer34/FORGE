"""Unit tests for the gateway's provider choice (D-184). No network: the client is only built."""
import pytest

from agents import gateway


@pytest.fixture
def env(monkeypatch):
    for name in ("LLM_PROVIDER", "VERTEX_API_KEY", "VERTEX_PROJECT", "VERTEX_LOCATION", "STUDIO_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "CLAUDE_API_KEY",
                 "CLAUDE_PLANNING_MODEL", "CLAUDE_PLANNING_EFFORT", "CLAUDE_FALLBACK_MODEL", "OPENROUTER_API_KEY",
                 "OPEN_ROUTER_API_KEY", "OPENROUTER_PLANNING_MODEL", "OPENROUTER_CLARIFICATION_FALLBACK",
                 "OPENROUTER_FRONTEND_CUSTOM_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_vertex_is_used_when_its_key_exists(env):
    env.setenv("VERTEX_API_KEY", "vertex-key")
    env.setenv("STUDIO_API_KEY", "studio-key")
    assert gateway.provider() == "vertex"
    assert gateway.api_key() == "vertex-key"


def test_ai_studio_without_a_vertex_key(env):
    env.setenv("STUDIO_API_KEY", "studio-key")
    assert gateway.provider() == "studio"
    assert gateway.api_key() == "studio-key"


@pytest.mark.parametrize("choice, expected_key", [("studio", "studio-key"), ("VERTEX", "vertex-key")])
def test_llm_provider_setting_wins(env, choice, expected_key):
    env.setenv("VERTEX_API_KEY", "vertex-key")
    env.setenv("STUDIO_API_KEY", "studio-key")
    env.setenv("LLM_PROVIDER", choice)
    assert gateway.api_key() == expected_key


def test_unknown_setting_falls_back_to_the_key_rule(env):
    env.setenv("VERTEX_API_KEY", "vertex-key")
    env.setenv("LLM_PROVIDER", "something-else")
    assert gateway.provider() == "vertex"


@pytest.mark.parametrize("vertex_key, expect_vertex", [("vertex-key", True), (None, False)])
def test_client_is_built_for_the_chosen_provider(env, vertex_key, expect_vertex):
    env.setenv("STUDIO_API_KEY", "studio-key")
    if vertex_key:
        env.setenv("VERTEX_API_KEY", vertex_key)
    client = gateway._llm("gemini-3.1-flash-lite")
    assert client.vertexai is expect_vertex
    assert client.google_api_key.get_secret_value() == (vertex_key or "studio-key")


@pytest.mark.parametrize("variable", ["GEMINI_API_KEY", "GOOGLE_API_KEY"])
def test_vertex_refuses_a_key_the_sdk_would_pick_up_instead(env, variable):
    env.setenv("VERTEX_API_KEY", "vertex-key")
    env.setenv(variable, "old-studio-key")
    with pytest.raises(gateway.ModelCallError, match="STUDIO_API_KEY"):
        gateway._llm("gemini-3.1-flash-lite")


def test_vertex_client_uses_the_vertex_key(env):
    env.setenv("VERTEX_API_KEY", "vertex-key")
    client = gateway._llm("gemini-3.1-flash-lite")
    assert client.client._api_client.vertexai is True
    assert client.client._api_client.api_key == "vertex-key"  # what the SDK really sends


# ---------------------------------------------------------------- Vertex AI with Google login (ADC)
def test_vertex_with_adc_is_used_when_a_project_is_set_and_there_is_no_key(env):
    env.setenv("VERTEX_PROJECT", "my-project")
    assert gateway.provider() == "vertex" and gateway.vertex_adc_project() == "my-project"
    env.setenv("VERTEX_API_KEY", "vertex-key")            # a key wins: the old express mode
    assert gateway.vertex_adc_project() == ""


def test_adc_client_gets_project_and_location_and_no_key(env, monkeypatch):
    import langchain_google_genai
    seen = {}
    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", lambda **kw: seen.update(kw) or object())
    env.setenv("VERTEX_PROJECT", "my-project")
    gateway._llm("gemini-4-hydrogen")
    assert seen["project"] == "my-project" and seen["location"] == "global" and seen["vertexai"] is True
    assert "google_api_key" not in seen and seen["model"] == "gemini-4-hydrogen"
    env.setenv("VERTEX_LOCATION", "us-central1")
    gateway._llm("gemini-4-hydrogen")
    assert seen["location"] == "us-central1"


def test_adc_refuses_a_key_the_sdk_would_pick_up_instead(env):
    env.setenv("VERTEX_PROJECT", "my-project")
    env.setenv("GEMINI_API_KEY", "old-studio-key")
    with pytest.raises(gateway.ModelCallError, match="Google login"):
        gateway._llm("gemini-4-hydrogen")


def test_the_chat_agent_step_runs_on_vertex_with_adc(env, monkeypatch):
    """Function calling goes through LangChain's bind_tools for every Gemini provider: the tool calls come back as ToolCalls."""
    from langchain_core.messages import AIMessage
    from pydantic import BaseModel

    class Say(BaseModel):
        message: str

    class Fake:
        def bind_tools(self, tools):
            assert tools[0]["function"]["name"] == "say"
            return self

        def invoke(self, messages):
            return AIMessage(content="", tool_calls=[{"id": "c1", "name": "say", "args": {"message": "hi"}, "type": "tool_call"}],
                             usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})

    monkeypatch.setattr(gateway, "_llm", lambda model, task="planning": Fake())
    env.setenv("VERTEX_PROJECT", "my-project")
    turn = gateway.run_agent_turn("clarification_chat", "sys", [gateway.AgentMessage(role="user", content="hello")],
                                  [gateway.ToolSpec("say", "Say something.", Say)],
                                  lambda name, args: gateway.ToolResult("sent", ends_turn=True), max_steps=2)
    assert turn.stopped_by == "tool" and turn.ender == "say" and turn.usage.calls == 1


def test_all_chat_tools_convert_to_gemini_function_declarations():
    """Gemini is strict about JSON schemas (no $defs, no free anyOf): the chat's 22 tools must convert without a call."""
    from langchain_google_genai import _function_utils as fu
    from agents.catalogue import load_catalogue
    from agents.clarification.slots import init_slots
    from agents.clarification.tools import Toolbox
    from agents.state import ClarificationState, Limits
    box = Toolbox(ClarificationState(slots=init_slots()), load_catalogue(), Limits(), "x")
    tools = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": gateway._tool_schema(t)}}
             for t in box.specs()]
    declared = fu.convert_to_genai_function_declarations(tools)[0].function_declarations
    assert [d.name for d in declared] == [t["function"]["name"] for t in tools] and len(declared) == 7


def test_the_new_gemini_models_have_their_own_prices():
    assert gateway.cost_of("gemini-4-hydrogen", 1_000_000, 100_000) == pytest.approx(1.50 + 0.75)
    assert gateway.cost_of("gemini-3.5-flash-lite", 1_000_000, 100_000) == pytest.approx(0.30 + 0.25)
    assert gateway.cost_of("gemini-3.1-flash-lite", 1_000_000, 0) == pytest.approx(0.25)


# ---------------------------------------------------------------- cost and budget (D-216)
def test_cost_uses_the_price_table_and_prices_unknown_models_high():
    assert gateway.cost_of("gemini-2.5-pro", 1_000_000, 100_000) == pytest.approx(1.25 + 1.00)
    assert gateway.cost_of("gemini-3.8-flash", 2_000, 1_000) == pytest.approx((2_000 * 0.75 + 1_000 * 3.75) / 1e6)
    assert gateway.cost_of("some-new-model", 1_000_000, 0) == gateway.cost_of("claude-fable-5-2", 1_000_000, 0)
    # Claude: cache reads at 0.05x and 5-minute writes at 1.25x of Sonnet's input price
    assert gateway.cost_of("claude-sonnet-5-5", 1_000, 2_000, cache_read=10_000, cache_write=4_000) == pytest.approx(
        ((1_000 + 10_000 * 0.05 + 4_000 * 1.25) * 2.0 + 2_000 * 10.0) / 1e6)


class _Reply:
    usage_metadata = {"input_tokens": 10_000, "output_tokens": 2_000}


class _FakeLLM:
    def with_structured_output(self, schema, include_raw, **_options):
        return self

    def invoke(self, messages):
        return {"raw": _Reply(), "parsed": "ok", "parsing_error": None}


def test_each_call_adds_its_cost(monkeypatch):
    monkeypatch.setattr(gateway, "_llm", lambda model, task="planning": _FakeLLM())
    monkeypatch.setattr(gateway, "model_for", lambda task: "gemini-2.5-pro")
    result, usage = gateway.call_structured("planning", object, "s", "u", budget_usd=0.5)
    assert result == "ok" and usage.cost_usd == pytest.approx((10_000 * 1.25 + 2_000 * 10.0) / 1e6)


@pytest.mark.parametrize("budget", [0.0, -0.01])
def test_no_call_is_made_once_the_budget_is_spent(monkeypatch, budget):
    monkeypatch.setattr(gateway, "_llm", lambda model, task="planning": pytest.fail("the model must not be called"))
    with pytest.raises(gateway.BudgetExceededError):
        gateway.call_structured("planning", object, "s", "u", budget_usd=budget)


def test_budget_left_is_the_cap_minus_what_the_run_spent():
    from datetime import datetime, timezone
    from agents.state import RequestInfo, UsageSummary, budget_left, initial_state
    state = initial_state(RequestInfo(request_id="r", user_id="u", project_id="p", prompt="x",
                                      created_at=datetime.now(timezone.utc)))
    assert budget_left(state) == state["run_config"].limits.max_run_cost_usd
    state["usage"] = UsageSummary(estimated_cost_usd=0.4)
    assert budget_left(state) == pytest.approx(state["run_config"].limits.max_run_cost_usd - 0.4)


# ---------------------------------------------------------------- tracing (D-215)
def test_tracing_is_off_without_keys(monkeypatch):
    from agents import tracing
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert tracing.run_config("req_1") == {"configurable": {"thread_id": "req_1"}}


def test_tracing_groups_a_run_under_its_request(monkeypatch):
    from agents import tracing
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")      # build the handler, send nothing
    config = tracing.run_config("req_1", ("eval",))
    assert config["configurable"] == {"thread_id": "req_1"}
    assert len(config["callbacks"]) == 1
    assert config["metadata"] == {"langfuse_session_id": "req_1", "langfuse_tags": ["eval"]}


# ---------------------------------------------------------------- Claude (D-258), no network
from types import SimpleNamespace  # noqa: E402

from pydantic import BaseModel  # noqa: E402

from agents.clarification.schemas import AnswerInterpretation, IntakeOutput  # noqa: E402
from agents.planning.schemas import DataDesign  # noqa: E402


class Small(BaseModel):
    name: str


def _usage(**extra):
    return SimpleNamespace(input_tokens=1_000, output_tokens=500, cache_read_input_tokens=extra.get("read", 0),
                           cache_creation_input_tokens=extra.get("write", 0))


class _FakeClaude:
    """Records each request; answers from a list of (kind, value): 'parsed', 'tool', 'text', 'refusal', 'cut',
    or an exception to raise."""
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        self.messages = self

    def _next(self, request):
        self.requests.append(request)
        kind, value = self.replies.pop(0)
        if isinstance(kind, Exception):
            raise kind
        stop = {"refusal": "refusal", "cut": "max_tokens", "tool": "tool_use"}.get(kind, "end_turn")
        content = [SimpleNamespace(type="tool_use", name="answer", input=value)] if kind == "tool" else \
            [SimpleNamespace(type="text", text=value if kind == "text" else "")]
        reply = SimpleNamespace(stop_reason=stop, content=content, usage=_usage(),
                                stop_details=SimpleNamespace(category="general_harms"))
        if "output_format" in request:
            reply.parsed_output = value if kind == "parsed" else None
        return reply

    def create(self, **request):
        return self._next(request)

    def parse(self, **request):
        return self._next(request)


@pytest.fixture
def claude(env):
    env.setenv("LLM_PROVIDER", "claude")
    env.setenv("CLAUDE_API_KEY", "sk-ant-test")
    env.setenv("VERTEX_API_KEY", "vertex-key")            # present, but the one line picks Claude

    def use(*replies):
        fake = _FakeClaude(replies)
        env.setattr(gateway, "_claude_client", fake)
        env.setattr(gateway, "_BACKOFF_SECONDS", (0, 0))
        return fake
    return use


def test_one_line_switches_the_provider_and_its_own_models(env):
    env.setenv("VERTEX_API_KEY", "vertex-key")
    env.setenv("CLAUDE_API_KEY", "sk-ant-test")
    env.setenv("PLANNING_MODEL", "gemini-2.5-pro")
    env.setenv("LLM_PROVIDER", "claude")
    assert gateway.api_key() == "sk-ant-test" and gateway.model_for("planning") == "claude-sonnet-5-5"
    assert gateway.effort_for("clarification") == "low" and gateway.effort_for("frontend_custom") == "medium"   # D-402
    env.setenv("CLAUDE_PLANNING_MODEL", "claude-opus-5-5")
    env.setenv("CLAUDE_PLANNING_EFFORT", "high")
    assert gateway.model_for("planning") == "claude-opus-5-5" and gateway.effort_for("planning") == "high"
    assert gateway._fallback_model("planning") == "claude-opus-5-5"
    env.setenv("LLM_PROVIDER", "vertex")                  # and back: Gemini names, untouched
    assert gateway.api_key() == "vertex-key" and gateway.model_for("planning") == "gemini-2.5-pro"


def test_a_small_schema_gets_strict_output_with_the_tasks_settings(claude):
    fake = claude(("parsed", Small(name="Glow")))
    result, usage = gateway.call_structured("clarification", Small, "system", "user")
    request = fake.requests[0]
    assert result == Small(name="Glow") and request["output_format"] is Small
    assert "temperature" not in request and request["model"] == "claude-sonnet-5-5"
    assert request["thinking"] == {"type": "between_tools"} and request["output_config"] == {"effort": "low"}
    assert request["max_tokens"] == 8_000 and request["extra_body"]["cache_control"] == {"type": "ephemeral"}
    assert request["system"] == "system" and request["messages"] == [{"role": "user", "content": "user"}]
    assert usage.cost_usd == pytest.approx((1_000 * 2.0 + 500 * 10.0) / 1e6)


def test_a_large_schema_is_answered_through_the_checked_tool(claude):
    assert not gateway.fits_strict(DataDesign) and gateway.fits_strict(AnswerInterpretation)
    assert not gateway.fits_strict(IntakeOutput)          # within the counts, but the API cannot compile it
    fake = claude(("tool", {"recipes": "not a list"}), ("tool", DataDesign().model_dump(mode="json")))
    result, usage = gateway.call_structured("planning", DataDesign, "s", "u")
    first, retry = fake.requests
    assert isinstance(result, DataDesign) and usage.calls == 2               # one corrective retry
    assert first["tools"][0]["name"] == "answer" and first["tool_choice"] == {"type": "auto"}
    assert "thinking" not in first and first["output_config"] == {"effort": "medium"}
    assert "did not match the required JSON schema" in retry["messages"][-1]["content"]


def test_a_cut_off_answer_gets_the_corrective_retry(claude):
    fake = claude(("cut", None), ("parsed", Small(name="ok")))
    result, _ = gateway.call_structured("planning", Small, "s", "u")
    assert result.name == "ok" and "cut off" in fake.requests[1]["messages"][-1]["content"]


def test_a_refusal_is_not_retried_on_the_same_model(claude):
    fake = claude(("refusal", None), ("refusal", None))
    with pytest.raises(gateway.ModelCallError, match="declined"):
        gateway.call_structured("planning", Small, "s", "u")
    assert [r["model"] for r in fake.requests] == ["claude-sonnet-5-5", "claude-opus-5-5"]   # then the fallback once


def test_the_accounts_spend_cap_is_never_retried(claude):
    class SpendCap(Exception):
        status_code = 429
    fake = claude((SpendCap("enforced_spend_limit_reached"), None), (SpendCap("enforced_spend_limit_reached"), None))
    with pytest.raises(gateway.ModelCallError):
        gateway.call_structured("planning", Small, "s", "u")
    assert len(fake.requests) == 2                                           # primary once, fallback once


def test_a_schema_the_api_cannot_compile_switches_to_the_checked_tool(claude, env):
    import anthropic
    import httpx2
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    too_complex = anthropic.BadRequestError("Schema is too complex for compilation", body=None,
                                            response=httpx2.Response(400, request=request))
    env.setattr(gateway, "_too_complex", set())
    fake = claude((too_complex, None), ("tool", {"name": "ok"}))
    result, _ = gateway.call_structured("planning", Small, "s", "u")
    assert result.name == "ok" and "output_format" in fake.requests[0] and "tools" in fake.requests[1]
    assert not gateway.fits_strict(Small)


def test_file_calls_return_text_and_hold_back_more_budget_on_claude(claude):
    claude(("text", '<file path="a.tsx">ok</file>'))
    files, usage = gateway.call_files("frontend_custom", "s", "u")
    assert files == {"a.tsx": "ok\n"} and usage.calls == 1
    assert gateway.reserve_per_call() == gateway.CLAUDE_RESERVE_PER_CALL_USD


def test_vertex_clients_can_be_built_in_parallel(env):
    """The Google SDK sets GOOGLE_API_KEY for a moment while building a Vertex client; the first parallel eval run
    failed 71 of 72 runs because another thread's check saw it."""
    from concurrent.futures import ThreadPoolExecutor
    env.setenv("VERTEX_API_KEY", "vertex-key")
    with ThreadPoolExecutor(8) as pool:
        clients = list(pool.map(lambda _: gateway._llm("gemini-3.8-flash"), range(40)))
    assert len(clients) == 40


def test_every_client_has_an_output_token_cap(env):                      # KI-23
    env.setenv("VERTEX_API_KEY", "vertex-key")
    assert gateway._llm("gemini-2.5-pro").max_output_tokens == gateway.MAX_OUTPUT_TOKENS
    assert all(cap <= 16_000 for _, _, cap, _ in gateway.CLAUDE_TASKS.values())   # Claude: per task


# ---------------------------------------------------------------- file-output mode and parallel calls (D-228)
def test_file_blocks_are_read_and_unsafe_paths_refused():
    text = ('Here you go\n<file path="components/custom/stamp/stamp.tsx">\n```tsx\nexport const A = 1\n```\n</file>\n'
            '<file path="components/custom/stamp/util.ts">export const b = 2</file>')
    files = gateway.parse_files(text)
    assert files == {"components/custom/stamp/stamp.tsx": "export const A = 1\n",
                     "components/custom/stamp/util.ts": "export const b = 2\n"}
    for bad in ('<file path="../x.ts">x</file>', '<file path="/etc/x">x</file>', "no blocks at all"):
        with pytest.raises(ValueError):
            gateway.parse_files(bad)


class _TextLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    def invoke(self, messages):
        from langchain_core.messages import AIMessage
        return AIMessage(content=self.replies.pop(0), usage_metadata={"input_tokens": 1000, "output_tokens": 2000,
                                                                      "total_tokens": 3000})


def test_a_reply_without_files_gets_one_corrective_retry(monkeypatch):
    llm = _TextLLM(["sorry, here is some prose", '<file path="a.tsx">ok</file>'])
    monkeypatch.setattr(gateway, "_llm", lambda model, task="planning": llm)
    files, usage = gateway.call_files("planning", "s", "u")
    assert files == {"a.tsx": "ok\n"} and usage.calls == 2 and usage.cost_usd > 0


def test_parallel_calls_count_running_calls_against_the_budget(monkeypatch):
    import threading
    running, peak, lock = [0], [0], threading.Lock()

    def fake(task, system, user, budget_usd=None):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        import time
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return {f"{user}.tsx": "x\n"}, gateway.CallUsage(calls=1, cost_usd=0.01)

    monkeypatch.setattr(gateway, "call_files", fake)
    jobs = [("planning", "s", f"part{i}") for i in range(5)]
    results = gateway.call_files_parallel(jobs, budget_usd=1.0)
    assert [list(r[0]) for r in results] == [[f"part{i}.tsx"] for i in range(5)] and peak[0] <= 3
    tight = gateway.call_files_parallel(jobs, budget_usd=gateway.RESERVE_PER_CALL_USD * 2)   # room for two at a time
    assert sum(isinstance(r[0], gateway.BudgetExceededError) for r in tight) >= 1


# ---------------------------------------------------------------- OpenRouter (D-272), no network
@pytest.fixture
def openrouter(env):
    env.setenv("LLM_PROVIDER", "openrouter")
    env.setenv("OPENROUTER_API_KEY", "sk-or-test")
    env.setenv("VERTEX_API_KEY", "vertex-key")            # present, but the one line picks OpenRouter
    env.setattr(gateway, "_BACKOFF_SECONDS", (0, 0))
    return env


def test_openrouter_uses_luna_everywhere(openrouter):
    assert gateway.api_key() == "sk-or-test"
    for task in ("clarification", "clarification_chat", "planning", "planning_fix", "frontend_fix",
                 "frontend_variant"):
        assert gateway.model_for(task) == "openai/gpt-6-luna"
        assert gateway._fallback_model(task) == "anthropic/claude-sonnet-5.5"
    # D-402: custom parts are written by the cheap model first; the fix rounds use the strong one
    assert gateway.model_for("frontend_custom") == "anthropic/claude-haiku-5.5"
    assert gateway._fallback_model("frontend_custom") == "openai/gpt-6-luna"
    assert gateway.effort_for("frontend_custom") == "medium"
    assert not hasattr(gateway, "front_enabled")              # no greeting model: every message goes to Luna (D-341)
    client = gateway._new_llm("openai/gpt-6-luna", "planning")
    assert client.extra_body == {"reasoning": {"effort": "medium"}} and client.stream_usage


def test_a_streamed_replys_joined_model_name_is_one_name():
    assert gateway._one_name("openai/gpt-6-lunaopenai/gpt-6-luna") == "openai/gpt-6-luna"
    assert gateway._one_name("anthropic/claude-sonnet-5.5" * 3) == "anthropic/claude-sonnet-5.5"
    assert gateway._one_name("gemini-4-hydrogen") == "gemini-4-hydrogen" and gateway._one_name(None) is None


def test_openrouter_settings_can_be_changed_in_env(openrouter):
    openrouter.setenv("OPENROUTER_PLANNING_MODEL", "openai/gpt-6-luna")
    openrouter.setenv("OPENROUTER_CLARIFICATION_FALLBACK", "anthropic/claude-haiku-5.5")
    openrouter.setenv("OPENROUTER_FRONTEND_CUSTOM_EFFORT", "high")
    assert gateway.model_for("planning") == "openai/gpt-6-luna"
    assert gateway._fallback_model("clarification") == "anthropic/claude-haiku-5.5"
    assert gateway.effort_for("frontend_custom") == "high"


def test_openrouter_key_may_be_spelled_with_an_underscore(openrouter):
    openrouter.delenv("OPENROUTER_API_KEY")
    openrouter.setenv("OPEN_ROUTER_API_KEY", "sk-or-other")
    assert gateway.api_key() == "sk-or-other"


def test_openrouter_client_uses_its_key_address_cap_and_effort(openrouter):
    client = gateway._llm("anthropic/claude-sonnet-5.5", "frontend_custom")
    assert client.model_name == "anthropic/claude-sonnet-5.5"
    assert client.openai_api_base == gateway.OPENROUTER_URL
    assert client.openai_api_key.get_secret_value() == "sk-or-test"
    assert client.max_tokens == gateway.MAX_OUTPUT_TOKENS
    assert client.temperature is None
    assert client.extra_body == {"reasoning": {"effort": "medium"}}   # frontend_custom is medium since D-402


def _openrouter_reply(cost=0.0123, cached=0, written=0):
    """What OpenRouter sends back, through the real LangChain OpenAI client (no network: a fake HTTP transport)."""
    import json

    import httpx

    def answer(request):
        body = json.loads(request.content)
        content = json.dumps({"name": "Ali's Bakery"}) if body.get("response_format") else "<file path=\"a.tsx\">x</file>"
        usage = {"prompt_tokens": 10_000, "completion_tokens": 2_000, "total_tokens": 12_000,
                 "prompt_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written}}
        if cost is not None:
            usage["cost"] = cost
        return httpx.Response(200, json={"id": "gen-1", "model": body["model"], "object": "chat.completion",
                                         "created": 1, "usage": usage, "choices": [{
                                             "index": 0, "finish_reason": "stop",
                                             "message": {"role": "assistant", "content": content}}]})
    return httpx.Client(transport=httpx.MockTransport(answer))


def _fake_openrouter(env, http):
    from langchain_openai import ChatOpenAI
    real = gateway._openrouter_client

    def client(model, task):
        built = real(model, task)
        return ChatOpenAI(model=built.model_name, api_key="sk-or-test", base_url=gateway.OPENROUTER_URL,
                          max_retries=0, http_client=http, extra_body=built.extra_body)
    env.setattr(gateway, "_openrouter_client", client)


def test_openrouter_cost_is_the_real_charge_it_reports(openrouter):
    _fake_openrouter(openrouter, _openrouter_reply(cost=0.0123))
    result, usage = gateway.call_structured("clarification", Small, "s", "u", budget_usd=1.0)
    assert result.name == "Ali's Bakery"
    assert usage.calls == 1 and usage.prompt_tokens == 10_000 and usage.completion_tokens == 2_000
    assert usage.cost_usd == pytest.approx(0.0123)
    assert usage.models == ["openai/gpt-6-luna"]


def test_openrouter_cost_is_estimated_when_the_reply_has_none(openrouter):
    _fake_openrouter(openrouter, _openrouter_reply(cost=None, cached=4_000, written=1_000))
    _, usage = gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    # Luna (planning's model now): 5,000 uncached at $0.10, 4,000 cache reads at $0.01, 1,000 cache writes at $0.125,
    # 2,000 out at $0.50
    assert usage.cost_usd == pytest.approx((5_000 * 0.10 + 4_000 * 0.01 + 1_000 * 0.125 + 2_000 * 0.50) / 1e6)


def test_openrouter_file_mode_counts_cost_too(openrouter):
    _fake_openrouter(openrouter, _openrouter_reply(cost=0.05))
    files, usage = gateway.call_files("frontend_custom", "s", "u", budget_usd=1.0)
    assert files == {"a.tsx": "x\n"} and usage.cost_usd == pytest.approx(0.05)


def test_openrouter_prices_match_what_openrouter_lists():
    """The table read from openrouter.ai on 2026-12-05 (USD per 1M tokens: input, output, cache read)."""
    listed = {"anthropic/claude-sonnet-5.5": (2.0, 10.0, 0.10), "anthropic/claude-opus-5.5": (4.0, 20.0, 0.20),
              "openai/gpt-6-luna": (0.10, 0.50, 0.01), "anthropic/claude-haiku-5.5": (0.10, 0.50, 0.01)}
    for model, (price_in, price_out, read) in listed.items():
        assert gateway.PRICES[model] == (price_in, price_out)
        assert gateway.CACHE_READ_SHARE[model] * price_in == pytest.approx(read)


# ---------------------------------------------------------------- one record per attempt (D-273), no network
class _Transient(Exception):
    code = 503


class _ScriptedLLM:
    """Answers each attempt from a list: an exception to raise, "bad" (schema not met) or "ok"."""
    def __init__(self, script):
        self.script = list(script)

    def with_structured_output(self, schema, include_raw, **_options):
        return self

    def invoke(self, messages):
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        raw = SimpleNamespace(usage_metadata={"input_tokens": 1_000, "output_tokens": 100},
                              response_metadata={"model_name": "gemini-2.5-pro-001", "id": "resp-1"})
        if step == "bad":
            return {"raw": raw, "parsed": None, "parsing_error": "field 'name' missing"}
        return {"raw": raw, "parsed": Small(name="ok"), "parsing_error": None}


@pytest.fixture
def scripted(env):
    env.setenv("VERTEX_API_KEY", "vertex-key")
    env.setenv("PLANNING_MODEL", "gemini-2.5-pro")
    env.setenv("FALLBACK_MODEL", "gemini-3.8-flash")
    env.setattr(gateway, "_BACKOFF_SECONDS", (0, 0))

    def use(*script):
        llm = _ScriptedLLM(script)
        env.setattr(gateway, "_llm", lambda model, task="planning": llm)
        return []                          # the test's record list
    return use


def test_every_attempt_is_recorded_retries_included(scripted):
    records = scripted(_Transient("busy"), _Transient("busy"), "ok")
    with gateway.recording(records.append):
        result, usage = gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert result.name == "ok"
    assert [(r.attempt, r.status, r.is_fallback) for r in records] == [(1, "error", False), (2, "error", False),
                                                                        (3, "ok", False)]
    ok = records[-1]
    assert (ok.task, ok.agent, ok.provider, ok.model) == ("planning", "planning", "vertex", "gemini-2.5-pro")
    assert ok.model_used == "gemini-2.5-pro-001" and ok.provider_call_id == "resp-1"
    assert (ok.input_tokens, ok.output_tokens, ok.cost_source) == (1_000, 100, "estimate")
    assert ok.cost_usd == pytest.approx((1_000 * 1.25 + 100 * 10.0) / 1e6) and ok.price_in == 1.25
    assert ok.finished_at >= ok.started_at and "busy" in records[0].error
    assert usage.calls == 3 and usage.cost_usd == pytest.approx(ok.cost_usd)    # failed attempts had no tokens


def test_the_fallback_model_is_recorded_as_such(scripted):
    records = scripted(ValueError("unknown model"), "ok")
    with gateway.recording(records.append):
        gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert [(r.model, r.status, r.is_fallback) for r in records] == [("gemini-2.5-pro", "error", False),
                                                                      ("gemini-3.8-flash", "ok", True)]


def test_output_wrong_twice_is_recorded_and_its_cost_still_counts(scripted):
    records = scripted("bad", "bad")
    with gateway.recording(records.append), pytest.raises(gateway.InvalidOutputError) as failed:
        gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert [r.status for r in records] == ["invalid_output", "invalid_output"]
    assert "missing" in records[0].error
    spent = gateway.usage_of(failed.value)
    assert spent.calls == 2 and spent.prompt_tokens == 2_000
    assert spent.cost_usd == pytest.approx(sum(r.cost_usd for r in records)) and spent.cost_usd > 0


def test_a_provider_failure_keeps_what_was_spent(scripted):
    records = scripted("bad", _Transient("down"), _Transient("down"), _Transient("down"), _Transient("down"))
    with gateway.recording(records.append), pytest.raises(gateway.ModelCallError) as failed:
        gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert [r.status for r in records] == ["invalid_output", "error", "error", "error", "error"]
    assert gateway.usage_of(failed.value).cost_usd == pytest.approx(records[0].cost_usd)


def test_a_call_blocked_by_the_budget_is_recorded_without_cost(scripted):
    records = scripted()
    with gateway.recording(records.append), pytest.raises(gateway.BudgetExceededError):
        gateway.call_files("planning", "s", "u", budget_usd=0)
    assert [(r.status, r.cost_usd, r.input_tokens) for r in records] == [("budget_blocked", 0.0, None)]


def test_file_mode_without_a_file_block_is_recorded_as_invalid(env, scripted):
    records = scripted()
    replies = iter(["no files here", '<file path="a.tsx">x</file>'])
    env.setattr(gateway, "_langchain_once", lambda model, schema, messages, task, record: {"parsed": next(replies)})
    with gateway.recording(records.append):
        files, _ = gateway.call_files("planning", "s", "u", budget_usd=1.0)
    assert files == {"a.tsx": "x\n"} and [r.status for r in records] == ["invalid_output", "ok"]


def test_a_broken_recorder_never_stops_the_call(scripted):
    scripted("ok")

    def broken(record):
        raise RuntimeError("database down")
    with gateway.recording(broken):
        result, _ = gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert result.name == "ok"


def test_without_a_recorder_nothing_is_recorded(scripted):
    scripted("ok")
    gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)    # no error, nothing to check against


def test_parallel_calls_reach_the_run_recorder(env, scripted):
    records = scripted()
    env.setattr(gateway, "_langchain_once",
                lambda model, schema, messages, task, record: {"parsed": '<file path="a.tsx">x</file>'})
    with gateway.recording(records.append):
        results = gateway.call_files_parallel([("frontend_custom", "s", f"part {i}") for i in range(5)], budget_usd=5.0)
    assert all(isinstance(files, dict) for files, _ in results)
    assert len(records) == 5 and {r.agent for r in records} == {"frontend"}


def test_records_name_the_graph_step(scripted):
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    class S(TypedDict, total=False):
        name: str

    def design_site(state):
        result, _ = gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
        return {"name": result.name}

    graph = StateGraph(S)
    graph.add_node("design_site", design_site)
    graph.add_edge(START, "design_site")
    graph.add_edge("design_site", END)
    records = scripted("ok")
    with gateway.recording(records.append):
        graph.compile().invoke({})
    assert records[0].step == "design_site"


def test_openrouter_record_carries_the_real_charge_and_cache(openrouter):
    _fake_openrouter(openrouter, _openrouter_reply(cost=0.0123, cached=4_000, written=1_000))
    records = []
    with gateway.recording(records.append):
        gateway.call_structured("clarification", Small, "s", "u", budget_usd=1.0)
    r = records[0]
    assert (r.provider, r.model, r.agent, r.status) == ("openrouter", "openai/gpt-6-luna", "clarification", "ok")
    assert (r.cost_usd, r.cost_source, r.provider_call_id) == (0.0123, "provider", "gen-1")
    assert (r.cached_tokens, r.cache_write_tokens, r.input_tokens, r.output_tokens) == (4_000, 1_000, 10_000, 2_000)
    assert (r.price_in, r.price_out, r.price_cache_read) == pytest.approx((0.10, 0.50, 0.01))


def test_claude_record_counts_cache_and_refusals(claude):
    claude(("refusal", None), ("refusal", None))         # Sonnet, then the fallback Opus
    records = []
    with gateway.recording(records.append), pytest.raises(gateway.ModelCallError):
        gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert [(r.model, r.status, r.is_fallback) for r in records] == [("claude-sonnet-5-5", "refused", False),
                                                                      ("claude-opus-5-5", "refused", True)]
    assert records[0].input_tokens == 1_000 and records[0].cost_usd > 0


def test_records_reach_the_recorder_through_the_servers_async_stream(scripted):
    """The API runs the graph with astream; its sync steps run in worker threads and must still see the recorder."""
    import asyncio
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    class S(TypedDict, total=False):
        name: str

    def write_texts(state):
        result, _ = gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
        return {"name": result.name}

    graph = StateGraph(S)
    graph.add_node("write_texts", write_texts)
    graph.add_edge(START, "write_texts")
    graph.add_edge("write_texts", END)
    records = scripted("ok")

    async def run():
        with gateway.recording(records.append):
            async for _ in graph.compile().astream({}, stream_mode="custom"):
                pass
    asyncio.run(run())
    assert [(r.step, r.status) for r in records] == [("write_texts", "ok")]


def test_one_client_is_built_per_model_and_reused_for_every_call(env, monkeypatch):
    import langchain_google_genai
    built = []
    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", lambda **kw: built.append(kw) or object())
    env.setenv("VERTEX_PROJECT", "my-project")
    first = gateway._llm("gemini-4-hydrogen", "clarification_chat")
    assert gateway._llm("gemini-4-hydrogen", "clarification_chat") is first and len(built) == 1
    gateway._llm("gemini-3.5-flash-lite", "clarification_chat")
    assert len(built) == 2                                      # another model, another client


def test_only_the_chat_is_told_to_think_less(env, monkeypatch):
    import langchain_google_genai
    built = {}
    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", lambda **kw: built.update({kw["model"] + "|" + str(kw.get("thinking_level")): kw}) or object())
    env.setenv("VERTEX_PROJECT", "my-project")
    gateway._llm("m1", "clarification_chat")
    gateway._llm("m2", "planning")
    assert "m1|low" in built and "m2|None" in built
    env.setenv("CHAT_THINKING_LEVEL", "default")
    gateway._llm("m3", "clarification_chat")
    assert "m3|None" in built


def test_a_throttled_model_is_tried_twice_then_the_fallback_answers(scripted):
    records = scripted(_Transient("429 RESOURCE_EXHAUSTED"), _Transient("429 RESOURCE_EXHAUSTED"), "ok")
    with gateway.recording(records.append):
        gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert [(r.model, r.status, r.is_fallback) for r in records] == [
        ("gemini-2.5-pro", "error", False), ("gemini-2.5-pro", "error", False), ("gemini-3.8-flash", "ok", True)]


def test_other_transient_errors_still_get_all_three_attempts_on_the_model(scripted):
    records = scripted(_Transient("busy"), _Transient("busy"), "ok")
    with gateway.recording(records.append):
        gateway.call_structured("planning", Small, "s", "u", budget_usd=1.0)
    assert [r.model for r in records] == ["gemini-2.5-pro"] * 3


def test_the_chat_waits_less_for_a_hung_call_than_planning(env):
    assert gateway._timeout("clarification_chat") == 30 and gateway._timeout("planning") == 60
    env.setenv("CHAT_TIMEOUT_SECONDS", "20")
    assert gateway._timeout("clarification_chat") == 20


def test_warm_up_opens_the_chat_and_planning_clients_and_never_raises(env, monkeypatch):
    env.setenv("VERTEX_PROJECT", "my-project")
    env.setenv("WARM_UP", "on")
    calls = []

    class Client:
        def __init__(self, model):
            self.model = model

        def invoke(self, messages):
            calls.append(self.model)
    monkeypatch.setattr(gateway, "_new_llm", lambda model, task="planning": Client(model))
    done = gateway.warm_up()
    assert done and set(calls) == set(done) and len(done) >= 1
    env.setenv("WARM_UP", "off")
    assert gateway.warm_up() == []
    env.setenv("WARM_UP", "on")
    monkeypatch.setattr(gateway, "_new_llm", lambda model, task="planning": (_ for _ in ()).throw(RuntimeError("no login")))
    gateway._CLIENTS.clear()
    assert gateway.warm_up() == []                              # a failure is logged, not raised


# ---------------------------------------------------------------- D-330: an identical step is answered from memory
def _chat_step(monkeypatch, replies):
    calls = []

    def once(model, system, messages, tools, task, usage, attempt=1, is_fallback=False):
        calls.append(model)
        return replies[len(calls) - 1]
    monkeypatch.setattr(gateway, "_agent_once", once)
    return calls


def test_an_identical_chat_step_is_answered_from_memory_with_no_model_call(env, monkeypatch):
    env.setenv("VERTEX_PROJECT", "p")
    answer = gateway.AgentReply(text="Hello! What business do you have?", tool_calls=[])
    calls = _chat_step(monkeypatch, [answer])
    msgs = [gateway.AgentMessage(role="user", content="hi")]
    usage1, usage2 = gateway.CallUsage(), gateway.CallUsage()
    records = []
    with gateway.recording(records.append):
        first = gateway._agent_step("system", msgs, [], "clarification_chat", usage1)
        second = gateway._agent_step("system", msgs, [], "clarification_chat", usage2)
    assert first is second and len(calls) == 1
    assert usage2.calls == 1 and usage2.cost_usd == 0 and records[-1].model_used == "cache" and records[-1].input_tokens == 0


def test_a_different_message_draft_or_task_never_hits_the_memory(env, monkeypatch):
    env.setenv("VERTEX_PROJECT", "p")
    a = gateway.AgentReply(text="a", tool_calls=[])
    calls = _chat_step(monkeypatch, [a, a, a, a])
    usage = gateway.CallUsage()
    gateway._agent_step("system", [gateway.AgentMessage(role="user", content="hi")], [], "clarification_chat", usage)
    gateway._agent_step("system", [gateway.AgentMessage(role="user", content="hello")], [], "clarification_chat", usage)
    gateway._agent_step("system with another draft", [gateway.AgentMessage(role="user", content="hi")], [], "clarification_chat", usage)
    gateway._agent_step("system", [gateway.AgentMessage(role="user", content="hi")], [], "planning", usage)
    assert len(calls) == 4


def test_the_memory_can_be_turned_off_and_expires_and_skips_cut_off_answers(env, monkeypatch):
    env.setenv("VERTEX_PROJECT", "p")
    msgs = [gateway.AgentMessage(role="user", content="hi")]
    calls = _chat_step(monkeypatch, [gateway.AgentReply(text="x", tool_calls=[], truncated=True)] * 6)
    usage = gateway.CallUsage()
    gateway._agent_step("s", msgs, [], "clarification_chat", usage)
    gateway._agent_step("s", msgs, [], "clarification_chat", usage)
    assert len(calls) == 2                                      # a cut-off answer is not kept
    calls.clear()
    monkeypatch.setattr(gateway, "_agent_once", lambda *a, **k: calls.append(1) or gateway.AgentReply(text="ok", tool_calls=[]))
    gateway._agent_step("s2", msgs, [], "clarification_chat", usage)
    key = gateway._agent_cache_key(gateway.model_for("clarification_chat"), "s2", msgs, [], "clarification_chat")
    gateway._AGENT_CACHE[key] = (0.0, gateway._AGENT_CACHE[key][1])           # a day old
    gateway._agent_step("s2", msgs, [], "clarification_chat", usage)
    assert len(calls) == 2
    env.setenv("AGENT_CACHE", "off")
    gateway._agent_step("s3", msgs, [], "clarification_chat", usage)
    gateway._agent_step("s3", msgs, [], "clarification_chat", usage)
    assert len(calls) == 4


# ---------------------------------------------------------------- Phase 4 gateway (D-404)
class _Answer(BaseModel):
    text: str


def test_fix_calls_are_answered_from_the_reply_cache(monkeypatch):
    calls = []

    def fake(task, schema, system, user, usage):
        calls.append(task)
        usage.calls, usage.cost_usd = 1, 0.01
        return schema(text=f"answer {len(calls)}"), usage

    monkeypatch.setattr(gateway, "_structured", fake)
    first, paid = gateway.call_structured("planning_fix", _Answer, "s", "u", budget_usd=1)
    again, free = gateway.call_structured("planning_fix", _Answer, "s", "u", budget_usd=1)
    assert first == again and paid.cost_usd == 0.01 and free.calls == 0 and free.cost_usd == 0
    gateway.call_structured("planning_fix", _Answer, "s", "other input", budget_usd=1)
    gateway.call_structured("planning", _Answer, "s", "u", budget_usd=1)      # a first design is never cached
    gateway.call_structured("planning", _Answer, "s", "u", budget_usd=1)
    assert calls == ["planning_fix"] * 2 + ["planning"] * 2


def test_reply_cache_can_be_switched_off(monkeypatch):
    calls = []
    monkeypatch.setenv("REPLY_CACHE", "off")
    monkeypatch.setattr(gateway, "_structured", lambda t, sc, sy, u, us: (calls.append(1), (sc(text="a"), us))[1])
    gateway.call_structured("planning_fix", _Answer, "s", "u")
    gateway.call_structured("planning_fix", _Answer, "s", "u")
    assert len(calls) == 2


def test_spend_a_paused_run_did_not_save_counts_toward_the_cap(monkeypatch):
    """KI-45: a resumed run's failed step spent money its saved total never saw."""
    monkeypatch.setattr(gateway, "_structured", lambda *a: pytest.fail("the model must not be called"))
    with gateway.counting_unsaved_spend(0.6):
        with pytest.raises(gateway.BudgetExceededError):
            gateway.call_structured("planning", _Answer, "s", "u", budget_usd=0.5)
        with pytest.raises(gateway.BudgetExceededError):
            gateway.call_files("frontend_custom", "s", "u", budget_usd=0.5)
    monkeypatch.setattr(gateway, "_structured", lambda t, sc, sy, u, us: (sc(text="a"), us))
    assert gateway.call_structured("planning", _Answer, "s", "u", budget_usd=0.5)[0].text == "a"   # block ended


def test_openrouter_claude_and_gemini_get_a_cache_breakpoint_on_the_system_prompt(monkeypatch):
    from langchain_core.messages import HumanMessage, SystemMessage
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    messages = [SystemMessage(content="rules"), HumanMessage(content="brief")]
    for model in ("anthropic/claude-haiku-5.5", "google/gemini-3.8-flash"):
        marked = gateway._cache_breakpoint(model, messages)
        assert marked[0].content == [{"type": "text", "text": "rules", "cache_control": {"type": "ephemeral"}}]
        assert marked[1] is messages[1]
    assert gateway._cache_breakpoint("openai/gpt-6-luna", messages) is messages     # caches on its own


def test_models_and_prices_come_from_the_config_file():
    import json
    config = json.loads(gateway.MODELS_FILE.read_text())
    assert gateway.OPENROUTER_TASKS["frontend_custom"] == tuple(config["openrouter_tasks"]["frontend_custom"].values())
    assert gateway.PRICES["openai/gpt-6-luna"] == tuple(config["prices"]["openai/gpt-6-luna"])
    assert set(gateway.CLAUDE_TASKS) == set(gateway.OPENROUTER_TASKS)


def test_cheap_custom_parts_time_out_sooner():
    assert gateway.task_timeout("frontend_custom") == 45
    assert gateway.task_timeout("planning") == gateway.OPENROUTER_TIMEOUT_SECONDS == 120


def test_clients_are_built_once_under_parallel_calls(monkeypatch):
    import threading
    made = []
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setattr(gateway, "_new_llm", lambda model, task="planning": made.append(model) or object())
    threads = [threading.Thread(target=gateway._llm, args=("m", "frontend_custom")) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert made == ["m"]
