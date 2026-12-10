"""The shared contract of the forge-next work (D-400, contract section 6): the shapes both halves code against.
No model calls, no database."""
import json
from pathlib import Path

import pytest

from agents import catalogue
from agents.orchestrator.progress import ProgressEvent, progress_event
from agents.state import (STATE_VERSION, BriefFeature, BusinessFact, ClarifiedBrief, ConfirmationState, Limits,
                          SiteLocale)

ROOT = Path(__file__).resolve().parents[1]


def test_brief_has_a_locale_with_safe_defaults():
    locale = ClarifiedBrief().locale
    assert locale == SiteLocale(country_code="", currency="", time_zone="UTC", language="en")
    uk = ClarifiedBrief(locale={"country_code": "44", "currency": "£", "time_zone": "Europe/London"})
    assert uk.locale.currency == "£" and uk.locale.language == "en"


def test_brief_pages_may_have_any_name():
    brief = ClarifiedBrief(pages=[{"name": "Admissions", "sections": []}, {"name": "Courses", "sections": []}])
    assert [p["name"] for p in brief.pages] == ["Admissions", "Courses"]


def test_feature_says_page_data_and_visitor_action():
    f = BriefFeature(id="fee-estimator", name="Fee estimator", priority="must", source="user_stated")
    assert (f.page, f.needs_data, f.visitor_action) == (None, False, "")
    f = BriefFeature(id="fee-estimator", name="Fee estimator", priority="must", source="user_stated",
                     page="Fees", needs_data=True, visitor_action="picks a case type and sees a rough fee")
    assert f.page == "Fees" and f.needs_data


def test_any_fact_key_with_a_label():
    fact = BusinessFact(key="friday_opening_time", value="3 pm", owner_words="on Fridays we open at 3",
                        label="Opening time on Fridays")
    assert fact.label == "Opening time on Fridays"


def test_confirmation_accepts_theme_source():
    assert ConfirmationState(decision="theme_source").decision == "theme_source"


def test_limits_and_state_version():
    limits = Limits()
    assert (limits.max_custom_features, limits.max_custom_entities, limits.max_plan_edits,
            limits.max_chat_messages) == (8, 6, 5, 40)
    assert STATE_VERSION >= 3


def test_flags_default_on():
    """Real use runs with every agent on unless .env says "off"; tests/conftest.py turns off the ones that start
    servers, builds or site schemas. Settings read the environment once at import, so the defaults are read here."""
    source = (ROOT / "backend" / "core" / "config.py").read_text(encoding="utf-8")
    for flag in ("FORGE_PREVIEW", "FORGE_BUILD_GATE", "FORGE_DATABASE", "FORGE_CHAT_AGENT"):
        assert f'os.getenv("{flag}", "on")' in source


def test_every_capability_has_a_kind_and_only_impossible_ones_refuse():
    raw = json.loads((ROOT / "components" / "unsupported_capabilities.json").read_text(encoding="utf-8"))
    assert all(e["kind"] in catalogue.CAPABILITY_KINDS for e in raw)
    impossible, custom_ok = catalogue.impossible_capabilities(), catalogue.custom_ok_capabilities()
    assert set(impossible) | set(custom_ok) == {e["capability_id"] for e in raw}
    assert not set(impossible) & set(custom_ok)
    assert {"online-payments", "user-accounts-login", "ai-chatbot-live-chat"} <= set(impossible)
    assert {"countdown-timer", "virtual-tour-360", "nearest-branch-finder", "live-streaming-webinars",
            "multi-language-switch"} <= set(custom_ok)


def test_progress_event_shape():
    event = progress_event("plan", "design_site", "Designing your pages", 2, 5)
    assert event == {"type": "progress", "stage": "plan", "step": "design_site", "label": "Designing your pages",
                     "done": 2, "total": 5}
    with pytest.raises(ValueError):
        ProgressEvent(stage="deploy", step="x", label="", done=0, total=1)


def test_request_statuses_include_planning_and_built():
    from typing import get_args

    from backend.models.requests import RequestStatus
    from backend.services.requests import ACTIVE_STATUSES
    assert {"planning", "built"} <= set(get_args(RequestStatus)) <= set(ACTIVE_STATUSES) | {
        "out_of_scope", "failed", "cancelled", "reply"}
    migration = (ROOT / "backend" / "migrations" / "versions" / "0013_planning_built_statuses.py").read_text()
    assert "'planning'" in migration or '"planning"' in migration


def test_unusual_request_set():
    data = json.loads((ROOT / "scripts" / "unusual_requests.json").read_text(encoding="utf-8"))
    rows = data["requests"]
    assert [r["id"] for r in rows] == [f"U{i:02d}" for i in range(1, 13)]
    assert all(r["text"] and isinstance(r["chat"], dict) and isinstance(r["build"], dict) for r in rows)


def test_dead_search_files_are_gone():
    assert not (ROOT / "agents" / "retrieval" / "search.py").exists()
    assert not (ROOT / "components" / "component_embeddings.json").exists()
    assert "docs/*.md merge=union" in (ROOT / ".gitattributes").read_text()
