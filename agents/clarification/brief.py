# D:\FYP\FORGE-1\agents\clarification\brief.py
"""
Brief assembly (code only), the clarified_text template (D-117), the code checks and the
mechanical repair, and the confirmation screen payload (D-106, D-118).
The brief carries feature ids only; Context Retrieval chooses components (D-116).
"""
import re

from agents.catalogue import Catalogue
from agents.clarification import grounding, profile
from agents.planning import data_patterns
from agents.clarification.schemas import NO_VISITOR_ACTION, VISITOR_ACTION_FEATURES
from agents import theming
from agents.clarification.slots import VISITOR_ACTION_LABELS, get_slot
from agents.state import (
    BriefFeature, ClarificationState, ClarifiedBrief, CoveredRequest, HeardLine, Limits, UnsupportedItem,
)

_MUST_SOURCES = {"user_stated", "user_confirmed", "user_delegated"}
_EMBED_FEATURES = {"location-map": "map", "video": "video", "whatsapp-chat": "whatsapp"}
_ACTION_PHRASES = {
    "contact-form": "send you a message",
    "order-request": "send an order request",
    "booking": "book a time",
    "whatsapp-chat": "message you on WhatsApp",
}
_LIMIT_REASON = "More than one website of this size can include."


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def _custom_id(item, taken: set[str]) -> str:
    """From the name when it gives one; else from the item id, so Urdu or emoji names never collide (KI-06)."""
    fid = "custom-" + (_slug(item.text) or _slug(item.item_id))
    return fid if fid not in taken else f"{fid}-{_slug(item.item_id)}"


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def draft_brief(c: ClarificationState, cat: Catalogue, version: int = 1) -> ClarifiedBrief:
    features: list[BriefFeature] = []
    for fid, source in grounding.site_feature_ids(c, cat):
        match = next((m for m in c.matches if m.feature_id == fid), None)
        features.append(BriefFeature(
            id=fid,
            name=cat.features[fid].name,
            priority="must" if source in _MUST_SOURCES else "should",
            source=source,
            requested_item_id=match.requested_item_id if match else None,
        ))
    for item in grounding.custom_items(c):
        features.append(BriefFeature(
            id=_custom_id(item, {f.id for f in features}), name=item.text, description="Custom feature: needs generated code",
            priority="must", source="user_stated", tier="custom", requested_item_id=item.item_id,
        ))

    feature_ids = [f.id for f in features if f.tier == "catalogued"]
    pages = [
        {"name": page, "sections": [fid for fid in feature_ids if (cat.features[fid].main_page or "home") == page]}
        for page in grounding.site_pages(c, cat)
    ]

    unsupported = []
    for item in c.requested_items:
        if item.resolution != "unsupported":
            continue
        if item.resolved_to == "limit":
            unsupported.append(UnsupportedItem(asked=item.text, group="limit", reason=_LIMIT_REASON,
                                               acknowledged_by_user=True))
            continue
        cap = cat.capabilities.get(item.resolved_to or "")
        unsupported.append(UnsupportedItem(
            asked=item.text,
            capability_id=cap.capability_id if cap else None,
            group=cap.group if cap else "unknown",
            reason=cap.reason if cap else "This outside service is not something FORGE can connect to.",
            alternative_text=cap.alternative_text if cap else "",
            alternative_feature_ids=list(cap.alternative_feature_ids) if cap else [],
            acknowledged_by_user=item.alternative_accepted,
        ))

    brief = ClarifiedBrief(
        covered=covered_requests(c),
        version=version,
        baseline=grounding.choose_baseline(c, cat),
        business_type=c.business_type,
        goal=c.goal or "",
        audience=c.audience or "",
        content_notes=[i.text for i in c.requested_items if i.resolution == "noted" and i.resolved_to == "content"],
        style_notes=[i.text for i in c.requested_items if i.resolution == "noted" and i.resolved_to == "style"],
        style_reference=style_reference(c),
        features=features,
        pages=pages,
        content_needs=sorted({k for fid in feature_ids for k in cat.features[fid].content_needs}),
        theme=chosen_theme(c),
        integrations=[{"kind": _EMBED_FEATURES[fid], "feature_id": fid} for fid in feature_ids if fid in _EMBED_FEATURES],
        unsupported=unsupported,
        assumptions=list(c.assumptions),
        data_choices={**profile.locked_choices(c)[0], **c.data_choices},      # the owner's own answers win
        visitor_details=list(c.visitor_details),
        service_areas=list(c.service_areas),
        profile=[f.model_copy() for f in c.profile],
    )
    brief.heard = heard_lines(c, cat, brief)
    brief.clarified_text = clarified_text(brief, c)
    return brief


_FACT_LINES = ("branches", "delivery_radius_km", "fulfilment", "notice_hours")


def _option_label(recipe: str, switch: str, value: str) -> str:
    sw = next((s for s in data_patterns.load()[recipe]["switches"] if s["id"] == switch), {})
    return next((o["label"] for o in sw.get("options", []) if o["value"] == value), "")


def _answer_label(c: ClarificationState, item) -> str:
    """The choice the owner made for one request, in the words of the option they picked."""
    q = next((q for q in c.questions if q.slot == f"item:{item.item_id}" and q.answer_option_ids), None)
    return next((o.label for o in q.options if o.option_id == q.answer_option_ids[0]), "") if q else ""


_FULFILMENT_WORDS = {"both": "Delivery and takeaway", "delivery": "Delivery", "pickup": "Takeaway (pick-up)"}
_FULFILMENT_DETAIL = {"both": "Customers choose pickup or delivery on the order form.",
                      "delivery": "Customers give a delivery address on the order form.",
                      "pickup": "Customers pick their order up; the order form asks no address."}


def heard_lines(c: ClarificationState, cat: Catalogue, brief: ClarifiedBrief) -> list[HeardLine]:
    """"What we heard from you" (Day 4): one line for each request and each fact that shapes the site, each marked
    Included, Your choice (the owner decided, or let us decide) or Not possible, so nothing is lost without a word."""
    lines: list[HeardLine] = []
    covered = {x.asked: x for x in brief.covered}
    matches = {m.requested_item_id: m for m in c.matches if m.requested_item_id}
    for item in c.requested_items:
        if item.retracted or item.resolution == "dropped_by_user":
            continue
        match = matches.get(item.item_id)
        if item.resolution == "covered" and item.text in covered:
            lines.append(HeardLine(asked=item.text, status="Included", detail=covered[item.text].how))
        elif item.resolution == "unsupported":
            cap = cat.capabilities.get(item.resolved_to or "")
            note = (cap.alternative_text or cap.reason) if cap else "This is not something FORGE can connect to."
            lines.append(HeardLine(asked=item.text, status="Not possible", detail=note))
        elif item.resolution == "feature" and item.resolved_to in cat.features:
            chosen = item.alternative_accepted or (match is not None and match.source in ("user_confirmed", "user_delegated"))
            lines.append(HeardLine(asked=item.text, status="Your choice" if chosen else "Included",
                                   detail=_answer_label(c, item) or cat.features[item.resolved_to].name))
        elif item.resolution == "custom":
            lines.append(HeardLine(asked=item.text, status="Included", detail="A special feature built for you."))
        elif item.resolution == "noted":
            if profile.covered(c, item.text, facts_only=True):
                continue                                   # the owner's facts say it better (delivery, branches)
            lines.append(HeardLine(asked=item.text, status="Included", detail="Kept in mind for the look and the words."))
    locked, _ = profile.locked_choices(c)
    for key in _FACT_LINES:
        fact = next((f for f in c.profile if f.key == key and f.sure), None)
        if fact is None or any(fact.owner_words.lower() in l.asked.lower() or l.asked.lower() in fact.owner_words.lower()
                               for l in lines):
            continue                                                       # an item already says the same words
        status = "Included" if fact.source == "said" else "Your choice"
        if key == "branches" and fact.value.isdigit() and int(fact.value) >= 2:
            lines.append(HeardLine(asked=f"{fact.value} branches", status=status,
                                   detail="One card for each branch on the location section; add each address in your business details."))
        elif key == "delivery_radius_km":
            lines.append(HeardLine(asked=f"Delivery within {fact.value} km", status=status,
                                   detail="Shown on your site and order form. FORGE does not check distances."))
        elif key == "fulfilment" and "orders.fulfilment" in locked:
            value = locked["orders.fulfilment"]               # own words: the owner's text may repeat the radius line
            lines.append(HeardLine(asked=_FULFILMENT_WORDS.get(value, "How customers get their order"), status=status,
                                   detail=_FULFILMENT_DETAIL.get(value) or _option_label("orders", "fulfilment", value)))
        elif key == "notice_hours":
            if "orders.prep_hours" in locked:
                lines.append(HeardLine(asked=f"{fact.value} hours notice for an order", status=status,
                                       detail="Orders can only be placed that long before they are needed."))
            else:
                lines.append(HeardLine(asked=f"{fact.value} hours notice for an order", status="Not possible",
                                       detail="We can set the notice to 2 hours, 1 day or 2 days.", fixed_by_change=True))
    return lines


def covered_requests(c: ClarificationState) -> list[CoveredRequest]:
    """Requests an existing field already does, said in plain words (Day 3)."""
    fields = data_patterns.switch_fields()
    out = []
    for item in c.requested_items:
        known = fields.get(item.resolved_to or "")
        if item.resolution == "covered" and known:
            out.append(CoveredRequest(
                asked=item.text, field=item.resolved_to or "",
                how=f'Already part of your site: in Site data, turn "{known["label"]}" off for a row of '
                    f'"{known["entity_label"]}" and it disappears from your site.'))
    return out


def style_reference(c: ClarificationState) -> dict | None:
    """The look of what the user showed us (D-237): a website they like (D-166) and/or a screenshot (D-164). Planning
    designs the site's direction from it, preferring it over its own taste; without it Planning works from the
    business type. Only the shape-relevant facts, no URL path or page content."""
    ref, shot = c.reference_style or {}, c.screenshot_style or {}
    if not (ref or shot):
        return None
    out = {"from": [k for k, v in (("website", ref), ("screenshot", shot)) if v]}
    if ref:
        out |= {"site": ref.get("host"), "corners": ref.get("corners"),
                "images": ref.get("images"), "rhythm": ref.get("rhythm"), "type_scale": ref.get("type_scale"),
                "corner_radius": ref.get("radius"), "feel": ref.get("personality"),
                "dark": ref.get("is_dark"), "heading_font": ref.get("heading_font_source")}
    if shot and "dark" not in out:
        out["dark"] = shot.get("is_dark")
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def theme_candidates(c: ClarificationState) -> list[dict]:
    """Three generated themes for this request (D-157). Deterministic: same request, same themes."""
    return theming.candidates(c.business_type, c.personality, c.hue_family, c.brand_colour, c.prefers_dark,
                              logo_colour=c.logo_colour, screenshot=c.screenshot_style, reference=c.reference_style)


def chosen_theme(c: ClarificationState) -> dict:
    """The theme the user picked on the confirmation screen, else the pre-selected candidate."""
    themes = theme_candidates(c)
    picked = get_slot(c, "style").values
    return next((t for t in themes if picked and t["theme_id"] == picked[0]), None) or next(t for t in themes if t["selected"])


def clarified_text(brief: ClarifiedBrief, c: ClarificationState) -> str:
    """Plain-language summary built only from the brief, so it cannot invent anything (D-117)."""
    parts = []
    n = len(brief.pages)
    if brief.business_type:
        parts.append(f"A {n}-page website for {_article(brief.business_type)} {brief.business_type}.")
    else:
        parts.append(f"A {n}-page website.")
    if brief.goal:
        parts.append(f"Goal: {brief.goal.rstrip('.')}.")
    if brief.audience:
        parts.append(f"For: {brief.audience.rstrip('.')}.")
    actions = [f.id for f in brief.features if f.id in VISITOR_ACTION_FEATURES]
    if actions:
        phrases = [_ACTION_PHRASES[a] for a in actions]
        joined = phrases[0] if len(phrases) == 1 else ", ".join(phrases[:-1]) + " or " + phrases[-1]
        parts.append(f"Visitors can {joined}.")
    elif NO_VISITOR_ACTION in get_slot(c, "visitor_actions").values:
        parts.append("The site shows information only; visitors do not send anything through it.")
    names = [f.name.rstrip(".") for f in brief.features if f.id not in VISITOR_ACTION_FEATURES]
    if names:
        parts.append("It includes: " + ", ".join(names) + ".")
    if brief.theme:
        parts.append(f"Look: {brief.theme['label']}, with {brief.theme['fonts']['heading']} headings.")
    if brief.service_areas:                              # D-269
        parts.append("Delivers only to: " + ", ".join(brief.service_areas) + ".")
    if brief.covered:                                    # Day 3
        parts.append("Already covered by your site: " + "; ".join(x.asked.rstrip(".") for x in brief.covered) + ".")
    if radius := profile.delivery_radius(brief):         # Day 2
        parts.append(f"Delivers within {radius} km of the business.")
    if brief.visitor_details:                            # D-246
        parts.append("Visitors also tell you: " + ", ".join(brief.visitor_details) + ".")
    for q in c.questions:                                # the owner's data answers (D-244)
        if q.kind == "F" and q.answer_kind == "option" and q.answer_option_ids:
            label = next((o.label for o in q.options if o.option_id == q.answer_option_ids[0]), "")
            if label:
                parts.append(f"{q.text} {label}.")
    for u in brief.unsupported:
        note = u.alternative_text or u.reason
        parts.append(f'Not included: "{u.asked}" ({note.rstrip(".")}).')
    return " ".join(parts)


def code_checks(brief: ClarifiedBrief, c: ClarificationState, cat: Catalogue, limits: Limits) -> list[str]:
    """The checks from v6 Section 11. An empty list means the brief passed."""
    issues = []
    try:
        ClarifiedBrief.model_validate(brief.model_dump())
    except Exception as error:  # pydantic ValidationError
        issues.append(f"schema: {error}")
    open_items = [i.text for i in c.requested_items if i.resolution in ("unresolved", "ambiguous")]
    if open_items:
        issues.append("unresolved requested items: " + ", ".join(open_items))
    for f in brief.features:
        if f.tier == "catalogued" and f.id not in cat.features:
            issues.append(f"unknown feature id: {f.id}")
    unsupported_ids = {i.item_id for i in c.requested_items if i.resolution == "unsupported"}
    for f in brief.features:
        if f.requested_item_id in unsupported_ids and f.source == "user_stated":
            issues.append(f"unsupported item inside features: {f.id}")
    ids = [f.id for f in brief.features]
    if len(ids) != len(set(ids)):
        issues.append("duplicate features")
    pending = {e.feature_id for e in c.proposed_extras if e.status == "pending"}
    if pending.intersection(ids):
        issues.append("pending extra inside features")
    unknown_keys = set(brief.content_needs) - set(cat.content_keys)
    if unknown_keys:
        issues.append(f"unknown content keys: {sorted(unknown_keys)}")
    if sum(1 for f in brief.features if f.tier == "custom") > limits.max_custom_features:
        issues.append("too many custom features")
    for u in brief.unsupported:
        if not (u.alternative_text or u.reason):
            issues.append(f"unsupported item without a note: {u.asked}")
    for name in ("purpose", "visitor_actions"):
        if get_slot(c, name).status != "answered":
            issues.append(f"blocking slot not answered: {name}")
    return issues


def repair(brief: ClarifiedBrief, c: ClarificationState) -> ClarifiedBrief:
    """Mechanical fixes only (v5 rules): drop duplicates, move pending extras back out of features."""
    pending = {e.feature_id for e in c.proposed_extras if e.status == "pending"}
    seen: set[str] = set()
    kept = []
    for f in brief.features:
        if f.id in seen or f.id in pending:
            continue
        seen.add(f.id)
        kept.append(f)
    brief.features = kept
    brief.clarified_text = clarified_text(brief, c)
    return brief


MAX_THEME_SOURCE_TRIES = 3     # per kind (logo, screenshot, website) and request (D-169)


def sources_left(c: ClarificationState) -> dict[str, int]:
    return {k: max(0, MAX_THEME_SOURCE_TRIES - c.theme_source_tries.get(k, 0)) for k in ("logo", "screenshot", "website")}


_SWATCH_TOKENS = ("background", "card", "foreground", "muted", "primary", "primary-foreground", "accent")


def _theme_card(theme: dict) -> dict:
    """What the confirmation screen needs to preview a theme: real computed colours, fonts and radius."""
    return {
        "id": theme["theme_id"], "kind": theme["kind"], "label": theme["label"], "reason": theme["reason"],
        "fonts": theme["fonts"], "radius": theme["radius"], "default_mode": theme["default_mode"],
        "notes": theme.get("notes", []), "extracted": theme.get("extracted"),
        "swatch": {mode: {k: theme["tokens"][mode][k] for k in _SWATCH_TOKENS} for mode in ("light", "dark")},
    }


def brief_view_for_model(brief: ClarifiedBrief) -> dict:
    """What the review and test-generation calls see: no business detail values, no raw prompt."""
    return {
        "business_type": brief.business_type,
        "goal": brief.goal,
        "pages": brief.pages,
        "features": [{"id": f.id, "name": f.name, "priority": f.priority, "source": f.source, "tier": f.tier}
                     for f in brief.features],
        "NOT INCLUDED": [u.asked for u in brief.unsupported],
        "ALREADY COVERED": [x.asked for x in brief.covered],
        # what the site's data will enforce, so the review does not report it as missed (Round 4, H10)
        "owner answers": brief.data_choices, "delivery areas": brief.service_areas,
        "details visitors give": brief.visitor_details,
    }


def theme_preview(brief: ClarifiedBrief, c: ClarificationState) -> dict:
    """The words on the theme cards (D-304): the owner's own business name and the visitor action the brief holds,
    not a guess from the trade."""
    name = next((f.value for f in c.profile if f.key == "business_name" and f.value.strip()), None)
    action = next((f.id for f in brief.features if f.id in VISITOR_ACTION_FEATURES), None)
    button = VISITOR_ACTION_LABELS[action] if action and action != "contact-form" else "Contact us"
    return {"headline": name or "Your business", "button": button}


def confirmation_payload(brief: ClarifiedBrief, c: ClarificationState, limits: Limits, edit_allowed: bool) -> dict:
    """The confirmation screen (v6 Section 12). Built by code; shown at the second interrupt."""
    can_change = edit_allowed and c.confirmation.edits_used < limits.max_confirmation_edits
    selected = chosen_theme(c)["theme_id"]
    return {
        "type": "confirmation",
        "summary": brief.clarified_text,
        "pages": [p["name"] for p in brief.pages],
        "features": [{"id": f.id, "name": f.name, "source": f.source,
                      "can_untick": f.source == "baseline_default"} for f in brief.features],
        "extras": [{"id": e.feature_id, "name": e.name, "reason": e.reason}
                   for e in c.proposed_extras if e.status == "pending"],
        "themes": [_theme_card(t) for t in theme_candidates(c)],
        "theme_selected": selected,
        "covered_notice": [{"asked": x.asked, "how": x.how} for x in brief.covered],
        # Notes carry no screen instructions (D-304): the screen adds the "Change something" hint while changes are left.
        "heard": [{"asked": h.asked, "status": h.status, "detail": h.detail, "fixed_by_change": h.fixed_by_change}
                  for h in brief.heard],
        "limits_notice": [{"asked": u.asked, "reason": u.reason, "alternative": u.alternative_text}
                          for u in brief.unsupported],
        "assumptions": [a.text for a in brief.assumptions],
        "please_check": list(c.check.issues) if c.check and c.check.reviewed_by_model else [],
        "business_type": brief.business_type,
        "theme_preview": theme_preview(brief, c),
        "business_details_note": "Your business details (name, phone, photos) are collected in the next step.",
        "edits_left": max(0, limits.max_confirmation_edits - c.confirmation.edits_used) if edit_allowed else 0,
        "actions": (["confirm", "edit", "cancel"] if can_change else ["confirm", "cancel"])
                   + (["theme_source"] if any(sources_left(c).values()) else []),
        "theme_notice": c.theme_notice,
        "theme_sources_left": sources_left(c),
    }
