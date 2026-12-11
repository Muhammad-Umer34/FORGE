# D:\FYP\FORGE-1\agents\clarification\brief.py
"""
Brief assembly (code only), the clarified_text template (D-117), the code checks and the
mechanical repair, and the confirmation screen payload (D-106, D-118).
The brief carries feature ids only; Context Retrieval chooses components (D-116).
"""
import re

from agents.catalogue import Catalogue
from agents.clarification.policy import owner_reason
from agents.clarification import grounding, profile
from agents.planning import data_patterns
from agents.clarification.schemas import NO_VISITOR_ACTION, VISITOR_ACTION_FEATURES
from agents import site_locale, theming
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
            adapt_note=_adapt_note(c, match),
        ))
    for item in grounding.custom_items(c):
        agreed = item.fit if item.fit and item.fit.build == "custom" and item.fit.agreed_description else None
        features.append(BriefFeature(      # D-307: what the owner and FORGE agreed, not the raw wish words
            id=_custom_id(item, {f.id for f in features}), name=(agreed.agreed_name or item.text) if agreed else item.text,
            description=agreed.agreed_description if agreed else "Custom feature: needs generated code",
            limitation="; ".join(agreed.cannot_promise) or None if agreed else None,
            priority="must", source="user_stated", tier="custom", requested_item_id=item.item_id,
            page=agreed.page if agreed else None,                       # D-458: structured, not prose
            visitor_action=agreed.visitor_action if agreed else "",
            needs_data=agreed.needs_data if agreed else False,
        ))

    feature_ids = [f.id for f in features if f.tier == "catalogued"]
    site_pages = grounding.site_pages(c, cat)
    if site_pages == ["home"] and any(p.key == "single_page" for p in c.profile):
        for f in features:                                 # D-475: one page asked for, so custom parts go on Home
            if f.tier == "custom":
                f.page = "home"
    pages = [
        {"name": page, "sections": [fid for fid in feature_ids
                                    if (cat.features[fid].main_page or "home") == page or len(site_pages) == 1]}
        for page in site_pages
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
            reason=item.own_reason or (owner_reason(cap.reason) if cap else "This outside service is not something FORGE can connect to."),
            alternative_text=item.own_alternative or (cap.alternative_text if cap else ""),
            alternative_feature_ids=list(cap.alternative_feature_ids) if cap else [],
            acknowledged_by_user=item.alternative_accepted,
        ))

    brief = ClarifiedBrief(
        covered=covered_requests(c, cat),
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
        status_steps={k: list(v) for k, v in c.status_steps.items()},
        owner_rules=list(c.owner_rules),
        visitor_calls=[v.model_copy(deep=True) for v in c.visitor_calls],
        profile=[f.model_copy() for f in c.profile],
        locale=c.locale.model_copy(),                                   # D-460
    )
    brief.heard = heard_lines(c, cat, brief)
    brief.clarified_text = clarified_text(brief, c)
    return brief


def _adapt_note(c: ClarificationState, match) -> str | None:
    """The one agreed change to a library part (build adapt, D-307), or None."""
    item = next((i for i in c.requested_items if match and i.item_id == match.requested_item_id), None)
    fit = item.fit if item else None
    return fit.adapt_change if fit and fit.build == "adapt" and item.resolution == "feature" else None


_FACT_LINES = ("branches", "delivery_radius_km", "fulfilment", "notice_hours", "order_timing", "ready_in")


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
    talks = {t.item_id: t for t in c.wish_talks if t.status == "settled"}
    for item in c.requested_items:
        talk = talks.get(item.item_id)
        if item.retracted or (item.resolution == "dropped_by_user" and not talk):
            continue
        match = matches.get(item.item_id)
        before = len(lines)
        if talk and (line := _talk_line(c, cat, item, talk)):           # D-308: what the talk about a wish decided
            lines.append(line)
        elif item.resolution == "covered" and item.text in covered:
            lines.append(HeardLine(asked=item.text, status="Included", detail=covered[item.text].how))
        elif item.resolution == "unsupported":
            cap = cat.capabilities.get(item.resolved_to or "")
            why = item.own_reason or (owner_reason(cap.reason) if cap else "") or "This is not something FORGE can connect to."
            instead = item.own_alternative or (cap.alternative_text if cap else "")
            note = " ".join(x for x in (why, f"Instead: {instead}" if instead else "",       # D-461: why, the nearest
                                        "The rest of your site is built as planned.") if x)  # thing, the rest unaffected
            lines.append(HeardLine(asked=item.text, status="Not possible", detail=note))
        elif item.resolution == "feature" and item.resolved_to in cat.features:
            chosen = item.alternative_accepted or (match is not None and match.source in ("user_confirmed", "user_delegated"))
            detail = _answer_label(c, item) or cat.features[item.resolved_to].name
            if item.fit and item.fit.build == "adapt" and item.fit.adapt_change:      # D-308 (plan 2.8)
                detail += f" (changed for you: {item.fit.adapt_change.rstrip('.')})"
            lines.append(HeardLine(asked=item.text, status="Your choice" if chosen else "Included", detail=detail))
        elif item.resolution == "custom" and item.fit and item.fit.build == "custom" and item.fit.agreed_description:
            lines.append(_custom_line(item))                                       # D-308 (plan 2.8, step 3.6)
        elif item.resolution == "custom":
            lines.append(HeardLine(asked=item.text, status="Included", detail="A special feature built for you."))
        elif item.resolution == "noted":
            if profile.covered(c, item.text, facts_only=True):
                continue                                   # the owner's facts say it better (delivery, branches)
            lines.append(HeardLine(asked=item.text, status="Included", detail="Kept in mind for the look and the words."))
        if talk and talk.changed_mind and talk.first_said and len(lines) > before:   # D-308: the latest word wins
            lines[-1].detail = (f'{lines[-1].detail} You first said "{talk.first_said}", then '
                                f'"{talk.changed_mind}"; we went with "{talk.changed_mind}".').strip()
    locked, _ = profile.locked_choices(c)
    typed = {f.key for f in c.profile if f.sure}
    for fact in (f for f in c.profile if f.key == "count" and f.sure and f.unit not in typed):   # counted facts (D-342)
        lines.append(HeardLine(asked=f"{fact.value} {fact.unit}", status="Included" if fact.source == "said" else "Your choice",
                               detail="The site shows one card for each; add their details in your business details."
                               if fact.sizes else "Noted for the site."))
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
        elif key == "order_timing":                           # D-313: saved by the chat agent; the order form is built later
            lines.append(_timing_line(fact, status, {**locked, **c.data_choices}))
        elif key == "ready_in":
            lines.append(HeardLine(asked=f"Ready in {fact.value}", status="Not possible",
                                   detail="We saved it, but the site cannot show it yet. FORGE would never time an order."))
        elif key == "notice_hours":
            if "orders.prep_hours" in locked:
                lines.append(HeardLine(asked=f"{fact.value} hours notice for an order", status=status,
                                       detail="Orders can only be placed that long before they are needed."))
            else:
                lines.append(HeardLine(asked=f"{fact.value} hours notice for an order", status="Not possible",
                                       detail="We can set the notice to 2 hours, 1 day or 2 days.", fixed_by_change=True))
    for fact in c.profile:                                    # D-462: facts outside the known keys, in the owner's terms
        if fact.key in profile.FACT_KEYS or fact.key == "count" or not fact.label:
            continue
        lines.append(HeardLine(asked=f"{fact.label}: {fact.value}", status="Included" if fact.source == "said" else "Your choice",
                               detail="Noted for the site; you can change it in your business details."))
    for call in c.visitor_calls:                              # D-326: what visitors can do with their own record
        lines.append(HeardLine(asked=call.title, status="Your choice", detail=call.plain + " It has a page of its own."))
    for rule in c.owner_rules:                                # data blocks: the owner's own rules, built into the data
        lines.append(HeardLine(asked=rule, status="Your choice", detail="Your site's data follows this rule."))
    for kind, steps in c.status_steps.items():                # D-313: the owner's own steps, built into the dashboard
        lines.append(HeardLine(asked=f"{kind.capitalize()} steps: " + " → ".join(steps), status="Your choice",
                               detail="These are the steps you move each one through in your dashboard."))
    return lines


def _timing_line(fact, status: str, locked: dict | None = None) -> HeardLine:
    """When an order is for (D-313, D-327). The order form follows the choice: right away has no date, a later date asks
    for one, and "either" makes the date optional."""
    detail = {"no": "Orders start right away: the order form does not ask for a date.",
              "yes": "Customers choose the date they need the order.",
              "both": "Customers can order right away, or choose a date."}
    value = (locked or {}).get("orders.pickup_time")
    asked = {"asap": "Orders placed right away", "later": "Orders for a later date"}.get(fact.value, "Orders right away or for later")
    if value in detail:
        return HeardLine(asked=asked, status=status, detail=detail[value])
    return HeardLine(asked=asked, status="Not possible", detail="We saved your choice, but this site does not have orders to time.")


MADE_NEW = "This is made new for your site, not taken from our library, so it is checked when the site is built."


def _custom_line(item) -> HeardLine:
    """A part agreed with the owner that the library does not have (plan 2.8): said honestly, with its limits."""
    fit = item.fit
    notes = " ".join(f"It will not: {n.rstrip('.')}." for n in fit.cannot_promise)
    name = f"{fit.agreed_name}: " if fit.agreed_name else ""
    return HeardLine(asked=item.text, status="Built specially for you",
                     detail=f"{name}{fit.agreed_description.strip()} {MADE_NEW} {notes}".strip())


def _talk_line(c: ClarificationState, cat: Catalogue, item, talk) -> HeardLine | None:
    """The line for a wish settled by a talk (D-308). None: the usual line says it (fits, a pressed button, custom)."""
    reason = f"{talk.reason.rstrip('.')}. " if talk.reason else ""
    if talk.outcome == "dropped":
        return HeardLine(asked=item.text, status="Left out", detail="You asked us to leave it out.")
    if talk.outcome == "left_out":
        why = next((a.reason for a in c.assumptions if a.default_applied == "left_out"
                    and a.text == f'"{talk.owner_words}" left out'), "")
        return HeardLine(asked=item.text, status="Left out",
                         detail=why or "Use Change to tell us what it is for and we'll add it.")
    names = ", ".join(cat.features[f].name for f in talk.feature_ids if f in cat.features)
    if talk.outcome == "accepted" and talk.build in ("library", "adapt") and names:
        usual = f"Not usual for {_article(c.business_type)} {c.business_type}, " if c.business_type else ""
        return HeardLine(asked=item.text, status="Added as you asked",
                         detail=f"{reason}{usual}{'but ' if usual else ''}added because you explained it: {names}.")
    if talk.outcome == "mapped" and talk.build in ("library", "adapt") and talk.reason and names:
        return HeardLine(asked=item.text, status="Your choice", detail=f"{reason}So: {names}.")
    return None


def covered_requests(c: ClarificationState, cat: Catalogue) -> list[CoveredRequest]:
    """Requests the site already does, said in plain words: a field of the owner's lists (Day 3) or something FORGE
    gives every site, such as the owner dashboard (forge-chatbot Day 1)."""
    fields = data_patterns.switch_fields()
    out = []
    for item in c.requested_items:
        known = fields.get(item.resolved_to or "")
        provided = cat.provided.get(item.resolved_to or "")
        if item.resolution != "covered":
            continue
        if known:
            out.append(CoveredRequest(
                asked=item.text, field=item.resolved_to or "",
                how=f'Already part of your site: in Site data, turn "{known["label"]}" off for a row of '
                    f'"{known["entity_label"]}" and it disappears from your site.'))
        elif provided and provided.covers:
            out.append(CoveredRequest(asked=item.text, field=provided.provided_id,
                                      how=f"Already part of your site: {provided.name[0].lower()}{provided.name[1:]}."))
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
    n = len(brief.pages) + len(brief.visitor_calls)      # D-327: a visitor page is a page of the site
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
    loc = site_locale.effective(brief.locale)            # D-479: never asked in the chat, so the owner checks it here
    said = ([f"phone numbers +{loc.country_code}"] if loc.country_code else []) + \
           ([f"prices in {loc.currency}"] if loc.currency else []) + [f"times in {loc.time_zone}"]
    parts.append("Location settings: " + ", ".join(said) + ". Tell FORGE if the business is elsewhere.")
    if brief.service_areas:                              # D-269
        parts.append("Areas you serve: " + ", ".join(brief.service_areas) + ".")   # delivery or home visits (D-308)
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
    open_items = [i.text for i in c.requested_items if i.resolution in ("unresolved", "ambiguous", "talk")]
    if open_items:
        issues.append("unresolved requested items: " + ", ".join(open_items))
    if any(t.status == "open" for t in c.wish_talks):                       # D-308: a talk ends before the summary
        issues.append("open wish talks: " + ", ".join(t.owner_words for t in c.wish_talks if t.status == "open"))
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
    issues += readiness_gaps(c, brief)
    return issues


def readiness_gaps(c: ClarificationState, brief: ClarifiedBrief) -> list[str]:
    """What the brief still lacks before the summary can open (D-459). It replaces the fixed "blocking slots": the site
    needs a purpose and something to show; whether visitors order, book or only read is the owner's choice, not a gate."""
    gaps = []
    if get_slot(c, "purpose").status != "answered":
        gaps.append("what the site is for (save_business with what and goal)")
    if not any(f.source != "baseline_default" for f in brief.features) and not brief.pages:
        gaps.append("at least one part or page the owner wants")
    return gaps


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
        "LEFT OUT": [h.asked for h in brief.heard if h.status == "Left out"],     # D-310: the owner was told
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
    can_change = edit_allowed                                   # D-458: a change is a chat message, counted by the chat
    selected = chosen_theme(c)["theme_id"]
    # D-309 (KI-67): a left-out wish is told once, by its "Left out" line; its assumption stays in the brief (logged)
    told = {f'"{t.owner_words}" left out' for t in c.wish_talks if t.outcome == "left_out"}
    return {
        "type": "confirmation",
        "summary": brief.clarified_text,
        "pages": [p["name"] for p in brief.pages] + [v.title for v in brief.visitor_calls],   # D-327: listed with the pages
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
        "assumptions": [a.text for a in brief.assumptions if not (a.default_applied == "left_out" and a.text in told)],
        "please_check": list(c.check.issues) if c.check and c.check.reviewed_by_model else [],
        "business_type": brief.business_type,
        "theme_preview": theme_preview(brief, c),
        "business_details_note": "Your business details (name, phone, photos) are collected in the next step.",
        "edits_left": max(0, limits.max_chat_messages - 1 - sum(1 for t in c.chat if t.who == "owner")) if edit_allowed else 0,
        "actions": (["confirm", "edit", "cancel"] if can_change else ["confirm", "cancel"])
                   + (["theme_source"] if any(sources_left(c).values()) else []),
        "theme_notice": c.theme_notice,
        "theme_sources_left": sources_left(c),
    }
