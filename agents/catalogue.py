# D:\FYP\FORGE-1\agents\catalogue.py
"""
Shared, read-only access to the component catalogue, the unsupported list and the
site baselines (decision D-129). Every agent reads catalogue data through this module
so there is one loader and one version hash.

A *feature* is a catalogue featureId. Several components can share one feature
(for example booking-form and appointment-slot-picker are both "booking").
"""
import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

COMPONENTS_DIR = Path(__file__).resolve().parents[1] / "components"
CATALOG_FILE = COMPONENTS_DIR / "components_catalog.json"
UNSUPPORTED_FILE = COMPONENTS_DIR / "unsupported_capabilities.json"
BASELINES_FILE = COMPONENTS_DIR / "site_baselines.json"
SHEET_FILE = COMPONENTS_DIR / "forge_capabilities.json"

# Stronger inclusion wins when components of one feature disagree.
_INCLUSION_ORDER = ["always", "requested", "suggest", "only-if-asked"]


@dataclass(frozen=True)
class Feature:
    feature_id: str
    name: str
    component_ids: tuple[str, ...]
    inclusion: str                       # always | requested | suggest | only-if-asked
    site_role: str                       # section | global | page-layout | overlay
    pages: tuple[str, ...]               # first entry is the feature's main page
    content_needs: tuple[str, ...]
    business_types: tuple[str, ...]
    user_phrases: tuple[str, ...]
    not_for: tuple[tuple[str, str], ...]  # (feature_id, reason) that this feature is often confused with
    needs_fact: tuple[str, ...] = ()     # suggested only when the owner gave one of these facts (Day 3)
    implied_by: tuple[tuple[str, int | None], ...] = ()   # (fact key, at least) that make the feature part of the site; None: any value said for sure

    @property
    def main_page(self) -> str | None:
        """The page this feature adds, or None when it lives on every page."""
        return None if self.pages[0] == "all" else self.pages[0]


@dataclass(frozen=True)
class Component:
    """One catalogue component, with what retrieval and the planner need to choose between components."""
    component_id: str
    feature_id: str
    name: str
    description: str
    keywords: tuple[str, ...]
    user_phrases: tuple[str, ...]
    site_role: str                       # section | global | page-layout | overlay
    pages: tuple[str, ...]
    content_needs: tuple[str, ...]
    data_needs: tuple[str, ...]          # what the generated site's backend must supply
    not_for: tuple[tuple[str, str], ...]  # (component_id, when to use that one instead)
    pairs_with: tuple[str, ...]


@dataclass(frozen=True)
class Capability:
    capability_id: str
    group: str                           # feature | integration
    phrases: tuple[str, ...]
    reason: str
    alternative_text: str
    alternative_feature_ids: tuple[str, ...]
    ask: dict | None = None              # a question with choices that replaces "not included" (Day 3)
    held_ask: dict | None = None         # an ask kept back while the catalogue says "available": false (the feature is not built yet)
    name_parts: tuple[str, ...] = ()      # words that, as a whole part of a planned record type or route name, mean this capability (D-305)
    kind: str = "impossible"             # D-400: "impossible" (always refused) or "custom_ok" (not in the library, but a
    # custom part can build it). Only "impossible" capabilities may cause a refusal anywhere in the code.


CAPABILITY_KINDS = ("impossible", "custom_ok")


@dataclass(frozen=True)
class Provided:
    """Something FORGE gives every site that is not a feature of the list (for example the owner dashboard)."""
    provided_id: str
    name: str
    what: str
    covers: bool                         # True: a request for exactly this is already done; False: information only
    made_with_tool: bool = False         # a custom part or a visitor page: the chat adds it, every site does not get it (D-342)


@dataclass(frozen=True)
class Halfway:
    """Something FORGE cannot do exactly as asked, with the closest thing it can do."""
    halfway_id: str
    need: str
    offer: str


@dataclass(frozen=True)
class Baseline:
    baseline_id: str
    label: str
    priority: int
    signal_features: tuple[str, ...]
    default_features: tuple[str, ...]
    default_pages: tuple[str, ...]


@dataclass(frozen=True)
class Catalogue:
    features: dict[str, Feature]
    components: dict[str, Component]
    capabilities: dict[str, Capability]
    baselines: tuple[Baseline, ...]      # sorted by priority
    provided: dict[str, Provided]        # what FORGE gives every site besides the features (forge_capabilities.json)
    halfway: tuple[Halfway, ...]
    page_kinds: tuple[str, ...]
    content_keys: tuple[str, ...]
    catalogue_hash: str
    unsupported_list_hash: str
    baselines_hash: str
    sheet_hash: str = ""

    @property
    def version(self) -> str:
        return f"{self.catalogue_hash}.{self.unsupported_list_hash}.{self.baselines_hash}.{self.sheet_hash}"

    def feature_summary(self) -> str:
        """Compact feature list for a model prompt: id, name and example user phrases."""
        lines = []
        for f in self.features.values():
            if f.inclusion == "always":
                continue  # layout parts are added by Planning, never requested
            phrases = "; ".join(f.user_phrases[:3])
            lines.append(f"- {f.feature_id}: {f.name} (e.g. {phrases})")
        return "\n".join(lines)

    def feature_details(self) -> str:
        """Feature list for a prompt that judges fit (conversational-fit Day 1): id, name, what each of its
        components does (the catalogue's own plain description) and example phrases. No business types."""
        lines = []
        for f in self.features.values():
            if f.inclusion == "always":
                continue  # layout parts are added by Planning, never requested
            does = " ".join(dict.fromkeys(self.components[cid].description.strip() for cid in f.component_ids))
            phrases = "; ".join(f.user_phrases[:3])
            lines.append(f"- {f.feature_id}: {f.name}. What it does: {does} (e.g. {phrases})")
        return "\n".join(lines)

    def unsupported_summary(self) -> str:
        """Compact unsupported list for a model prompt, with why FORGE cannot build each one."""
        return "\n".join(
            f"- {c.capability_id}: {', '.join(c.phrases[:8])}. Why not: {c.reason}" for c in self.capabilities.values()
        )

    def impossible_capabilities(self) -> dict[str, Capability]:
        """The capabilities FORGE always refuses (D-400). The only ones that may cause a refusal."""
        return {k: c for k, c in self.capabilities.items() if c.kind == "impossible"}

    def custom_ok_capabilities(self) -> dict[str, Capability]:
        """Not a library part, but a custom part can build it (D-400): never refused."""
        return {k: c for k, c in self.capabilities.items() if c.kind == "custom_ok"}

    def provided_summary(self) -> str:
        return "\n".join(f"- {p.provided_id}: {p.name}. {p.what}" + ("" if p.covers else " (information only)")
                         for p in self.provided.values())

    def every_site_summary(self) -> str:
        """What every site gets, without the entries the chat adds with a tool (the chat prompt, D-342)."""
        return "\n".join(f"- {p.name}. {p.what}" for p in self.provided.values() if not p.made_with_tool)

    def library_summary(self) -> str:
        """The ready parts an owner can ask for, one line each (the chat prompt, D-342)."""
        return "\n".join(f"- {f.feature_id}: {f.name}. " + _first_sentence(self.components[f.component_ids[0]].description)
                         for f in self.features.values() if f.inclusion != "always")

    def halfway_summary(self) -> str:
        return "\n".join(f"- {h.need} -> {h.offer}" for h in self.halfway)

    def capability_sheet(self) -> str:
        """The one honest sheet of what FORGE can and cannot do, for every prompt that judges fit and for the chat
        agent (forge-chatbot plan 5.2): what FORGE gives every site, what it can only half do (with the closest
        thing it offers), and what it cannot do. The last block keeps its old heading, which the prompt rules name."""
        return (
            "FORGE ALSO GIVES EVERY SITE (id: what it does). A request for exactly one of these, unless marked "
            "(information only), is already done: nothing to build, never a special feature:\n"
            f"{self.provided_summary()}\n\n"
            "HALFWAY (what FORGE cannot do exactly as asked -> the closest thing it does):\n"
            f"{self.halfway_summary()}\n\n"
            "UNSUPPORTED LIST (id: example phrases. Why FORGE cannot build it):\n"
            f"{self.unsupported_summary()}"
        )


def _first_sentence(text: str) -> str:
    return (text.strip().split(". ")[0].rstrip(".") + ".") if text.strip() else ""


def _read(path: Path) -> tuple[Any, str]:
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()[:12]


def _build_features(components: list[dict[str, Any]]) -> dict[str, Feature]:
    component_to_feature = {c["component_id"]: c["featureId"] for c in components}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for c in components:
        grouped.setdefault(c["featureId"], []).append(c)

    features: dict[str, Feature] = {}
    for fid, comps in grouped.items():
        first = comps[0]
        not_for: dict[str, str] = {}
        for c in comps:
            for nf in c.get("notFor") or []:
                other = component_to_feature.get(nf["id"])
                if other and other != fid:
                    not_for.setdefault(other, nf["reason"])
        features[fid] = Feature(
            feature_id=fid,
            name=first["feature"],
            component_ids=tuple(c["component_id"] for c in comps),
            inclusion=min((c["inclusion"] for c in comps), key=_INCLUSION_ORDER.index),
            site_role=first["siteRole"],
            pages=tuple(first["pages"]),
            content_needs=tuple(sorted({k for c in comps for k in c["contentNeeds"]})),
            business_types=tuple(sorted({b for c in comps for b in c["businessTypes"]})),
            user_phrases=tuple(p for c in comps for p in c.get("userPhrases") or []),
            not_for=tuple(not_for.items()),
            needs_fact=tuple(dict.fromkeys(k for c in comps for k in c.get("needsFact") or [])),
            implied_by=tuple((i["fact"], int(i["atLeast"]) if "atLeast" in i else None)
                             for c in comps for i in c.get("impliedBy") or []),
        )
    return features


@lru_cache(maxsize=1)
def load_catalogue() -> Catalogue:
    """Load and validate all catalogue files once per process."""
    components, catalogue_hash = _read(CATALOG_FILE)
    unsupported, unsupported_hash = _read(UNSUPPORTED_FILE)
    baselines_raw, baselines_hash = _read(BASELINES_FILE)
    sheet, sheet_hash = _read(SHEET_FILE)

    features = _build_features(components)
    component_to_feature = {c["component_id"]: c["featureId"] for c in components}

    bad_kind = [u.get("capability_id") for u in unsupported if u.get("kind") not in CAPABILITY_KINDS]
    if bad_kind:
        raise ValueError(f"unsupported_capabilities.json: 'kind' must be one of {CAPABILITY_KINDS}: {bad_kind}")
    capabilities = {
        u["capability_id"]: Capability(
            capability_id=u["capability_id"],
            kind=u["kind"],
            group=u["group"],
            phrases=tuple(u["phrases"]),
            reason=u["reason"],
            alternative_text=u.get("alternativeText", ""),
            ask=u.get("ask") if u.get("available", True) else None,     # the one switch: flip to true when the feature exists
            held_ask=None if u.get("available", True) else u.get("ask"),
            name_parts=tuple(u.get("nameParts", [])),
            alternative_feature_ids=tuple(
                dict.fromkeys(component_to_feature[c] for c in u.get("alternativeComponents", [])
                              if c in component_to_feature)
            ),
        )
        for u in unsupported
    }

    baselines = tuple(sorted(
        (Baseline(
            baseline_id=b["baseline_id"],
            label=b["label"],
            priority=b["priority"],
            signal_features=tuple(b["signal_features"]),
            default_features=tuple(b["default_features"]),
            default_pages=tuple(b["default_pages"]),
        ) for b in baselines_raw["baselines"]),
        key=lambda b: b.priority,
    ))

    provided = {p["id"]: Provided(provided_id=p["id"], name=p["name"], what=p["what"], covers=bool(p.get("covers")),
                             made_with_tool=bool(p.get("made_with_tool"))) for p in sheet["provided"]}
    halfway = tuple(Halfway(halfway_id=h["id"], need=h["need"], offer=h["offer"]) for h in sheet["halfway"])
    clash = (set(provided) | {h.halfway_id for h in halfway}) & set(capabilities)
    if clash or len(provided) != len(sheet["provided"]):
        raise ValueError(f"forge_capabilities.json: ids repeated or also on the unsupported list: {sorted(clash)}")

    page_kinds = tuple(sorted({p for c in components for p in c["pages"]} - {"all"}))
    content_keys = tuple(sorted({k for c in components for k in c["contentNeeds"]}))

    # Fail early if the data files disagree with each other.
    for b in baselines:
        unknown = [f for f in b.signal_features + b.default_features if f not in features]
        bad_pages = [p for p in b.default_pages if p not in page_kinds]
        if unknown or bad_pages:
            raise ValueError(f"site_baselines.json '{b.baseline_id}': unknown features {unknown}, pages {bad_pages}")

    components_by_id = {
        c["component_id"]: Component(
            component_id=c["component_id"],
            feature_id=c["featureId"],
            name=c["name"],
            description=c.get("description", ""),
            keywords=tuple(c.get("keywords") or []),
            user_phrases=tuple(c.get("userPhrases") or []),
            site_role=c["siteRole"],
            pages=tuple(c["pages"]),
            content_needs=tuple(c["contentNeeds"]),
            data_needs=tuple(c.get("dataNeeds") or []),
            not_for=tuple((nf["id"], nf["reason"]) for nf in c.get("notFor") or []),
            pairs_with=tuple(c.get("pairsWith") or []),
        )
        for c in components
    }

    return Catalogue(
        features=features,
        components=components_by_id,
        capabilities=capabilities,
        baselines=baselines,
        provided=provided,
        halfway=halfway,
        page_kinds=page_kinds,
        content_keys=content_keys,
        catalogue_hash=catalogue_hash,
        unsupported_list_hash=unsupported_hash,
        baselines_hash=baselines_hash,
        sheet_hash=sheet_hash,
    )


def impossible_capabilities() -> dict[str, Capability]:
    """The capabilities FORGE always refuses: payments, logins, real-time chat, outside accounts (D-400).
    Only these may cause a refusal anywhere in the code."""
    return load_catalogue().impossible_capabilities()


def custom_ok_capabilities() -> dict[str, Capability]:
    """Things outside the component library that a custom part can build: countdown, 360 tour, branch finder,
    live-stream embed, language toggle of written text, visitor reviews (D-400). Never refused."""
    return load_catalogue().custom_ok_capabilities()
