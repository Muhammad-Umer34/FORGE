# D:\FYP\FORGE-1\agents\content_merge\form_handler.py
"""
The business details form (D-259): built by code from the site's own list of details (`plan.content_schema`), and
the checks on what the owner enters. The values never reach a model: they are stored apart from the agents' state
and put into the pages by code (injector.py).

Each field becomes one form widget by its kind and type; two structured facts get their own widget: `social_handles`
(network -> https link on that network) and `hours` (a week of opening hours). Images are stored as uploads and the
values hold their ids.
"""
import json
import re
from typing import Any

from agents.catalogue import COMPONENTS_DIR
from agents.clarification.policy import code_guard
from agents.planning.owner_words import detail_label
from agents.state import ContentField

MAX_TEXT, MAX_LONG_TEXT, MAX_LIST_ITEMS = 200, 2_000, 30
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
# Social networks live in a JSON catalogue (components/social_networks.json), not in code: the hosts a link may use,
# the profile link made from a name or @handle, and the name shown to the owner.
_NETWORKS = json.loads((COMPONENTS_DIR / "social_networks.json").read_text(encoding="utf-8"))["networks"]
SOCIAL = {n["id"]: tuple(n["hosts"]) for n in _NETWORKS}
NETWORK_NAMES = {n["id"]: n["name"] for n in _NETWORKS}
GROUPS = [("business", "Your business"), ("online", "Online"), ("photos", "Photos"), ("lists", "Lists"),
          ("more", "More details")]
_BUSINESS = {"business_name", "logo", "about_text", "phone", "whatsapp", "email", "address", "hours", "badge",
             "offer_badge", "emergency_note", "timezone_note", "additional_info"}
_ONLINE = {"social_handles", "map_embed_url", "video_url", "live_url"}
_PHONE = re.compile(r"^[0-9+() .-]{6,24}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def widget(field: ContentField) -> str:
    if field.key == "social_handles":
        return "social"
    if field.key == "hours":
        return "hours"
    if field.kind == "list":
        return "list"
    if field.kind == "image" or field.type == "image":
        return "image"
    return field.type


def group(field: ContentField) -> str:
    if field.key in _BUSINESS:
        return "business"
    if field.key in _ONLINE:
        return "online"
    if widget(field) == "image":
        return "photos"
    return "lists" if field.kind == "list" else "more"


# Labels in the owner's words (Round 4 H11: "Photos" said nothing about the hero; "Avatarurl", "Imageurl").
OWNER_LABELS = {"photos": "Main picture", "logo": "Logo"}
OWNER_HINTS = {"photos": "The large picture at the top of your home page."}


def item_label(name: str) -> str:
    """"avatarUrl" -> "Photo", "authorName" -> "Author name"."""
    if re.search(r"(image|avatar|photo|picture)(url)?$", name, re.I):
        return "Photo"
    words = re.sub(r"(?<!^)(?=[A-Z])", " ", name).replace("_", " ").strip().lower()
    return words[:1].upper() + words[1:]


def form_view(fields: list[ContentField], samples: dict[str, Any]) -> list[dict]:
    """The form, grouped: each field with its widget, whether it is required, its list item fields, and the sample
    shown as a hint."""
    out = []
    for gid, title in GROUPS:
        own = [f for f in fields if group(f) == gid]
        if own:
            out.append({"id": gid, "title": title, "fields": [{
                "key": f.key, "label": OWNER_LABELS.get(f.key) or detail_label(f.label), "widget": widget(f),
                "required": f.required and f.key not in OPTIONAL,
                "items": [{"name": i.name, "label": item_label(i.name),
                           "widget": "image" if i.kind == "image" or i.type == "image" else i.type,
                           "required": i.required} for i in f.item_fields],
                "hint": OWNER_HINTS.get(f.key) or _hint(samples.get(f.key)),
                "networks": list(SOCIAL) if widget(f) == "social" else None,
                "network_names": dict(NETWORK_NAMES) if widget(f) == "social" else None,
            } for f in own]})
    return out


def _hint(sample: Any) -> Any:
    return sample if isinstance(sample, (str, int, float)) and not str(sample).startswith("/") else None


def filled(fields: list[ContentField], values: dict[str, Any]) -> tuple[int, int]:
    """(required fields filled, required fields): the site's sample banner goes when they match."""
    required = [f for f in fields if f.required and f.key not in OPTIONAL]
    return sum(1 for f in required if _present(values.get(f.key))), len(required)


def _present(value: Any) -> bool:
    return value not in (None, "", [], {})


class Problems(dict):
    """{field key: plain message}; empty when everything is fine."""


def _text(value: Any, label: str, limit: int, problems: Problems, key: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        problems[key] = f"Please check '{label}'."
        return None
    text = _CONTROL.sub("", str(value)).strip()
    if len(text) > limit:
        problems[key] = f"Please keep '{label}' under {limit:,} characters."
        return None
    if code_guard(text):                                   # the same rule as requests (D-255)
        problems[key] = f"'{label}' contains text that can't be used on your site."
        return None
    return text or None


def _typed(kind: str, value: Any, label: str, problems: Problems, key: str, assets: set[str]) -> Any:
    if kind == "boolean":
        return bool(value) if value not in (None, "") else None
    if kind in ("number", "money") and isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if kind == "image":
        if value in (None, ""):
            return None
        if str(value) not in assets:
            problems[key] = f"Please upload an image for '{label}' again."
            return None
        return str(value)
    text = _text(value, label, MAX_LONG_TEXT if kind == "long_text" else MAX_TEXT, problems, key)
    if text is None:
        return None
    if kind == "phone" and not _PHONE.match(text):
        problems[key] = f"Please check '{label}': a number like 0300 1234567."
    elif kind == "email" and not _EMAIL.match(text):
        problems[key] = f"Please check '{label}': an email address like name@example.com."
    elif kind == "url" and not text.lower().startswith("https://"):
        problems[key] = "Please use a full web address starting with https://."
    else:
        return text
    return None


# A name or handle becomes the network's own link (owners type "@ayeshascakes", not a whole link).
PROFILE = {n["id"]: n["profile"] for n in _NETWORKS if n.get("profile")}
_HANDLE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")
OPTIONAL = {"social_handles"}          # owners add only the networks they have; none is fine


def social_link(network: str, text: str) -> str | None:
    """The full https link for what the owner typed: a link, "instagram.com/name", "@name", "name", or for WhatsApp
    a phone number. None when it cannot be one of this network's links."""
    from agents.frontend_generator.compiler import whatsapp_number
    hosts, text = SOCIAL.get(network), " ".join(str(text).split())
    if not hosts or not text:
        return None
    bare = re.sub(r"^(https?://)?(www\.)?", "", text, flags=re.I)
    host = bare.split("/")[0].lower()
    if any(host == h or host.endswith("." + h) for h in hosts):
        return "https://" + bare if "/" in bare.strip("/") else None       # a link needs a page, not just the site
    if network == "whatsapp":
        digits = whatsapp_number(text)
        return f"https://wa.me/{digits}" if 10 <= len(digits) <= 15 and _PHONE.match(text) else None
    handle = text.lstrip("@")
    return PROFILE[network].format(handle) if _HANDLE.match(handle) else None


def _social(value: Any, problems: Problems, key: str) -> dict | None:
    if not isinstance(value, dict):
        if value not in (None, ""):
            problems[key] = "Please check your social links."
        return None
    out = {}
    for network, typed in value.items():
        if typed in (None, ""):
            continue
        link = social_link(network, typed)
        if not link:
            name = NETWORK_NAMES.get(network, network.capitalize())
            hint = "your WhatsApp number" if network == "whatsapp" else f"your {name} name (like @yourname) or link"
            problems[key] = f"Please check {name}: type {hint}." if network in SOCIAL else "Please check your social links."
            return None
        out[network] = link
    return out or None


def _hours(value: Any, problems: Problems, key: str) -> list | None:
    if value in (None, "", []):
        return None
    if not isinstance(value, list):
        problems[key] = "Please check your opening hours."
        return None
    out = []
    for row in value:
        day = row.get("day") if isinstance(row, dict) else None
        if day not in DAYS:
            problems[key] = "Please check your opening hours."
            return None
        if row.get("closed"):
            out.append({"day": day, "closed": True})
        elif _TIME.match(str(row.get("opens", ""))) and _TIME.match(str(row.get("closes", ""))) \
                and row["opens"] != row["closes"]:         # a closing time before the opening one = after midnight (D-278)
            out.append({"day": day, "opens": row["opens"], "closes": row["closes"]})
        else:
            problems[key] = f"Please check the hours for {day}: the opening and closing times must differ, like 09:00 to 18:00 " \
                                f"(or 17:00 to 02:00 to close after midnight)."
            return None
    return out


def validate(fields: list[ContentField], values: dict[str, Any], assets: set[str]) -> tuple[dict, Problems]:
    """The cleaned values for the site's fields, and a plain message per field that is wrong. Fields the site no
    longer uses are ignored here (the caller keeps what was stored before). `assets`: the project's image ids."""
    cleaned, problems = {}, Problems()
    for f in fields:
        if f.key not in values:
            continue
        value, w = values[f.key], widget(f)
        if w == "social":
            cleaned[f.key] = _social(value, problems, f.key)
        elif w == "hours":
            cleaned[f.key] = _hours(value, problems, f.key)
        elif w == "list":
            cleaned[f.key] = _list(f, value, problems, assets)
        else:
            cleaned[f.key] = _typed(w, value, f.label, problems, f.key, assets)
    return {k: v for k, v in cleaned.items() if k not in problems}, problems


def _list(f: ContentField, value: Any, problems: Problems, assets: set[str]) -> list | None:
    if value in (None, "", []):
        return None
    if not isinstance(value, list):
        problems[f.key] = f"Please check '{f.label}'."
        return None
    if len(value) > MAX_LIST_ITEMS:
        problems[f.key] = f"'{f.label}' can have at most {MAX_LIST_ITEMS} items."
        return None
    if not f.item_fields:                                  # a list of plain words (categories, highlights)
        out = [t for t in (_text(v, f.label, MAX_TEXT, problems, f.key) for v in value) if t]
        return out if f.key not in problems else None
    out = []
    for n, item in enumerate(value, 1):
        if not isinstance(item, dict):
            problems[f.key] = f"Item {n} of '{f.label}' is not filled in correctly."
            return None
        row = {}
        for i in f.item_fields:
            label = i.name.replace("_", " ")
            kind = "image" if i.kind == "image" or i.type == "image" else i.type
            v = _typed(kind, item.get(i.name), label, problems, f.key, assets)
            if f.key in problems:
                problems[f.key] = f"Item {n}: {problems[f.key]}"
                return None
            if v is None and i.required:
                problems[f.key] = f"Item {n}: please fill in '{label}'."
                return None
            if v is not None:
                row[i.name] = v
        if row:
            out.append(row)
    return out or None
