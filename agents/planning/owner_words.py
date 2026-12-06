"""The plan screen speaks the owner's language: no field names, no component words (clarification quality plan, live
fix round 1). The labels come from the component catalogue and from the model's data design, so they are rewritten
here once, in one place, and a test fails on any developer word that is left."""
import re

DETAIL_WORDS = {
    "testimonials items": "Customer reviews to show",
    "item availability": "Which menu items are available",
    "about text": "About us text",
    "about us stats": "About us numbers",
    "about us features": "About us highlights",
    "hours": "Opening hours",
    "timezone note": "Your time zone",
    "emergency note": "Note for urgent or after-hours calls",
    "address city state zip": "City, state and postcode",
    "additional info": "Extra information",
    "map embed url": "Map link",
    "social handles": "Social media links",
    "features grid features": "What you offer (3 to 6 short points)",
    "image gallery items": "Photos of your work",
    "members": "Your team",
}
# Words an owner never needs to read: a label that still has one is a bug (checked by a test).
DEVELOPER_WORDS = re.compile(r"\b(url|embed|json|slug|api|html|css|schema|component|props?)\b|[a-z]+_[a-z]+", re.I)


def detail_label(label: str) -> str:
    return DETAIL_WORDS.get(label.strip().lower(), label)


def column_label(column: str, field_labels: dict[str, str]) -> str:
    """A dashboard column: the field's own label ("Needed on"), else its name in plain words ("Customer name")."""
    if column in field_labels:
        return field_labels[column]
    words = column.replace("_", " ").strip()
    return words[:1].upper() + words[1:]
