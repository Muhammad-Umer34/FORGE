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
import math
import re

from agents.clarification.grounding import evidence_found
from agents.clarification.policy import mask_private
from agents.clarification.schemas import IntakeFact
from agents.fallback_log import differs, fallback_decided
from agents.planning import data_patterns
from agents.state import BusinessFact, ClarificationState

MAX_FACTS = 50
# key -> (kind, repeatable, recipe switch whose options a choice must use)
FACT_KEYS: dict[str, tuple[str, bool, tuple[str, str] | None]] = {
    "business_name": ("text", False, None),
    "location": ("text", False, None),                      # where the business is: "the town or area, as the owner wrote it" (not a delivery area)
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
    "order_timing": ("enum:asap,later,both", False, None),  # when an order is for: right away, a later date, or the customer chooses (D-313)
    "ready_in": ("text", False, None),                      # how long an order takes, in the owner's words: "about 45 minutes" (D-313)
    "item_options": ("choice", False, ("orders", "item_options")),
    "item_option": ("text", True, None),                    # a kind of option: size, flavour
    # Day 2 of the friend-test plan (D-299): what a service business owner typed, kept as real rows at build.
    "staff": ("text", True, None),                          # one person who serves customers, a first name
    "item_price": ("pair:price", True, None),               # "Haircut=1500": the item's price in the business's currency
    "item_minutes": ("pair:minutes", True, None),           # "Haircut=45": how long the service takes
    "form_field": ("text", True, None),                     # one thing visitors fill in: "Class (Matric or FSc)"
    "open_hours": ("hours", True, None),                    # "Monday=11:00-20:00" or "Monday=closed", one per day
}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def key_help() -> str:
    """The FACT KEYS list for the intake prompt, with the allowed values of each choice read from the recipes."""
    lines = []
    for key, (kind, repeatable, switch) in FACT_KEYS.items():
        allowed = kind.removeprefix("enum:").split(",") if kind.startswith("enum:") else _options(switch)
        what = ("one of " + ", ".join(allowed)) if allowed else \
            {"text": "short text, words from the request", "phone": "the number as written",
             "pair:price": "name=price as a plain number in the business's currency, e.g. Haircut=15", "pair:minutes": "name=minutes, e.g. Haircut=45",
             "hours": "Day=HH:MM-HH:MM in 24 hours, or Day=closed, e.g. Monday=11:00-20:00 (one fact per day)",
             }.get(kind) or {"text": "short text, words from the request", "phone": "the number as written"}.get(kind.split(":")[0]) or \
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


def _from_parts(kind: str, fact: IntakeFact) -> str | None:
    """A pair or a day built from the model's own fields (D-305), in the same "name=number" / "Day=HH:MM-HH:MM" form
    the rest of FORGE keeps; None when the model gave no parts."""
    if kind.startswith("pair") and (fact.name or "").strip() and fact.number is not None and math.isfinite(fact.number):
        number = int(fact.number) if fact.number == int(fact.number) else fact.number
        return f"{fact.name.strip()}={number}"
    if kind == "hours" and (fact.day or "").strip() and (fact.closed or (fact.opens and fact.closes)):
        return f"{fact.day.strip()}=" + ("closed" if fact.closed else f"{fact.opens.strip()}-{fact.closes.strip()}")
    return None


def _checked(fact: IntakeFact, source_text: str) -> str | None:
    """The cleaned value, or None when the key, the words or the value do not hold up."""
    spec = FACT_KEYS.get(fact.key)
    if spec is None or not evidence_found(fact.evidence, source_text):
        return None
    kind, _, switch = spec
    value = _clean(fact.value)
    if kind.startswith("pair") or kind == "hours":
        parts = _from_parts(kind, fact)
        if parts is None:                                     # the old string format decides (fallback)
            fallback_decided("profile_pairs", f"{fact.key} read from '{value}'")
        elif value and parts.replace(" ", "").lower() != value.replace(" ", "").lower():
            differs("profile_pairs", f"{fact.key}: fields '{parts}', string '{value}'")
        value = _clean(parts) if parts else value
    if not value:
        return None
    if kind == "choice":
        return value.lower() if value.lower() in _options(switch) else None
    if kind.startswith("enum:"):
        return value.lower() if value.lower() in kind.removeprefix("enum:").split(",") else None
    if kind.startswith(("number", "int")):
        return _number(kind, value)
    if kind.startswith("pair"):
        name, _, number = value.partition("=")
        number = _number("number:0:1000000" if kind.endswith("price") else "number:1:1440", number)
        if not name.strip() or number is None or not evidence_found(name.strip(), source_text):
            return None
        if kind.endswith("price") and number not in re.sub(r"(?<=\d)[,.](?=\d{3}\b)", "", source_text):
            return None                                   # a price must be a number the owner wrote
        return f"{name.strip()}={number}"
    if kind == "hours":
        return _hours(value)
    if kind == "phone":
        digits = re.sub(r"\D", "", value)
        return value if 7 <= len(digits) <= 15 and digits in re.sub(r"\D", "", source_text) else None
    return value if evidence_found(value, source_text) else None            # text must come from the request


DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_HOURS = re.compile(r"^([a-z]+)=(?:closed|(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2}))$")


def _hours(value: str) -> str | None:
    """"monday=11:00-20:00" -> "Monday=11:00-20:00", "monday=closed" -> "Monday=closed"; None when it is not a day with
    real times (the closing time later than the opening time: a night shift is not kept, KI-48)."""
    m = _HOURS.match(value.strip().lower().replace(" ", ""))
    day = next((d for d in DAY_NAMES if m and d.lower() == m.group(1)), None)
    if not day:
        return None
    if value.strip().lower().endswith("closed"):
        return f"{day}=closed"
    a, b, c, d = (int(x) for x in m.groups()[1:])
    if a > 23 or c > 23 or b > 59 or d > 59 or (c, d) <= (a, b):
        return None
    return f"{day}={a:02d}:{b:02d}-{c:02d}:{d:02d}"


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
        if fact.key in FACT_KEYS and FACT_KEYS[fact.key][1]:      # a free key (D-462) holds one value
            if not any(f.key == fact.key and f.value.lower() == fact.value.lower() for f in c.profile):
                c.profile.append(fact)
        else:
            c.profile = [f for f in c.profile if f.key != fact.key] + [fact]


def _fact(c: ClarificationState, key: str) -> BusinessFact | None:
    return next((f for f in c.profile if f.key == key), None)


def _switch_value(fact: BusinessFact, switch: dict) -> str | None:
    """The option of a recipe switch that a fact means: the same value, or for a number the option with that number."""
    for o in switch["options"]:
        if (o["value"] == fact.value.lower() or fact.value.lower() in o.get("match", ())
                or ("number" in o and _same_number(o["number"], fact.value))):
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


def covered(c: ClarificationState, request: str, facts_only: bool = False, told: bool = False) -> bool:
    """True when a "we may not have covered" request is already on the summary: its words are (nearly all) in the
    owner's words for a fact the plan uses, or in a request item the summary lists (included, chosen or not
    possible). The model words these notes its own way, so three quarters of the words are enough. Then the note
    would only contradict "What we heard from you".
    told (D-310, with the wish talk on): also a wish settled by a talk and shown as "Left out" (told once, not again
    under "Please check"), the owner's checked words about what and where the business is (not a request), and a
    typed answer whose question is settled (already applied)."""
    _, used = locked_choices(c)
    used += [f for f in c.profile if f.sure and f.key in ("branches", "delivery_radius_km", "fulfilment")]
    sources = [f.owner_words for f in used]
    if not facts_only:
        sources += [f"{i.text} {i.evidence}" for i in c.requested_items
                    if not i.retracted and i.resolution not in ("unresolved", "dropped_by_user", "talk", "left_out")]
    if told and not facts_only:
        settled = {t.item_id for t in c.wish_talks if t.status == "settled"}
        sources += [f"{i.text} {i.evidence}" for i in c.requested_items if i.item_id in settled]
        sources += list(c.business_words) + [f.owner_words for f in c.profile if f.key == "location" and f.sure]
        sources += [q.answer_text for q in c.questions if q.answer_text and _settled(c, q.slot)]
    have = set().union(*(_words(s) for s in sources)) if sources else set()
    want = _words(request)
    return bool(want) and len(want & have) >= 0.75 * len(want)


def _settled(c: ClarificationState, slot: str) -> bool:
    """The question's gap is closed: its item is no longer open, or its slot is answered (D-310)."""
    if slot.startswith("item:"):
        item = next((i for i in c.requested_items if i.item_id == slot.removeprefix("item:")), None)
        return item is not None and item.resolution not in ("unresolved", "ambiguous", "talk")
    named = next((s for s in c.slots if s.name == slot), None)
    return named is not None and named.status == "answered"
