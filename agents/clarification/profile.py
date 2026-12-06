# D:\FYP\FORGE-1\agents\clarification\profile.py
"""
The business profile (clarification quality plan, Day 1): what the owner said about the business, kept with their own
words. Record only for now: no question, plan or site reads it yet.

The model proposes facts (a key from FACT_KEYS, a value, the exact words); this module keeps a fact only when
- the key is one we know,
- the owner's words are really in the request (same check as grounding.items_from_model), and
- the value is allowed for that key: a recipe option for choices, a plain number in range for numbers, and, for text,
  words that appear in the request (so a fact cannot be invented).
Anything else is dropped and reported as a flag. No case is hard-coded: the options of a choice come from the recipes
in components/data_patterns.json.
"""
import re

from agents.clarification.grounding import evidence_found
from agents.clarification.policy import mask_private
from agents.clarification.schemas import IntakeFact
from agents.planning import data_patterns
from agents.state import BusinessFact, ClarificationState

MAX_FACTS = 30
# key -> (kind, repeatable, recipe switch whose options a choice must use)
FACT_KEYS: dict[str, tuple[str, bool, tuple[str, str] | None]] = {
    "business_name": ("text", False, None),
    "phone": ("phone", False, None),
    "whatsapp": ("phone", False, None),
    "instagram": ("text", False, None),
    "item": ("text", True, None),                           # one thing they sell, a name only
    "menu_categories": ("choice", False, ("yes_no", "")),   # the menu is split into categories
    "menu_category": ("text", True, None),                  # a named category
    "notice_hours": ("number:1:720", False, None),          # how much notice an order needs, in hours
    "fulfilment": ("choice", False, ("orders", "fulfilment")),   # "takeaway" means pick up
    "delivery_radius_km": ("number:0.1:500", False, None),
    "branches": ("int:1:20", False, None),
    "item_options": ("choice", False, ("orders", "item_options")),
    "item_option": ("text", True, None),                    # a kind of option: size, flavour
}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def key_help() -> str:
    """The FACT KEYS list for the intake prompt, with the allowed values of each choice read from the recipes."""
    lines = []
    for key, (kind, repeatable, switch) in FACT_KEYS.items():
        allowed = _options(switch)
        what = ("one of " + ", ".join(allowed)) if allowed else \
            {"text": "short text, words from the request", "phone": "the number as written"}.get(kind.split(":")[0]) or \
            ("a number" + (" (hours)" if key == "notice_hours" else " (km)" if key.endswith("_km") else ""))
        lines.append(f"- {key}: {what}{'; one fact per item' if repeatable else ''}")
    return "\n".join(lines)


def _options(switch: tuple[str, str] | None) -> list[str]:
    if not switch:
        return []
    pattern, switch_id = switch
    if pattern == "yes_no":
        return ["yes", "no"]
    recipe = data_patterns.load().get(pattern, {})
    return [str(o["value"]) for s in recipe.get("switches", []) if s["id"] == switch_id for o in s["options"]]


def _clean(value: str) -> str:
    return " ".join(mask_private(value or "").split())[:80]


def _number(kind: str, value: str) -> str | None:
    _, low, high = kind.split(":")
    m = _NUMBER.search(value)
    if not m:
        return None
    number = float(m.group(0))
    if not (float(low) <= number <= float(high)) or (kind.startswith("int") and number != int(number)):
        return None
    return str(int(number)) if number == int(number) else str(number)


def _checked(fact: IntakeFact, source_text: str) -> str | None:
    """The cleaned value, or None when the key, the words or the value do not hold up."""
    spec = FACT_KEYS.get(fact.key)
    if spec is None or not evidence_found(fact.evidence, source_text):
        return None
    kind, _, switch = spec
    value = _clean(fact.value)
    if not value:
        return None
    if kind == "choice":
        return value.lower() if value.lower() in _options(switch) else None
    if kind.startswith(("number", "int")):
        return _number(kind, value)
    if kind == "phone":
        digits = re.sub(r"\D", "", value)
        return value if 7 <= len(digits) <= 15 and digits in re.sub(r"\D", "", source_text) else None
    return value if evidence_found(value, source_text) else None            # text must come from the request


def facts_from_model(raw: list[IntakeFact], source_text: str,
                     source: str = "said") -> tuple[list[BusinessFact], list[str]]:
    """The facts that pass the checks, and a flag for each one dropped."""
    kept: list[BusinessFact] = []
    flags: list[str] = []
    for fact in raw:
        value = _checked(fact, source_text)
        if value is None:
            flags.append(f"dropped_unverified_fact:{fact.key}")
            continue
        repeatable = FACT_KEYS[fact.key][1]
        same_key = [f for f in kept if f.key == fact.key]
        if (fact.key, value.lower()) in {(f.key, f.value.lower()) for f in kept}:
            continue
        if same_key and not repeatable:             # two different answers for one thing: keep the first, not sure
            same_key[0].sure = False
            flags.append(f"conflicting_fact:{fact.key}")
            continue
        if len(kept) >= MAX_FACTS:
            flags.append("too_many_facts")
            break
        kept.append(BusinessFact(key=fact.key, value=value, owner_words=_clean(fact.evidence), source=source,
                                 sure=bool(fact.certain)))
    return kept, flags


# ---------------------------------------------------------------- Day 2: the profile answers questions
def merge(c: ClarificationState, new: list[BusinessFact]) -> None:
    """Facts from a typed answer join the profile. A later answer to a single-value key replaces the older fact
    (the owner just said it); a repeatable key only adds what is new."""
    for fact in new:
        if FACT_KEYS[fact.key][1]:
            if not any(f.key == fact.key and f.value.lower() == fact.value.lower() for f in c.profile):
                c.profile.append(fact)
        else:
            c.profile = [f for f in c.profile if f.key != fact.key] + [fact]


def _fact(c: ClarificationState, key: str) -> BusinessFact | None:
    return next((f for f in c.profile if f.key == key), None)


def _switch_value(fact: BusinessFact, switch: dict) -> str | None:
    """The option of a recipe switch that a fact means: the same value, or for a number the option with that number."""
    for o in switch["options"]:
        if o["value"] == fact.value.lower() or ("number" in o and _same_number(o["number"], fact.value)):
            return o["value"]
    return None


def _same_number(number, text: str) -> bool:
    m = _NUMBER.search(text)
    return bool(m) and float(m.group(0)) == float(number)


def switch_hint(c: ClarificationState, switch: dict) -> tuple[str | None, bool]:
    """(the option the owner's words point to, whether we are sure). The link is the "fact" of the switch in the recipes."""
    fact = _fact(c, switch.get("fact", "")) if switch.get("fact") else None
    value = _switch_value(fact, switch) if fact else None
    return (value, fact.sure) if value else (None, False)


def locked_choices(c: ClarificationState) -> tuple[dict[str, str], list[BusinessFact]]:
    """Recipe answers the profile settles for sure ("recipe.switch" -> option), and the facts that settled them."""
    locked, used = {}, []
    for recipe in data_patterns.load().values():
        for switch in recipe["switches"]:
            value, sure = switch_hint(c, switch)
            if value and sure:
                locked[f"{recipe['id']}.{switch['id']}"] = value
                used.append(_fact(c, switch["fact"]))
    return locked, used


def delivery_radius(c: ClarificationState) -> str | None:
    """The delivery radius in km when the owner said it for sure."""
    fact = _fact(c, "delivery_radius_km")
    return fact.value if fact and fact.sure else None


_STOP = {"the", "a", "an", "of", "to", "and", "or", "my", "our", "we", "i", "in", "for", "on", "is", "it", "with"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+|[0-9]+", (text or "").lower()) if w not in _STOP}


def covered(c: ClarificationState, request: str, facts_only: bool = False) -> bool:
    """True when a "we may not have covered" request is already on the summary: its words are (nearly all) in the
    owner's words for a fact the plan uses, or in a request item the summary lists (included, chosen or not
    possible). The model words these notes its own way, so three quarters of the words are enough. Then the note
    would only contradict "What we heard from you"."""
    _, used = locked_choices(c)
    used += [f for f in c.profile if f.sure and f.key in ("branches", "delivery_radius_km", "fulfilment")]
    sources = [f.owner_words for f in used]
    if not facts_only:
        sources += [f"{i.text} {i.evidence}" for i in c.requested_items
                    if not i.retracted and i.resolution not in ("unresolved", "dropped_by_user")]
    have = set().union(*(_words(s) for s in sources)) if sources else set()
    want = _words(request)
    return bool(want) and len(want & have) >= 0.75 * len(want)
