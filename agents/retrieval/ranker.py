# D:\FYP\FORGE-1\agents\retrieval\ranker.py
"""
Context Retrieval (plan v2, step 0): the catalogue components that can build each feature of the brief.
Code only, no model and no embeddings: with a few dozen components the catalogue already knows the answer.

- A catalogued feature gets every component of that feature (score 1.0). Booking and gallery have two to
  choose from; blog has two parts that are used together.
- A custom feature gets the components whose words match at least half of the feature's own words (and at least
  two of them when it has two or more), best first, at most MAX_CUSTOM_MATCHES. The agreed description and what a
  visitor does with it break ties (D-402). Only page sections are offered: never layouts, site-wide parts or
  overlays (KI-15). A weak match returns nothing, so the part stays custom instead of being forced into a component
  that does not fit.
- Unsupported items and ids the catalogue does not know never get candidates.
"""
import re

from agents.catalogue import Catalogue, Component, load_catalogue
from agents.state import ClarifiedBrief, ComponentCandidate, RetrievalResult

MIN_MATCH = 0.5          # share of the custom feature's words that must appear in the component
MAX_CUSTOM_MATCHES = 3
_STOP = {"a", "an", "and", "the", "of", "for", "to", "with", "on", "in", "my", "our", "your", "their", "where",
         "can", "that", "this", "it", "is", "be", "show", "shows", "page", "section", "website", "site", "custom",
         "feature", "needs", "generated", "code", "want", "need", "like", "some", "add"}


_NOT_PLURAL = {"bus", "campus", "status", "bonus", "focus", "virus", "plus", "census", "chorus", "news", "lens"}


def stem(word: str) -> str:
    """Singular form of a plural, so "classes" and "class" match (KI-20): -ies -> -y, -es after s/x/z/ch/sh, -s."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "shes", "ches", "xes", "zes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "is")) and word not in _NOT_PLURAL:
        return word[:-1]
    return word


def words(text: str) -> set[str]:
    """Lower-case content words in singular form, so "stamps" matches "stamp"."""
    return {stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) >= 3}


def _component_words(c: Component) -> set[str]:
    return words(" ".join((c.name, c.description, *c.keywords, *c.user_phrases)))


def keyword_matches(text: str, cat: Catalogue, description: str = "") -> list[tuple[str, float]]:
    """(component_id, score) for page sections matching at least MIN_MATCH of the text's words (two or more of them
    when the text has two or more), best first. `description` words only break ties (D-402)."""
    wanted = words(text)
    if not wanted:
        return []
    more = words(description) - wanted
    scored = []
    for c in cat.components.values():
        if c.site_role != "section":
            continue                                  # layouts, site-wide parts and overlays are never sections (KI-15)
        own = _component_words(c)
        hit = wanted & own
        share = len(hit) / len(wanted)
        if share >= MIN_MATCH and len(hit) >= min(2, len(wanted)):   # one generic word is not a match (KI-15)
            # words in the component's own name and the description break ties ("price list" -> Services Price List)
            bonus = 0.1 * len(wanted & words(c.name)) / len(wanted) + (0.05 * len(more & own) / len(more) if more else 0)
            scored.append((c.component_id, round(share + bonus, 3)))
    scored.sort(key=lambda s: (-s[1], s[0]))
    return scored[:MAX_CUSTOM_MATCHES]


def rank_and_retrieve_components(brief: ClarifiedBrief) -> RetrievalResult:
    cat = load_catalogue()
    candidates: list[ComponentCandidate] = []
    for f in brief.features:
        if f.tier == "catalogued" and f.id in cat.features:
            candidates += [ComponentCandidate(component_id=cid, score=1.0, feature_id=f.id)
                           for cid in cat.features[f.id].component_ids]
        elif f.tier == "custom":
            # The custom feature's name is the owner's own words; the agreed description and the visitor's action
            # (D-400) help choose between close matches.
            candidates += [ComponentCandidate(component_id=cid, score=score, feature_id=f.id)
                           for cid, score in keyword_matches(f.name, cat, f"{f.description} {f.visitor_action}")]
    return RetrievalResult(candidates=candidates)
