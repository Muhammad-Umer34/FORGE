"""Grounding rules (v6 Section 9, D-113, D-134). No model calls."""
from agents.catalogue import load_catalogue
from agents.clarification import grounding, slots
from agents.state import ClarificationState, Limits, RequestedItem

CAT = load_catalogue()


def state(**kwargs) -> ClarificationState:
    return ClarificationState(slots=slots.init_slots(), **kwargs)


def item(item_id="i1", text="thing", **kwargs) -> RequestedItem:
    return RequestedItem(item_id=item_id, text=text, evidence=text, **kwargs)


def test_evidence_must_appear_in_user_text():
    assert grounding.evidence_found("show our menu", "Please show our menu and prices")
    assert grounding.evidence_found("menu prices", "show our menu and the prices")
    assert not grounding.evidence_found("online booking", "a bakery website with a menu")
    assert not grounding.evidence_found("", "anything")


def test_baseline_is_a_template_not_a_limit():
    c = state()
    assert grounding.choose_baseline(c, CAT) == "brochure"
    c.is_business = False
    assert grounding.choose_baseline(c, CAT) is None          # e.g. a wedding site: allowed, no baseline
    grounding.add_match(c, CAT, "booking", "user_stated")
    assert grounding.choose_baseline(c, CAT) == "booking"
    c.baseline_hint = "portfolio"
    assert grounding.choose_baseline(c, CAT) == "portfolio"


def site(c) -> dict[str, str]:
    return dict(grounding.site_feature_ids(c, CAT))


def test_chosen_baseline_gets_its_core_feature():          # D-149
    c = state(baseline_hint="catalog")
    assert site(c)["product-grid"] == "baseline_default"
    grounding.add_match(c, CAT, "order-request", "user_delegated")   # an order form is not the main feature
    assert "product-grid" in site(c)
    c.business_type = "bakery"
    assert "menu-catalog" in site(c) and "product-grid" not in site(c)


def test_core_feature_is_not_added_when_present_or_removed():
    c = state(baseline_hint="catalog", business_type="bakery")
    grounding.add_match(c, CAT, "menu-catalog", "user_stated")
    assert [f for f in site(c) if f in ("product-grid", "menu-catalog")] == ["menu-catalog"]
    c2 = state(baseline_hint="catalog", removed_feature_ids=["product-grid"])
    assert "product-grid" not in site(c2) and "menu-catalog" not in site(c2)   # unticked stays unticked


def test_core_feature_for_booking_and_none_for_brochure():
    assert "booking" in site(state(baseline_hint="booking"))
    brochure = site(state(baseline_hint="brochure"))
    assert set(brochure) == {"about-story", "services-overview", "contact-info"}


def test_pages_start_with_home_and_follow_features():
    c = state()
    grounding.add_match(c, CAT, "menu-catalog", "user_stated")
    grounding.add_match(c, CAT, "order-request", "user_confirmed")
    pages = grounding.site_pages(c, CAT)
    assert pages[0] == "home"
    assert {"menu", "order", "contact"} <= set(pages)


def test_extras_fit_the_business_and_are_capped():
    c = state(business_type="bakery")
    grounding.propose_extras(c, CAT, Limits(max_extras_shown=3))
    usual = [e for e in c.proposed_extras if e.reason == "Most sites like this have it"]      # D-463: baseline defaults
    other = [e for e in c.proposed_extras if e not in usual]
    assert c.proposed_extras and len(other) <= max(0, 3 - len(usual))
    assert all(e.status == "pending" for e in c.proposed_extras)
    assert all(CAT.features[e.feature_id].inclusion == "suggest" for e in other)

