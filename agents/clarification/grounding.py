# D:\FYP\FORGE-1\agents\clarification\grounding.py
"""
Grounding (code, no model): ties every requested item to the catalogue, the unsupported list or a
custom item, picks the site baseline, works out the pages, and proposes extras.
The model only suggests ids; this module checks every id exists before using it (D-113).
"""
import re

from agents.catalogue import Catalogue
from agents.fallback_log import differs, fallback_decided
from agents.clarification.schemas import VISITOR_ACTION_FEATURES, IntakeItem, IntakeOutput
from agents.planning import data_patterns
from agents.state import Assumption, ClarificationState, FeatureMatch, Limits, ProposedExtra, RequestedItem

_WORD = re.compile(r"[\w']+", re.UNICODE)


def _words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if len(w) > 2]


def evidence_found(evidence: str, source_text: str) -> bool:
    """True when the evidence words really appear in the user's text (guards against invented items)."""
    if not evidence.strip():
        return False
    if evidence.lower().strip() in source_text.lower():
        return True
    words = _words(evidence)
    source_words = set(_words(source_text))
    return bool(words) and all(w in source_words for w in words)


def items_from_model(c: ClarificationState, raw: list[IntakeItem], source_text: str, cat: Catalogue | None = None) -> list[str]:
    """Append model-extracted items whose evidence is in the user's text. Returns flags for dropped items.
    With `cat` (the first message, D-307) the model's fit judgement is checked and kept on the item."""
    from agents.clarification import wish                # here, not at the top: wish uses this module
    flags = []
    for it in raw:
        if not evidence_found(it.evidence, source_text):
            flags.append(f"dropped_unverified_item:{it.text[:40]}")
            continue
        c.requested_items.append(RequestedItem(
            item_id=f"i{len(c.requested_items) + 1}",
            text=it.text.strip(),
            kind=it.kind,
            evidence=it.evidence.strip(),
            candidate_feature_id=it.candidate_feature_id,
            alternative_feature_id=it.alternative_feature_id,
            candidate_capability_id=it.candidate_capability_id,
            covered_by=it.covered_by,
            is_core=it.is_core,
            retracted=it.retracted,
            fit=wish.from_intake(it, source_text, cat) if cat else None,
            fit_missing=bool(cat) and it.fit_decision is None,      # D-310: seen and logged by wish.needs_judgement
        ))
    return flags


def business_from_model(out: IntakeOutput, source_text: str, cat: Catalogue) -> tuple[list[str], str | None]:
    """The owner's quotes about the business and the model's main feature (D-306). Only quotes found in the owner's
    text are kept (at most 5, 200 characters each); the core id only when it is a real feature and its words are too."""
    quotes = [" ".join(q.split())[:200] for q in out.business_words if evidence_found(q, source_text)]
    core = out.core_feature_id
    if core not in cat.features or not evidence_found(out.core_evidence or "", source_text):
        core = None
    return list(dict.fromkeys(quotes))[:5], core


_SITE_WORDS = {"website", "site", "web", "page", "pages", "webpage", "online", "presence", "for", "my", "our", "the"}


def _restates_purpose(item: RequestedItem, c: ClarificationState) -> bool:
    """'a website for my shop' describes the site, not a feature: it must never become a custom item."""
    words = set(_words(item.text))
    business = set(_words(c.business_type or ""))
    return bool(words) and words <= (_SITE_WORDS | business) and bool(words & {"website", "site", "web", "webpage"})


def _mentions_reference(item: RequestedItem, url: str) -> bool:
    """'make it look like www.example.com' is a style source, not a feature to build (D-165)."""
    host = url.lower().split("://")[-1].removeprefix("www.").split("/")[0]
    text = f"{item.text} {item.evidence}".lower()
    return bool(host) and (host in text or host.split(".")[0] in text.split())


def _phrase_capability(text: str, cat: Catalogue) -> str | None:
    """Safety net only, used when the model found no catalogue feature (D-113). Only capabilities FORGE never builds
    ("impossible", D-400) are matched: a "custom_ok" one (a countdown, a branch finder) is built as a custom part (D-461)."""
    for cap in cat.impossible_capabilities().values():
        if any(_phrase_in(p, text) for p in cap.phrases):
            return cap.capability_id
    return None


def _phrase_in(phrase: str, text: str) -> bool:
    """Whole words only ("Striped" is not Stripe); short all-caps names (POS, UPS) only in capitals (KI-01)."""
    acronym = phrase.isupper() and len(phrase) <= 4
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, 0 if acronym else re.IGNORECASE) is not None


def add_match(c: ClarificationState, cat: Catalogue, feature_id: str, source: str,
              item: RequestedItem | None = None) -> None:
    if any(m.feature_id == feature_id for m in c.matches):
        return
    feature = cat.features[feature_id]
    c.matches.append(FeatureMatch(
        feature_id=feature_id,
        name=feature.name,
        tier="catalogued",
        priority="must",
        source=source,
        requested_item_id=item.item_id if item else None,
        evidence=item.evidence if item else None,
    ))
    if feature_id in c.removed_feature_ids:
        c.removed_feature_ids.remove(feature_id)


def remove_item_matches(c: ClarificationState, item_id: str) -> None:
    c.matches = [m for m in c.matches if m.requested_item_id != item_id]


def ground_items(c: ClarificationState, cat: Catalogue, limits: Limits | None = None) -> None:
    """Resolve every 'unresolved' item. Already resolved or answered items are left alone."""
    from agents.clarification import wish                # here, not at the top: wish uses this module
    wish_on = (limits or Limits()).wish_talk
    if wish_on:                                          # D-307: a wish the model doubts is talked about first
        for item in c.requested_items:
            if item.resolution == "unresolved" and item.fit and not item.retracted:
                wish.start(c, item, cat)
    add_implied(c, cat)                                  # facts first: they can put a feature on the site (orders)
    on_site = {i.candidate_feature_id for i in c.requested_items if not i.retracted} | {m.feature_id for m in c.matches}
    for item in c.requested_items:
        if item.resolution != "unresolved":
            continue
        feature_id = item.candidate_feature_id if item.candidate_feature_id in cat.features else None
        alternative = item.alternative_feature_id if item.alternative_feature_id in cat.features else None
        capability = item.candidate_capability_id if item.candidate_capability_id in cat.capabilities else None
        if (feature_id or capability) and not item.retracted and (phrase := _phrase_capability(item.text, cat)) != capability:
            differs("capability_phrases", f"'{item.text}': model {capability or feature_id}, phrases {phrase}")

        if item.retracted:
            item.resolution = "dropped_by_user"
        elif item.covered_by and (covered_field(item.covered_by, on_site, c.business_type)
                                  or covered_by_forge(item.covered_by, cat)):
            item.resolution, item.resolved_to = "covered", item.covered_by      # Day 3: the site already does it
        elif capability:
            item.resolution, item.resolved_to = "unsupported", capability
        elif feature_id and alternative and alternative != feature_id and same_kind(feature_id, alternative, cat):
            item.resolution, item.resolved_to = "feature", feature_id      # Day 4: no question when both mean the same
            add_match(c, cat, feature_id, "user_stated", item)
            c.assumptions.append(Assumption(
                text=f'"{item.text}": {cat.features[feature_id].name}',
                reason=f"{cat.features[alternative].name} would show the same kind of section.",
                default_applied=feature_id))
        elif feature_id and alternative and alternative != feature_id and wish_on:
            # D-310: while a wish talk is available the old fixed "Which of these did you mean?" never asks; the node
            # normally had the model judge it first (wish.needs_judgement), this is the safety net
            item.fit = wish.unjudged(item, cat, "two features equally likely and no judgement")
            wish.start(c, item, cat)
        elif feature_id and alternative and alternative != feature_id:
            item.resolution = "ambiguous"            # becomes a question of kind C
        elif feature_id:
            item.resolution, item.resolved_to = "feature", feature_id
            add_match(c, cat, feature_id, "user_stated", item)
        elif item.kind in ("style", "content"):
            item.resolution, item.resolved_to = "noted", item.kind
            if item.kind == "style" and not c.style_hint:
                c.style_hint = item.text
        elif _restates_purpose(item, c):              # the intake prompt says the site is not an item (D-305)
            item.resolution, item.resolved_to = "noted", "purpose"
            fallback_decided("site_words", f"'{item.text}' kept out as the site itself")
        elif c.reference_url and _mentions_reference(item, c.reference_url):
            item.resolution, item.resolved_to = "noted", "reference"
        elif (cap := _phrase_capability(item.text, cat)) is not None:     # the model gave no id (D-305)
            item.resolution, item.resolved_to = "unsupported", cap
            fallback_decided("capability_phrases", f"'{item.text}' -> {cap}")
        elif item.kind == "integration":
            item.resolution, item.resolved_to = "unsupported", None   # an outside service not on the list
        else:
            item.resolution = "custom"                # needs generated code (tier 2)
            if "custom_item" not in c.risk_flags:
                c.risk_flags.append("custom_item")
    add_implied(c, cat)


def same_kind(a: str, b: str, cat: Catalogue) -> bool:
    """Two features an owner could not tell apart: the same list of things (items, photos and prices) on the site.
    Forms never count: they send different data."""
    fa, fb = cat.features[a], cat.features[b]
    return (a not in VISITOR_ACTION_FEATURES and b not in VISITOR_ACTION_FEATURES
            and len(fa.content_needs) >= 3 and set(fa.content_needs) == set(fb.content_needs))


def covered_field(field: str, feature_ids: set, business_type: str | None) -> bool:
    """True when "table.field" is a yes/no field of a data recipe that serves a feature on the site. The model only
    proposes the field; this decides (Day 3)."""
    known = data_patterns.switch_fields().get(field or "")
    return bool(known) and any(known["recipe"] in data_patterns.recipes_for(f, business_type)
                               for f in feature_ids if f)


def covered_by_forge(provided_id: str, cat: Catalogue) -> bool:
    """True when the id is something FORGE gives every site that a request can be exactly (the owner dashboard, its
    lists), from the capability sheet. The model only proposes the id; this decides (forge-chatbot Day 1)."""
    provided = cat.provided.get(provided_id or "")
    return bool(provided and provided.covers)


def fact_value(c: ClarificationState, key: str) -> str | None:
    """What the owner said for sure about one thing (Day 3), or None."""
    fact = next((f for f in c.profile if f.key == key and f.sure), None)
    return fact.value if fact else None


def implied(c: ClarificationState, feature) -> bool:
    """A fact the owner said for sure makes the feature part of the site (catalogue `impliedBy`): a number at least
    `atLeast`, or with no `atLeast` any value (how orders are delivered or picked up needs the order form)."""
    for key, at_least in feature.implied_by:
        value = fact_value(c, key)
        if value and (at_least is None or (value.isdigit() and int(value) >= at_least)):
            return True
    return False


def add_implied(c: ClarificationState, cat: Catalogue) -> None:
    """A feature that a fact already needs is part of the site, not a suggestion: two branches need the location map,
    and how orders are delivered or picked up needs the order form (so "how should visitors order?" is not asked)."""
    for feature in cat.features.values():
        if implied(c, feature):
            add_match(c, cat, feature.feature_id, "user_stated")


def custom_items(c: ClarificationState) -> list[RequestedItem]:
    return [i for i in c.requested_items if i.resolution == "custom"]


def core_unsupported_items(c: ClarificationState) -> list[RequestedItem]:
    return [i for i in c.requested_items
            if i.resolution == "unsupported" and i.is_core and not i.alternative_accepted and i.resolved_to != "limit"]


def choose_baseline(c: ClarificationState, cat: Catalogue) -> str | None:
    """Starting template only, never a scope limit (D-134)."""
    if c.baseline_hint:
        return c.baseline_hint
    matched = {m.feature_id for m in c.matches}
    for baseline in cat.baselines:                    # sorted by priority
        if matched.intersection(baseline.signal_features):
            return baseline.baseline_id
    return "brochure" if c.is_business else None


def _baseline(cat: Catalogue, baseline_id: str | None):
    return next((b for b in cat.baselines if b.baseline_id == baseline_id), None)


def site_feature_ids(c: ClarificationState, cat: Catalogue) -> list[tuple[str, str]]:
    """(feature_id, source) of catalogue features on the site, before custom items. Layout parts excluded."""
    result: dict[str, str] = {}
    for m in c.matches:
        if m.tier == "catalogued" and cat.features[m.feature_id].inclusion != "always":
            result.setdefault(m.feature_id, m.source)
    for e in c.proposed_extras:
        if e.status == "accepted":
            result.setdefault(e.feature_id, "proposed_accepted")
    baseline = _baseline(cat, choose_baseline(c, cat))
    if baseline:
        candidates = _core_candidates(baseline)
        if candidates and not set(candidates) & set(result):
            result.setdefault(_core_feature(candidates, c, cat), "baseline_default")
        for fid in baseline.default_features:
            result.setdefault(fid, "baseline_default")
    return [(fid, src) for fid, src in result.items() if fid not in c.removed_feature_ids]


def _core_candidates(baseline) -> tuple[str, ...]:
    """The baseline's main features. Contact and order forms only count when they are all it has (booking)."""
    shown = tuple(f for f in baseline.signal_features if f not in VISITOR_ACTION_FEATURES)
    return shown or baseline.signal_features


def _core_feature(candidates: tuple[str, ...], c: ClarificationState, cat: Catalogue) -> str:
    """
    A baseline chosen without its main feature still needs one (D-149): the model's checked main feature when it is
    one of the candidates (D-306), else the candidate whose label fits the business, else the first one listed.
    The label match is the logged fallback.
    """
    if c.core_feature_id in candidates:
        return c.core_feature_id
    fallback_decided("core_feature", f"model gave '{c.core_feature_id}', label '{c.business_type}'")
    business = (c.business_type or "").lower()
    if business:
        for fid in candidates:
            if any(business in t or t in business for t in cat.features[fid].business_types):
                return fid
    return candidates[0]


def site_pages(c: ClarificationState, cat: Catalogue) -> list[str]:
    """Home first, then the baseline's pages, then each feature's main page, in catalogue page order."""
    pages = {"home"}
    baseline = _baseline(cat, choose_baseline(c, cat))
    if baseline:
        pages.update(baseline.default_pages)
    for fid, _ in site_feature_ids(c, cat):
        main = cat.features[fid].main_page
        if main:
            pages.add(main)
    order = ["home"] + [p for p in cat.page_kinds if p != "home"]
    return [p for p in order if p in pages]


def propose_extras(c: ClarificationState, cat: Catalogue, limits: Limits) -> None:
    """Up to max_extras_shown 'suggest' features that fit the business. Never added silently (D-131)."""
    if c.proposed_extras:
        return  # proposed once per run
    on_site = {fid for fid, _ in site_feature_ids(c, cat)}
    business = (c.business_type or "").lower()

    def fits(types: tuple[str, ...]) -> int:
        if business and any(business in t or t in business for t in types):
            return 2
        return 1 if "any small business" in types else 0

    candidates = sorted(
        (f for f in cat.features.values()
         if f.inclusion == "suggest" and f.feature_id not in on_site and f.site_role != "global"
         and fits(f.business_types)
         and (not f.needs_fact or any(fact_value(c, k) for k in f.needs_fact))),     # nothing to show: not suggested
        key=lambda f: -fits(f.business_types),
    )
    for f in candidates[:limits.max_extras_shown]:
        given = next((x for k in f.needs_fact for x in c.profile if x.key == k and x.sure), None)
        reason = (f'You mentioned "{given.owner_words}", so we can link it' if given
                  else f"Often useful for a {c.business_type}" if fits(f.business_types) == 2 else "Useful for most small businesses")
        c.proposed_extras.append(ProposedExtra(feature_id=f.feature_id, name=f.name, reason=reason))
