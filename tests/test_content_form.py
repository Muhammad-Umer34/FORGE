"""The business details form (D-259): built from the site's own list of details, and what the owner may enter."""
import pytest

from agents.content_merge import filled, form_view, validate
from agents.state import ContentField, Need
from test_backend_agent import salon_plan

FIELDS = [
    ContentField(key="business_name", label="Business name", kind="fact", type="text"),
    ContentField(key="phone", label="Phone", kind="fact", type="phone"),
    ContentField(key="email", label="Email", kind="fact", type="email", required=False),
    ContentField(key="map_embed_url", label="Map link", kind="fact", type="url", required=False),
    ContentField(key="about_text", label="About text", kind="fact", type="long_text", required=False),
    ContentField(key="social_handles", label="Social links", kind="fact", type="text", required=False),
    ContentField(key="hours", label="Opening hours", kind="fact", type="long_text", required=False),
    ContentField(key="logo", label="Logo", kind="image", type="image", required=False),
    ContentField(key="members", label="Team", kind="list", type="text", required=False, item_fields=[
        Need(name="name", kind="fact"), Need(name="role", kind="fact", required=False),
        Need(name="avatarUrl", kind="image", type="image", required=False)]),
    ContentField(key="highlights", label="Highlights", kind="list", type="text", required=False),
]


def test_the_form_comes_from_the_sites_own_list():
    plan = salon_plan()
    groups = form_view(plan.content_schema, plan.sample_content)
    by_key = {f["key"]: (g["id"], f) for g in groups for f in g["fields"]}
    assert set(by_key) == {f.key for f in plan.content_schema}               # only what the site uses
    assert by_key["business_name"][0] == "business" and by_key["logo"][1]["widget"] == "image"
    assert by_key["services"][0] == "lists" and by_key["services"][1]["widget"] == "list"
    assert [i["name"] for i in by_key["services"][1]["items"]][:2] == ["name", "price"]
    assert by_key["business_name"][1]["hint"]                                # the sample shows as a hint
    widgets = {f["key"]: f["widget"] for g in form_view(FIELDS, {}) for f in g["fields"]}
    assert widgets["social_handles"] == "social" and widgets["hours"] == "hours" and widgets["phone"] == "phone"


def test_good_values_are_kept_and_cleaned():
    cleaned, problems = validate(FIELDS, {
        "business_name": "  Glow Salon\x07 ", "phone": "0300 1234567", "email": "hi@glow.pk",
        "map_embed_url": "https://maps.google.com/?q=glow", "about_text": "<script>alert(1)</script> We cut hair.",
        "social_handles": {"instagram": "https://instagram.com/glow", "facebook": ""},
        "hours": [{"day": "Monday", "opens": "09:00", "closes": "18:00"}, {"day": "Sunday", "closed": True}],
        "logo": "img-1", "members": [{"name": "Sara", "role": "Stylist", "avatarUrl": "img-2"}],
        "highlights": ["Walk-ins welcome"]}, assets={"img-1", "img-2"})
    assert problems == {}
    assert cleaned["business_name"] == "Glow Salon"                            # trimmed, control character gone
    assert cleaned["about_text"].startswith("<script>")                        # kept as text; React shows it as text
    assert cleaned["social_handles"] == {"instagram": "https://instagram.com/glow"}
    assert cleaned["hours"][1] == {"day": "Sunday", "closed": True} and cleaned["members"][0]["avatarUrl"] == "img-2"


@pytest.mark.parametrize("key, value, words", [
    ("phone", "call me", "a number like"),
    ("email", "not-an-email", "an email address"),
    ("map_embed_url", "javascript:alert(1)", "https://"),
    ("map_embed_url", "http://maps.google.com", "https://"),
    ("social_handles", {"instagram": "https://evil.example/glow"}, "@yourname"),
    ("social_handles", "just text", "social links"),
    ("hours", [{"day": "Monday", "opens": "09:00", "closes": "09:00"}], "must differ"),
    ("hours", [{"day": "Funday", "opens": "09:00", "closes": "18:00"}], "opening hours"),
    ("business_name", "x" * 201, "under 200"),
    ("about_text", "a site to spread hate against a religious group", "can't be used"),     # D-255 on site text
    ("logo", "img-unknown", "upload an image"),
    ("members", [{"role": "Stylist"}], "Item 1: please fill in 'name'"),
    ("members", [{"name": "A"}] * 31, "at most 30"),
])
def test_bad_values_get_a_plain_message(key, value, words):
    cleaned, problems = validate(FIELDS, {key: value}, assets={"img-1"})
    assert words in problems[key] and key not in cleaned


def test_the_banner_count_follows_the_required_fields():
    assert filled(FIELDS, {}) == (0, 2)
    assert filled(FIELDS, {"business_name": "Glow", "phone": "", "members": []}) == (1, 2)
    assert filled(FIELDS, {"business_name": "Glow", "phone": "0300 1234567"}) == (2, 2)


@pytest.mark.parametrize("network, typed, link", [
    ("instagram", "@ayeshascakes", "https://instagram.com/ayeshascakes"),
    ("instagram", "ayeshascakes", "https://instagram.com/ayeshascakes"),
    ("instagram", "instagram.com/ayeshascakes", "https://instagram.com/ayeshascakes"),
    ("instagram", "http://www.instagram.com/ayeshascakes/", "https://instagram.com/ayeshascakes/"),
    ("facebook", "Ayesha.Cakes", "https://facebook.com/Ayesha.Cakes"),
    ("tiktok", "@ayesha", "https://tiktok.com/@ayesha"),
    ("youtube", "ayeshabakes", "https://youtube.com/@ayeshabakes"),
    ("whatsapp", "0300 1234567", "https://wa.me/923001234567"),
    ("instagram", "https://evil.example/x", None),
    ("instagram", "my cakes page", None),
    ("instagram", "instagram.com", None),
    ("whatsapp", "call me", None),
])
def test_owners_can_type_a_name_handle_or_link(network, typed, link):
    from agents.content_merge.form_handler import social_link
    assert social_link(network, typed) == link


def test_social_links_are_never_required():
    from agents.content_merge.form_handler import filled
    from agents.state import ContentField
    fields = [ContentField(key="social_handles", label="Social handles", kind="fact", type="text", required=True)]
    assert filled(fields, {}) == (0, 0)


def test_hours_that_close_after_midnight_are_kept():                          # D-278 (friend test: 5 pm to 2 am)
    cleaned, problems = validate(FIELDS, {"hours": [{"day": "Friday", "opens": "17:00", "closes": "02:00"}]}, assets=set())
    assert problems == {} and cleaned["hours"] == [{"day": "Friday", "opens": "17:00", "closes": "02:00"}]

