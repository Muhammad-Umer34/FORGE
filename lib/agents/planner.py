"""
The Router and the Planner (plan components 2 and 3).

Router: sorts a message (new site, edit, question) and says whether it needs a backend. Keys pasted into the chat
are removed before any model sees the message.

Planner: asks a few clarifying questions (the answers come back as the owner's next message, VibeSDK's
ask_questions idea), then writes the spec as files the other roles read: spec/sitemap.json,
spec/design-tokens.json and spec/acceptance.yaml. The acceptance tests are steps a script can run, so the system's
own QA needs no model to click through them. Code checks the spec before anyone builds from it.
"""
import json
from typing import Literal

import yaml
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from lib.models import gateway
from lib.agents import prompts
from lib.backend.access_matrix import AccessMatrix, DataModel, check_against_model, dump_matrix, plain_words
from lib.backend.secret_scan import scrub
from lib.models.config import TASKS
from lib.sandbox.sandbox import Sandbox

MAX_PAGES = 6


class Route(BaseModel):
    kind: Literal["new_site", "edit", "question"]
    needs_backend: bool = False
    reason: str = ""


class Question(BaseModel):
    text: str
    options: list[str] = Field(default_factory=list, description="2 to 4 suggested answers")


class Questions(BaseModel):
    questions: list[Question] = Field(default_factory=list, max_length=5)


class Section(BaseModel):
    name: str
    shows: str


def as_route(value):
    """Models sometimes give a whole address ("https://site.example/about") or forget the slash: keep the path."""
    if not isinstance(value, str) or not value.strip():
        return value
    path = urlsplit(value.strip()).path if "://" in value else value.strip()
    return "/" + path.lstrip("/")


class Page(BaseModel):
    route: str = Field(description='"/" for the home page, "/about" for others')
    title: str
    purpose: str
    sections: list[Section]
    _route = field_validator("route", mode="before")(as_route)


class Tokens(BaseModel):
    primary: str
    secondary: str
    accent: str
    background: str
    foreground: str
    muted: str
    heading_font: str
    body_font: str
    radius: str = "0.5rem"
    tone: str = ""


class Step(BaseModel):
    action: Literal["goto", "click", "fill", "expect_text", "expect_role", "expect_url"]
    path: str | None = Field(None, description="goto and expect_url: the route")
    role: str | None = Field(None, description="click and expect_role: the ARIA role")
    name: str | None = Field(None, description="click and expect_role: the visible name")
    label: str | None = Field(None, description="fill: the field's label")
    value: str | None = Field(None, description="fill: what to type")
    text: str | None = Field(None, description="expect_text: visible text")
    _path = field_validator("path", mode="before")(as_route)


class Test(BaseModel):
    __test__ = False                       # not a pytest class
    id: str
    name: str
    steps: list[Step]


class Spec(BaseModel):
    sitemap: list[Page]
    design_tokens: Tokens
    acceptance: list[Test]


_NEEDS = {"goto": ("path",), "expect_url": ("path",), "click": ("role", "name"), "expect_role": ("role", "name"),
          "fill": ("label", "value"), "expect_text": ("text",)}


def spec_problems(spec: Spec) -> list[str]:
    """Plain sentences for what code can see is wrong with a spec; empty when it can be built from."""
    problems = []
    routes = [p.route for p in spec.sitemap]
    if "/" not in routes:
        problems.append('There is no home page: one page must have the route "/".')
    if len(set(routes)) != len(routes):
        problems.append("Two pages share a route.")
    if len(routes) > MAX_PAGES:
        problems.append(f"There are {len(routes)} pages; the most is {MAX_PAGES}.")
    for page in spec.sitemap:
        if not page.route.startswith("/"):
            problems.append(f'The route "{page.route}" must start with "/".')
        if not page.sections:
            problems.append(f'The page "{page.title}" has no sections.')
    if not spec.acceptance:
        problems.append("There are no acceptance tests.")
    for test in spec.acceptance:
        if not test.steps or test.steps[0].action != "goto":
            problems.append(f'Test "{test.name}" must start with a goto step.')
        for n, step in enumerate(test.steps, 1):
            missing = [f for f in _NEEDS[step.action] if not getattr(step, f)]
            if missing:
                problems.append(f'Test "{test.name}" step {n} ({step.action}) needs: {", ".join(missing)}.')
            if step.action in ("goto", "expect_url") and step.path and step.path.split("?")[0].split("#")[0] not in routes:
                problems.append(f'Test "{test.name}" step {n} goes to "{step.path}", which is not a page.')
    return problems


def route_message(message: str, has_site: bool, use_model: bool, budget_usd: float | None = None) -> tuple[Route, str, list[str]]:
    """(route, the message without pasted keys, the kinds of keys removed)."""
    clean, removed = scrub(message)
    if not use_model:
        return Route(kind="edit" if has_site else "new_site", reason="router off"), clean, removed
    site = "A site already exists for this project." if has_site else "There is no site yet."
    route, _ = gateway.call_structured(TASKS["router"], Route, prompts.ROUTER, f"{site}\n\nThe message:\n{clean}", budget_usd)
    if not has_site and route.kind == "edit":
        route.kind = "new_site"                           # nothing to edit yet
    return route, clean, removed


def ask_questions(request: str, budget_usd: float | None = None) -> list[Question]:
    found, _ = gateway.call_structured(TASKS["planner"], Questions, prompts.PLANNER_QUESTIONS,
                                       f"The owner's request:\n{request}", budget_usd)
    return found.questions[:5]


def answers_text(questions: list[dict], answers: list[str]) -> str:
    pairs = [f"- {q['text']} {a}" for q, a in zip(questions, answers) if a and a.strip()]
    return "The owner's answers:\n" + "\n".join(pairs) if pairs else ""


# A site with data is tested before it is connected to a Supabase project, so no account can be made yet. A test
# that signs up can only fail, and it pushed the Builder to fake a sign-up to make it pass.
NO_ACCOUNT_TESTS = ("This site saves data and has sign-in. It is tested before it is connected to its database, so the "
                    "acceptance tests must not create an account, sign in, sign out or save anything, and must not open "
                    "a page that needs a signed-in user. Test what a visitor sees: each public page opens with its "
                    "heading, the sign-in form has its labelled fields and its buttons, the links between public pages "
                    "work. Who can see and change the data is tested separately, on the database itself.")


def write_plan(request: str, answers: str = "", change: str = "", budget_usd: float | None = None,
               has_database: bool = False) -> Spec:
    """The spec for a request. One repair round when code finds problems; a spec that is still wrong raises ValueError."""
    user = f"The owner's request:\n{request}"
    if has_database:
        user += f"\n\n{NO_ACCOUNT_TESTS}"
    if answers:
        user += f"\n\n{answers}"
    if change:
        user += f"\n\nThe owner read your first plan and asked for this change:\n{change}"
    spec, _ = gateway.call_structured(TASKS["planner"], Spec, prompts.PLANNER_SPEC, user, budget_usd)
    problems = spec_problems(spec)
    if problems:
        fix = f"{user}\n\nYour plan had these problems. Write the whole plan again without them:\n- " + "\n- ".join(problems)
        spec, _ = gateway.call_structured(TASKS["planner"], Spec, prompts.PLANNER_SPEC, fix, budget_usd)
        problems = spec_problems(spec)
        if problems:
            raise ValueError("The plan could not be made buildable: " + " ".join(problems[:3]))
    return spec


def save_spec(sandbox: Sandbox, spec: Spec) -> None:
    """The spec as files: how the roles talk to each other (plan: files, not long chat)."""
    sandbox.write_file("spec/sitemap.json", json.dumps([p.model_dump() for p in spec.sitemap], indent=2, ensure_ascii=False) + "\n")
    sandbox.write_file("spec/design-tokens.json", json.dumps(spec.design_tokens.model_dump(), indent=2, ensure_ascii=False) + "\n")
    tests = [t.model_dump(exclude_none=True) for t in spec.acceptance]
    sandbox.write_file("spec/acceptance.yaml", yaml.safe_dump({"tests": tests}, sort_keys=False, allow_unicode=True))


def load_tests(sandbox: Sandbox) -> list[Test]:
    try:
        data = yaml.safe_load(sandbox.read_file("spec/acceptance.yaml")) or {}
    except Exception:
        return []
    return [Test.model_validate(t) for t in data.get("tests", [])]


def plan_card(spec: Spec) -> str:
    """The plan in plain words, for the owner to approve."""
    lines = [f"{len(spec.sitemap)} page(s):"]
    for page in spec.sitemap:
        lines.append(f"- {page.title} ({page.route}): {page.purpose} Sections: {', '.join(s.name for s in page.sections)}.")
    t = spec.design_tokens
    lines.append(f"Look: {t.tone or 'clean'}; main colour {t.primary}, accent {t.accent}; headings in {t.heading_font.split(',')[0]}.")
    lines.append(f"It will be checked with {len(spec.acceptance)} tests, for example: {spec.acceptance[0].name}.")
    return "\n".join(lines)


class BackendPlan(BaseModel):
    data_model: DataModel
    access: AccessMatrix


def write_backend_plan(sandbox: Sandbox, request: str, answers: str = "", budget_usd: float | None = None) -> list[str]:
    """Phase 2: the data model and the access matrix, saved as spec/data-model.json and spec/access-matrix.yaml (the
    database checks read them). Returns the matrix in plain words for the plan card. One repair round."""
    user = f"The owner's request:\n{request}" + (f"\n\n{answers}" if answers else "")
    found, _ = gateway.call_structured(TASKS["planner"], BackendPlan, prompts.PLANNER_DATA, user, budget_usd)
    if problems := check_against_model(found.access, found.data_model):
        fix = f"{user}\n\nYour last answer had these problems. Send it again, corrected:\n- " + "\n- ".join(problems)
        found, _ = gateway.call_structured(TASKS["planner"], BackendPlan, prompts.PLANNER_DATA, fix, budget_usd)
        if problems := check_against_model(found.access, found.data_model):
            raise ValueError("; ".join(problems))
    sandbox.write_file("spec/data-model.json", json.dumps(found.data_model.model_dump(), indent=2) + "\n")
    sandbox.write_file("spec/access-matrix.yaml", dump_matrix(found.access))
    return plain_words(found.access)


def plan_view(spec: Spec) -> dict:
    """The same plan as data, for the studio's plan card."""
    t = spec.design_tokens
    return {"pages": [{"title": p.title, "route": p.route, "purpose": p.purpose, "sections": [s.name for s in p.sections]}
                      for p in spec.sitemap],
            "look": {"tone": t.tone or "clean", "primary": t.primary, "secondary": t.secondary, "accent": t.accent,
                     "background": t.background, "foreground": t.foreground,
                     "heading_font": t.heading_font.split(",")[0].strip("'\" "), "body_font": t.body_font.split(",")[0].strip("'\" ")},
            "tests": [test.name for test in spec.acceptance]}


def builder_task(request: str, answers: str, spec: Spec | None, overview: str) -> str:
    parts = [f"The owner's request:\n{request}"]
    if answers:
        parts.append(answers)
    if spec:
        parts.append("The plan is in spec/sitemap.json, spec/design-tokens.json and spec/acceptance.yaml. Read them "
                     "first and build exactly that: every page and section, the tokens as the theme, and the exact "
                     "visible words the acceptance tests use.")
    parts.append(overview)
    return "\n\n".join(parts)
