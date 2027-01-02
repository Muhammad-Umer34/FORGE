"""The agentic pipeline's plain logic: the edit engine, loop safety, the Gate's parsing, the Builder loop's rules and
the run log. No model and no network: the Builder runs on a scripted model (test/fakes.py) and a sandbox whose
commands are scripted. One test builds the real golden template and is skipped when its packages are not installed."""
import json
import shutil
import subprocess

import pytest

from lib.models import gateway
from lib.agents import builder
from lib.verify import gate
from lib.models.config import AgenticConfig, single_agent
from lib.edits.engine import apply_edit
from lib.orchestrator.loop_detect import CircuitBreaker, LoopGuard
from lib.orchestrator.runlog import RunLog, jsonl_sink, read_jsonl
from lib.sandbox.sandbox import TEMPLATE, ExecResult, LocalSandbox, Sandbox, SandboxError, safe_rel
from lib.models.gateway import AgentMessage, ToolCall
from fakes import ScriptedModel, say

needs_template = pytest.mark.skipif(not (TEMPLATE / "node_modules" / "vite").is_dir() or not shutil.which("node"),
                                    reason="the golden template's packages are not installed")


# ---------------------------------------------------------------- the edit engine
FILE = "function Hero() {\n  return (\n    <section>\n      <h1>Old title</h1>\n    </section>\n  )\n}\n"


def test_edit_exact():
    result = apply_edit(FILE, "<h1>Old title</h1>", "<h1>New title</h1>")
    assert result.ok and result.how == "exact" and "<h1>New title</h1>" in result.content


def test_edit_refuses_two_places():
    result = apply_edit("a\nx\nb\nx\n", "x", "y")
    assert not result.ok and "2 places" in result.problem


def test_edit_forgives_indentation_and_reindents():
    result = apply_edit(FILE, "<section>\n<h1>Old title</h1>\n</section>", "<main>\n  <h1>New</h1>\n</main>")
    assert result.ok and result.how == "whitespace"
    assert "    <main>\n      <h1>New</h1>\n    </main>" in result.content


def test_edit_elision():
    result = apply_edit(FILE, "function Hero() {\n...\n}\n", "function Banner() {\n...\n}\n")
    assert result.ok and result.how == "elision"
    assert result.content.startswith("function Banner() {") and "Old title" in result.content


def test_edit_miss_gives_the_closest_lines():
    result = apply_edit(FILE, "      <h1>Old titel</h1>", "x")
    assert not result.ok and "line 4" in result.problem and "Old title" in result.problem


def test_edit_far_miss_and_empty_search():
    assert "nothing is close" in apply_edit(FILE, "const totally = unrelated(42)", "x").problem
    assert "empty" in apply_edit(FILE, "  ", "x").problem


# ---------------------------------------------------------------- loop safety
def test_guard_same_step_same_result():
    guard = LoopGuard()
    for _ in range(3):
        guard.tool("view", {"path": "a"}, "same")
    assert "same result" in guard.stuck()


def test_guard_progress_is_not_stuck():
    guard = LoopGuard()
    for n in range(6):
        guard.tool("edit", {"path": "a", "n": n}, f"Changed {n}")
    assert guard.stuck() is None


def test_guard_failing_step_monologue_and_alternation():
    failing = LoopGuard()
    for n in range(3):
        failing.tool("edit", {"path": "a"}, f"Not changed {n}", failed=True)
    assert "keeps failing" in failing.stuck()
    talk = LoopGuard()
    for _ in range(3):
        talk.text_only()
    assert "without using a tool" in talk.stuck()
    ping = LoopGuard()
    for _ in range(3):
        ping.tool("view", {"path": "a"}, "A")
        ping.tool("view", {"path": "b"}, "B")
    assert "switching" in ping.stuck()


def test_guard_context_error():
    guard = LoopGuard()
    guard.tool("view", {"path": "a"}, "error: maximum context length exceeded")
    guard.tool("view", {"path": "b"}, "error: maximum context length exceeded again")
    assert "memory" in guard.stuck()


def test_breaker_opens_after_three_and_resets():
    breaker = CircuitBreaker(3)
    for ok in (False, False, True, False, False):
        breaker.record(ok)
    assert not breaker.open
    breaker.record(False)
    assert breaker.open


# ---------------------------------------------------------------- the Gate's parsing
def test_missing_packages():
    files = {"src/App.tsx": "import React from 'react'\nimport { motion } from \"framer-motion\"\n"
                            "import x from '@/lib/utils'\nimport y from './y'\nimport z from '@scope/pkg/sub'\n",
             "README.md": "import nothing from 'ignored'"}
    assert gate.missing_packages(files, '{"dependencies": {"react": "19"}}') == ["@scope/pkg", "framer-motion"]
    calls = {"src/x.ts": 'const a = await supabase.from("notes").select()\nconst b = Array.from("abc")\n'
                         'const c = supabase\n  .from(\'todos\')\nconst d = await import("zod")\nconst e = require("lodash")\nimport "normalize.css"\n'}
    assert gate.missing_packages(calls, "{}") == ["lodash", "normalize.css", "zod"]      # a table name is not a package


def test_parse_vite_finds_the_place():
    output = ("vite v8 building for production...\n✗ Build failed in 91ms\n"
              "error during build:\n[vite:esbuild] Transform failed with 1 error:\n"
              "C:/x/builds/agentic/p1/src/pages/Home.tsx:12:7: ERROR: Unexpected \"}\"\n")
    issues = gate.parse_vite(output)
    assert (issues[0].file, issues[0].line) == ("src/pages/Home.tsx", 12)
    assert gate.parse_vite("something broke\nno place given")[0].message.endswith("no place given")


def test_gate_report_lists_file_and_line():
    result = gate.GateResult(False, [gate.Step("typecheck", False, 1.0, [gate.Issue("src/App.tsx", 3, 1, "bad", "TS1")])])
    text = gate.report(result)
    assert text.startswith("FAILED at typecheck") and "src/App.tsx:3 TS1 bad" in text
    assert gate.report(gate.GateResult(True)).startswith("PASSED")


@needs_template
def test_safety_scan_finds_render_loops_only_in_code():
    bad = ("import { useState, useEffect } from 'react'\n"
           "// setN(1) in a comment is fine\n"
           "export function A() {\n  const [n, setN] = useState(0)\n  setN(1)\n"
           "  useEffect(() => { setN(2) })\n  return <button onClick={() => setN(3)}>{n}</button>\n}\n")
    rules = [i.message for i in gate.safety_issues({"src/A.tsx": bad})]
    assert len(rules) == 2 and "while the component renders" in rules[0] and "no dependency list" in rules[1]
    template = {p.relative_to(TEMPLATE).as_posix(): p.read_text(encoding="utf-8") for p in (TEMPLATE / "src").rglob("*.tsx")}
    assert gate.safety_issues(template) == []


# ---------------------------------------------------------------- the sandbox's paths and git history
def test_safe_rel_refuses_escapes_and_protected_files():
    assert safe_rel("src\\pages\\Home.tsx") == "src/pages/Home.tsx"
    for bad in ("../x", "node_modules/a/b.js", ".git/config", "C:/x", ""):
        with pytest.raises(SandboxError):
            safe_rel(bad)
    with pytest.raises(SandboxError):
        safe_rel("package.json", writing=True)


class ScriptedSandbox(Sandbox):
    """A real project folder with git, but `npm` answers what the test says (True: passes; a string: fails with it)."""

    def __init__(self, root, checks=()):
        super().__init__("test", root)
        self.checks, self.ran, self.installed = list(checks), [], []

    def exec(self, command, timeout=300):
        self.ran.append(command[-1])
        if command[-1] == "typecheck":
            answer = self.checks.pop(0) if self.checks else True
            return ExecResult(0, "", 0.1) if answer is True else ExecResult(2, answer, 0.1)
        return ExecResult(0, "", 0.1)

    def install(self, packages):
        self.installed += packages
        return ExecResult(0, "added", 0.1)


@pytest.fixture
def box(tmp_path):
    return ScriptedSandbox(tmp_path / "site").create()


def test_sandbox_restore_brings_back_an_earlier_version(box):
    base = box.head()
    box.write_file("src/pages/About.tsx", "export default function About() { return <main><h1>About</h1></main> }\n")
    box.write_file("src/pages/Home.tsx", "changed\n")
    box.commit("round 1")
    box.restore(base, "keep the best round")
    assert not (box.root / "src/pages/About.tsx").exists()
    assert "changed" not in box.read_file("src/pages/Home.tsx")
    assert "src/pages/Home.tsx" in box.list_files() and not any(f.startswith("node_modules") for f in box.list_files())


# ---------------------------------------------------------------- the Builder loop's rules
def _run(box, monkeypatch, *script, config=None, **kwargs):
    model = ScriptedModel(*script)
    monkeypatch.setattr(gateway, "_agent_once", model)
    log = RunLog("run1")
    with log.recording():
        outcome = builder.run_builder(box, "Build a bakery page", config or single_agent(), log, **kwargs)
    return outcome, model, log


PLAN = ("plan", {"steps": ["write the page"], "criteria": [{"id": "c1", "text": "the page shows the bakery"}]})
EDIT = ("edit", {"path": "src/pages/Home.tsx", "search": "<main", "replace": "<main id=\"top\""})
ERROR = "src/pages/Home.tsx(3,5): error TS2304: Cannot find name 'x'."


def test_builder_only_reads_until_it_has_a_plan(box, monkeypatch):
    outcome, model, _ = _run(box, monkeypatch, say("", EDIT), say("", PLAN), say("", EDIT), say("", ("check", {})),
                             say("", ("complete", {"summary": "A bakery page.", "criteria_met": ["c1"]})))
    assert model.offered[0] == ["plan", "list_files", "view", "search"]
    assert "edit is not available now" in model.seen[1][-1][1]
    assert "edit" in model.offered[2] and outcome.status == "done" and outcome.gate_ok and outcome.checks == 1
    assert 'id="top"' in box.read_file("src/pages/Home.tsx")


def test_complete_is_refused_without_a_check_after_the_last_edit(box, monkeypatch):
    done = ("complete", {"summary": "Done.", "criteria_met": ["c1"]})
    outcome, model, _ = _run(box, monkeypatch, say("", PLAN), say("", EDIT), say("", done), say("", ("check", {})),
                             say("", ("write", {"path": "src/pages/New.tsx", "content": "export const a = 1\n"})),
                             say("", done), say("", ("check", {})), say("", done))
    refusals = [m[1] for step in model.seen for m in step if m[0] == "tool" and m[1].startswith("Refused")]
    assert len(set(refusals)) == 1 and "has not passed since your last change" in refusals[0]
    assert outcome.status == "done" and outcome.checks == 2


def test_complete_needs_every_criterion(box, monkeypatch):
    outcome, model, _ = _run(box, monkeypatch, say("", PLAN), say("", EDIT), say("", ("check", {})),
                             say("", ("complete", {"summary": "Done.", "criteria_met": []})),
                             say("", ("complete", {"summary": "Done.", "criteria_met": ["c1"]})))
    assert outcome.status == "done" and any("not marked as met: c1" in m[1] for m in model.seen[-1])


def test_breaker_takes_the_tools_away_after_three_failed_checks(tmp_path, monkeypatch):
    box = ScriptedSandbox(tmp_path / "site", checks=[ERROR, ERROR, ERROR]).create()
    script = [say("", PLAN)]
    for n in range(3):
        script += [say("", ("write", {"path": "src/a.ts", "content": f"export const a = {n}\n"})), say("", ("check", {}))]
    script.append(say("", ("explain", {"explanation": "The name x is never defined."})))
    outcome, model, log = _run(box, monkeypatch, *script)
    assert model.offered[-1] == ["explain"]
    assert outcome.status == "stuck" and "never defined" in outcome.reason and not outcome.gate_ok
    assert "src/pages/Home.tsx:3 TS2304" in next(m[1] for m in model.seen[3] if m[0] == "tool" and "FAILED" in m[1])
    assert [e["ok"] for e in log.events if e["kind"] == "gate"] == [False, False, False]


def test_builder_stops_a_repeating_model(box, monkeypatch):
    view = say("", ("view", {"path": "src/App.tsx"}))
    outcome, _, _ = _run(box, monkeypatch, say("", PLAN), view, view, view, view)
    assert outcome.status == "stuck" and "same result" in outcome.reason and outcome.steps == 4


def test_builder_step_limit_checks_what_it_leaves(box, monkeypatch):
    outcome, _, log = _run(box, monkeypatch, say("", PLAN), say("", EDIT), max_steps=2)
    assert outcome.status == "step_limit" and outcome.gate_ok and outcome.checks == 1
    assert log.events[-1]["kind"] == "turn_end"


def test_a_site_that_fails_at_the_last_step_gets_a_few_more(tmp_path, monkeypatch):
    box = ScriptedSandbox(tmp_path / "site", checks=[ERROR]).create()
    fixed = say("", ("write", {"path": "src/a.ts", "content": "export const a = 1\n"}))
    outcome, model, _ = _run(box, monkeypatch, say("", PLAN), say("", EDIT), fixed, say("", ("check", {})), max_steps=2)
    assert outcome.gate_ok and outcome.steps == 4
    assert any(m[0] == "user" and "only to make it pass" in m[1] and "TS2304" in m[1] for m in model.seen[2])


def test_a_type_error_keeps_its_reason():
    from lib.verify.gate import parse_tsc
    issue, other = parse_tsc("src/a.tsx(22,5): error TS2345: Argument of type '" + "x" * 400 + "' is wrong.\n  Type 'A' is not 'B'.\n    Property 'id' is missing.\n"
                             "src/b.tsx(1,1): error TS2304: Cannot find name 'y'.\n")
    assert issue.message.endswith("Reason: Property 'id' is missing.") and other.message == "Cannot find name 'y'."


def test_names_a_package_does_not_have_are_told_at_once(tmp_path):
    from lib.verify.names import imported, unknown_names
    code = """import React, { useState, type FC as F } from "react";\nimport {\n  Heart,\n  ShopingCart,\n} from 'lucide-react';\nimport { mine } from "@/lib/mine";"""
    assert imported(code) == {"react": ["useState", "FC"], "lucide-react": ["Heart", "ShopingCart"]}

    class Box:
        calls = 0
        def exec(self, command, timeout=0):
            self.calls += 1
            return type("R", (), {"ok": True, "output": '{"react": ["useState", "FC"], "lucide-react": ["Heart", "ShoppingCart"]}'})()

    box, known = Box(), {}
    told = unknown_names(box, code, known)
    assert "nothing called ShopingCart" in told and "ShoppingCart" in told.split("have:")[1] and "Heart " not in told
    assert unknown_names(box, code, known) == told and box.calls == 1          # read once per package


def test_the_names_come_from_the_installed_packages():
    from lib.sandbox.sandbox import TEMPLATE
    from lib.verify.names import unknown_names
    if not (TEMPLATE / "node_modules" / "lucide-react").exists():
        pytest.skip("the template's packages are not installed")

    class Box:
        def exec(self, command, timeout=60):
            done = subprocess.run(command, cwd=TEMPLATE, capture_output=True, text=True, timeout=timeout)
            return type("R", (), {"ok": done.returncode == 0, "output": done.stdout})()

    told = unknown_names(Box(), 'import { Heart, NoSuchIcon } from "lucide-react"; import { Link, useRoute } from "react-router-dom"; import { a } from "not-installed";', {})
    assert [line.split(". ")[0] for line in told.splitlines()] == ["lucide-react has nothing called NoSuchIcon", "react-router-dom has nothing called useRoute"]


def test_builder_stops_at_the_spending_limit(box, monkeypatch):
    model = ScriptedModel(say("", PLAN), say("", EDIT), say("", EDIT), cost=0.6)
    monkeypatch.setattr(gateway, "_agent_once", model)
    log = RunLog("run1")
    with log.recording():
        outcome = builder.run_builder(box, "Build", AgenticConfig(), log)
    assert outcome.status == "budget" and outcome.steps == 3 and len(model.attempts) == 2


def test_tool_answers_for_bad_requests(box):
    tools = builder.Toolbox(box, RunLog("r"), planned=True)
    assert "not a package name" in tools.run("install", builder.InstallArgs(packages=["rm -rf /"])).content
    assert "not a site file" in tools.run("write", builder.WriteArgs(path="../evil.ts", content="x")).content
    assert "may not be changed" in tools.run("write", builder.WriteArgs(path="package.json", content="{}")).content
    assert "no such file" in tools.run("view", builder.ViewArgs(path="src/nope.tsx")).content
    assert "only text files" in tools.run("write", builder.WriteArgs(path="src/a.exe", content="x")).content
    assert tools.edit_seq == 0
    view = tools.run("view", builder.ViewArgs(path="src/App.tsx", start=1, end=2)).content
    assert "   1| " in view and "not shown" in view
    assert tools.run("search", builder.SearchArgs(query="BrowserRouter")).content.startswith("src/")


def test_trim_history_keeps_calls_with_their_results():
    messages = [AgentMessage("user", "task")]
    for n in range(10):
        messages.append(AgentMessage("assistant", "", tool_calls=[ToolCall(f"c{n}", "view", {"path": "a"})]))
        messages.append(AgentMessage("tool", "x" * 1000, tool_call_id=f"c{n}", name="view"))
    kept = builder.trim_history(messages, 4000)
    assert kept[0].content == "task" and kept[1].role == "user" and "removed" in kept[1].content
    assert kept[2].role == "assistant" and len(kept) < len(messages)
    for i, m in enumerate(kept):
        if m.role == "tool":
            assert kept[i - 1].role == "assistant" and kept[i - 1].tool_calls[0].id == m.tool_call_id
    assert builder.trim_history(messages, 10 ** 6) is messages


def test_edit_targets_finds_named_text(box):
    hits = builder.edit_targets(box, 'Change the heading "Page not found" to "Lost?"')
    assert hits and hits[0].startswith("src/pages/NotFound.tsx:")


# ---------------------------------------------------------------- the run log
def test_run_log_counts_cost_per_role_and_hides_keys(tmp_path, box, monkeypatch):
    path = tmp_path / "run.jsonl"
    model = ScriptedModel(say("", PLAN), say("", EDIT), say("", ("check", {})),
                          say("", ("complete", {"summary": "ok", "criteria_met": ["c1"]})), cost=0.01)
    monkeypatch.setattr(gateway, "_agent_once", model)
    seen_by_api = []
    log = RunLog("run9", jsonl_sink(path))
    with gateway.recording(seen_by_api.append), log.recording():
        builder.run_builder(box, "Build", single_agent(), log)
        log.add("note", text="my key is sk-" + "a" * 40)
    totals = log.totals()
    assert totals["roles"]["builder"]["requests"] == 4 and totals["total"]["cost_usd"] == 0.04
    assert len(seen_by_api) == 4                                   # llm_calls still gets every call
    events = read_jsonl(path)
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert {"turn_start", "reply", "tool", "gate", "model_call", "turn_end"} <= {e["kind"] for e in events}
    assert "sk-aaaa" not in path.read_text(encoding="utf-8")
    tool = next(e for e in events if e["kind"] == "tool" and e["name"] == "edit")
    assert tool["role"] == "builder" and tool["payload"]["arguments"]["path"] == "src/pages/Home.tsx"


def test_no_credit_is_said_in_plain_words_and_logged_in_full(monkeypatch):
    """The provider's own text talks about its billing page: the owner of a site can do nothing with it."""
    import httpx
    monkeypatch.setenv("BUILDER_PROVIDER", "openrouter")
    monkeypatch.setattr(gateway, "key_problem", lambda: "")
    monkeypatch.setattr(gateway.httpx, "post", lambda *a, **k: httpx.Response(402, json={"error": {"message": "visit https://billing", "code": 402}}))
    log = RunLog("r")
    with log.recording(), pytest.raises(gateway.ModelCallError) as caught:
        gateway.call_text("router", "s", "u")
    assert str(caught.value) == gateway.NO_CREDIT and "https://billing" in json.dumps(log.events)


def test_pinned_models_and_no_fallback(monkeypatch):
    monkeypatch.setenv("BUILDER_PROVIDER", "openrouter")
    monkeypatch.setenv("BUILDER_PROVIDER", "openrouter")
    config = AgenticConfig(models={"builder": "deepseek/deepseek-flash"}, fallbacks=False)
    assert gateway.model_for("builder") != "deepseek/deepseek-flash"
    with gateway.pinned_models(config.pinned(), config.fallbacks):
        assert gateway.model_for("builder") == "deepseek/deepseek-flash"
        assert gateway._fallback_model("builder") is None
    assert gateway._fallback_model("builder")
    with pytest.raises(ValueError):
        AgenticConfig(models={"wizard": "x"}).pinned()


# ---------------------------------------------------------------- the real thing, once
@needs_template
def test_real_gate_on_the_golden_template(tmp_path):
    site = LocalSandbox("real", tmp_path / "site").create()
    try:
        assert gate.run_gate(site).ok
        site.write_file("src/pages/Home.tsx", "export default function Home() { return <main><h1>{missing}</h1></main> }\n")
        result = gate.run_gate(site)
        assert not result.ok and result.failed_step == "typecheck"
        assert result.issues[0].file == "src/pages/Home.tsx" and result.issues[0].code == "TS2304"
    finally:
        site.stop()
        link = site.root / "node_modules"            # remove the link, never the shared packages behind it
        if link.exists():
            import os
            os.rmdir(link) if os.name == "nt" else link.unlink()


def test_a_whole_address_or_a_missing_slash_becomes_a_route():
    from lib.agents.planner import Page, Step
    assert Page(route="https://sample.invalid/", title="Home", purpose="x", sections=[]).route == "/"
    assert Page(route="about", title="About", purpose="x", sections=[]).route == "/about"
    assert Step(action="goto", path="http://localhost:5173/menu?x=1").path == "/menu"
    assert Step(action="click", role="button", name="Send").path is None


def test_the_gate_stops_secrets_and_unsafe_migrations(tmp_path):
    from lib.sandbox.sandbox import LocalSandbox, TEMPLATE
    box = LocalSandbox("gatecheck", tmp_path / "site")
    box.root.mkdir(parents=True)
    box.git("init", "-q")
    box.write_file("supabase/migrations/20260101120000_create_notes.sql",
                   "CREATE TABLE IF NOT EXISTS notes (id uuid primary key);\nALTER TABLE notes ENABLE ROW LEVEL SECURITY;\n")
    box.commit("first")
    assert gate.secret_issues(box) == [] and gate.migration_issues(box) == []

    box.write_file("src/lib/pay.ts", 'export const key = "sk_live_' + "4eC39HqLyjWDarjtT1zdp7dc" + '";\n')
    assert [i.code for i in gate.secret_issues(box)] == ["SECRET"]

    box.write_file("supabase/migrations/20260101120000_create_notes.sql", "DROP TABLE notes;\n")
    box.write_file("supabase/migrations/bad.sql", "CREATE TABLE things (id int);\n")
    codes = {(i.file.rsplit("/", 1)[-1], i.code) for i in gate.migration_issues(box)}
    assert ("20260101120000_create_notes.sql", "MIGRATION") in codes         # an old migration was edited
    assert ("20260101120000_create_notes.sql", "DESTRUCTIVE") in codes
    assert ("bad.sql", "MIGRATION") in codes                                  # bad name, no IF NOT EXISTS, no RLS

    # A grant to visitors passes only when the approved access matrix lets visitors do exactly that.
    for rel in ("supabase/migrations/20260101120000_create_notes.sql", "supabase/migrations/bad.sql"):
        box.git("checkout", "HEAD", "--", rel) if "create_notes" in rel else (box.root / rel).unlink()
    grant = "supabase/migrations/20260102120000_open_notes.sql"
    box.write_file(grant, "GRANT SELECT ON TABLE public.notes TO anon;\n")
    assert [i.code for i in gate.migration_issues(box)] == ["DESTRUCTIVE"]     # no matrix: never
    box.write_file("spec/access-matrix.yaml", "tables:\n- table: notes\n  anon: {select: allow}\n  owner: {select: allow}\n")
    assert gate.migration_issues(box) == []
    for wider in ("GRANT SELECT, INSERT ON notes TO anon;", "GRANT ALL ON notes TO anon;", "GRANT SELECT ON secrets TO anon;",
                  "GRANT SELECT ON ALL TABLES IN SCHEMA public TO anon;"):
        box.write_file(grant, wider + "\n")
        found = gate.migration_issues(box)
        assert [i.code for i in found] == ["DESTRUCTIVE"] and "does not let visitors" in found[0].message, wider
    (box.root / grant).unlink()

    added = box.overlay(TEMPLATE.with_name("supabase"))
    assert "src/integrations/supabase/client.ts" in added and box.overlay(TEMPLATE.with_name("supabase")) == []



# ---------------------------------------------------------------- errors only a browser shows (component 8)
def test_complete_is_refused_while_the_browser_shows_errors_but_never_more_than_twice(box, monkeypatch):
    from lib.agents import qa
    box.start_preview = lambda: "http://site"
    monkeypatch.setattr(qa, "runtime_errors", lambda base, routes, limit=5, database="": ["/: the page crashed: x is not defined"])
    tools = builder.Toolbox(box, RunLog("r"), planned=True, browser=True)
    tools.run("check", builder.NoArgs())
    done = builder.CompleteArgs(summary="done", criteria_met=[])
    first, second, third = (tools.run("complete", done).content for _ in range(3))
    assert first.startswith("Refused") and "x is not defined" in first and second.startswith("Refused")
    assert third == "Done." and "browser_logs" in [t.name for t in tools.offered()]
    assert "the page crashed" in tools.run("browser_logs", builder.NoArgs()).content


def test_a_browser_that_cannot_start_never_blocks_the_builder(box):
    tools = builder.Toolbox(box, RunLog("r"), planned=True, browser=True)      # this sandbox has no preview
    tools.run("check", builder.NoArgs())
    assert tools.run("complete", builder.CompleteArgs(summary="done", criteria_met=[])).content == "Done."


def test_gate_scans_the_built_bundle_for_secrets(tmp_path):
    """A key can reach the browser through a VITE_ variable with no trace in the tracked source."""
    class Leaky(ScriptedSandbox):
        def exec(self, command, timeout=300):
            if command[0] == "node":
                return ExecResult(0, '{"dist/assets/index.js": "const k=\\"sk-or-' + "a" * 30 + '\\""}', 0.1)
            return super().exec(command, timeout)
    result = gate.run_gate(Leaky(tmp_path / "site").create())
    assert not result.ok and result.failed_step == "bundle" and "inside the built site" in result.issues[0].message
    assert gate.run_gate(ScriptedSandbox(tmp_path / "clean").create()).ok
