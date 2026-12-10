"""
The custom-part check (D-309, D-461). The wish talks of the fixed questions were removed with that path (D-458).
"""
from agents.catalogue import Catalogue
from agents.clarification import grounding
from agents.state import WishTalk


def custom_capability(talk: WishTalk, cat: Catalogue) -> str | None:
    """A custom part whose agreed name or description needs something FORGE never builds (payments, login), found by
    the checks that already exist (D-309, W-26): the capability's own phrases (grounding._phrase_capability) and its
    `nameParts` (the plan check on record types and routes). What it will not do (cannot_promise) is not read."""
    from agents.planning.checks import forbidden_capability     # here: planning imports this package
    text = f"{talk.agreed_name or ''} {talk.agreed_description or ''}"
    found = grounding._phrase_capability(text, cat) or forbidden_capability(text, cat)
    return found if found in cat.impossible_capabilities() else None      # D-461: only impossible ones refuse

