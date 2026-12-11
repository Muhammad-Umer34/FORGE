# D:\FYP\FORGE-1\agents\frontend_generator\compiler.py
"""
The frontend agent, version 1 (D-240): an approved Build Plan in, the site's files out. No model call: every file is
made by code, so the same plan and seed always give the same files (Phase 3 plan, item 3.1) and every prop can be
type-checked against its component.

Where each component input comes from (kinds from components/component_needs.json):
- copy: the plan's texts (slot `section.prop`), with {placeholders} filled from the sample content;
- fact, list, image: the sample content (key from content_schema.section_keys), shaped to the input's type;
- setting: the section's settings; links, menu and footer columns made from the pages;
- live: sample data until the backend agent exists;
- code: left out (handlers, className), except the copyright line.
Backend and database agents come later: forms show their success message but store nothing yet.
"""
import json
import re
from datetime import date, timedelta
from typing import Any

from agents import site_locale
from agents.frontend_generator.photos import Dealer
from agents.planning import direction as design
from agents.planning.data_patterns import one
from agents.planning import fixed
from agents.planning.content_schema import load_needs, needs_of, section_keys, snake
from agents.state import BuildPlan, PlannedComponent

DEFAULT_FONT = "Inter"
DEFAULT_RADIUS = "0.625rem"
IMAGE_FIELDS = {"src", "url", "imageUrl", "image", "heroImageUrl", "backgroundImageUrl", "ogImageUrl", "photo"}
PERSON_FIELDS = {"avatarUrl"}
PAGE_ONLY_SPEC_KEYS = ("cart",)     # what the compiler adds to a form's spec on the page only; the backend's copy has none (D-339)
CART_MENU = "menu-catalog-grid"       # the one menu component that has the cart's Add button and stepper
LEFT_OUT = {"logoUrl", "className", "canonicalUrl", "children", "shareUrl"}
FALLBACK_PART = "cta-banner"          # what a custom part shows until the custom-part writer exists (D-240)
LIST_LENGTH = 3
_PRICE = re.compile(r"price|cost|fee|amount|total")
TIME_SLOTS = ["10:00", "11:30", "14:00", "16:30"]
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
ICONS = ["Sparkles", "Star", "Heart", "Clock", "ShieldCheck", "Award"]
# List items read as obvious placeholders, never real-looking facts (D-225): a noun from the list's name and a plain
# sample per field name. The owner's details replace them later.
NOUNS = {"services": "Service", "items": "Item", "members": "Team member", "plans": "Plan", "features": "Feature",
         "products": "Product", "projects": "Project", "images": "Photo", "steps": "Step", "stats": "Highlight",
         "rows": "Highlight", "logos": "Partner", "skills": "Skill", "experience": "Role", "education": "Course",
         "metrics": "Result", "gallery": "Photo"}
LONG = "A short description goes here. Replace it with your own words."
FIELD_SAMPLES = {
    "description": LONG, "bio": LONG, "detail": LONG, "caption": LONG, "answer": LONG, "excerpt": LONG,
    "price": "Rs. 0,000", "yearlyPrice": "Rs. 00,000", "duration": "00 min", "category": "Category",
    "badge": "New", "tag": "Tag", "value": "00+", "trend": "+0%", "role": "Role title", "company": "Company name",
    "client": "Client name", "author": "Customer name", "quote": "A short quote from a happy customer goes here.",
    "date": "January 1, 2026", "period": "2020 - 2026", "degree": "Degree name", "institution": "Institution name",
    "year": "2026", "level": "Advanced", "credentials": "Qualification", "email": "hello@example.com",
    "buttonLabel": "Learn more", "ctaText": "Learn more",
}


def _long_date(day) -> str:
    """"March 5, 2026" on every system: strftime's "%-d" (no leading zero) does not exist on Windows."""
    return f"{day:%B} {day.day}, {day:%Y}"


def _name(component_id: str) -> str:
    """The component's export name: its file name without .tsx."""
    return load_needs()[component_id]["file"].removesuffix(".tsx")


COUNTRY_CODE = site_locale.HOME.country_code      # the home market's code; a site's own comes from its locale (D-403)


def whatsapp_number(value: str, country_code: str = COUNTRY_CODE) -> str:
    """WhatsApp links need the international number, digits only: "0300 1234567" -> "923001234567" (H4, D-266).
    A number already given with "+" or the country code is kept; with no country code known, digits as typed."""
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("00"):
        return digits[2:]
    if digits.startswith("0") and country_code:
        return country_code + digits[1:]
    return digits


def _suffix(section_id: str) -> str:
    return section_id.split(".", 1)[1] if "." in section_id else section_id


def _js(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _setting(need: dict, value: Any) -> Any:
    """A setting from the plan, shaped to the input's type: the model writes "3" where the type is 2 | 3 | 4, and
    "true" where it is boolean. A value the type does not allow is dropped, so the component's default applies."""
    if value is None:
        return None
    ntype = need.get("type", "string")
    literals = re.findall(r'"([^"]*)"|(?<![\w.])(-?\d+(?:\.\d+)?)(?![\w.])', ntype) if "|" in ntype else []
    if literals:
        allowed = [s if s or not n else (float(n) if "." in n else int(n)) for s, n in literals]
        for option in allowed:
            if str(option) == str(value).strip():
                return option
        return None
    if ntype == "boolean":
        return value if isinstance(value, bool) else str(value).strip().lower() == "true"
    if ntype == "number":
        try:
            return float(value) if "." in str(value) else int(value)
        except (TypeError, ValueError):
            return None
    return value


def owner_schedule(rows: list[dict]) -> list[dict]:
    """The owner's opening hours (Monday first, D-259) as the DaySchedule[] the hours component reads."""
    given = {r["day"]: r for r in rows if isinstance(r, dict)}

    def ampm(t: str) -> str:
        h, m = (int(x) for x in t.split(":"))
        return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"
    out = []
    for i, day in enumerate(DAYS):
        r = given.get(day)
        if not r or r.get("closed"):
            out.append({"day": day, "dayIndex": i, "isClosed": True})
        else:
            late = r["closes"] < r["opens"]                    # closes after midnight, on the next day (D-278)
            out.append({"day": day, "dayIndex": i, "isClosed": False, "openTime": r["opens"], "closeTime": r["closes"],
                        "displayHours": f"{ampm(r['opens'])} - {ampm(r['closes'])}" + (" (next day)" if late else "")})
    return out


class Site:
    """Everything one compile needs, worked out once from the plan."""

    def __init__(self, plan: BuildPlan, business_type: str | None, seed: str, written: dict | None = None,
                 details: dict | None = None):
        self.plan = plan
        # the owner's business details (D-259), images already turned into /uploads/ paths; never seen by a model
        self.owner = {k: v for k, v in (details or {}).items() if v not in (None, "", [], {})}
        self.written = written or {}              # section id -> {"module", "export_name"} of a model-written part
        self.modules: dict[str, str] = {}         # export name -> import path, for parts outside components/
        self.client_parts: dict[str, str] = {}    # export name -> the model-written module its browser-only wrapper loads
        from agents.backend_generator.agent import form_specs
        from agents.backend_generator.site_lists import site_lists
        self.forms = form_specs(plan)             # section id -> its DataForm spec (D-248)
        self.lists = site_lists(plan)             # section id -> the Site data table its list shows (D-268)
        self.calls = call_views(plan)             # section id -> what the visitor-call page draws (D-326)
        self.sample = {**(plan.sample_content or {}), **self.owner}
        from agents.content_merge.form_handler import filled
        from agents.backend_generator.site_lists import owner_fields
        done, total = filled(owner_fields(plan), self.owner)      # lists kept in Site data are not asked for
        self.samples_left = not (self.owner and done == total)      # the banner stays until every required detail
        self.locale = site_locale.effective(plan.locale)            # D-403
        self.year = date.today().year
        self.business = self.sample.get("business_name") or f"Your {(business_type or 'business').title()}"
        self.texts = {(t.section_id, t.prop): t.text for t in plan.texts if t.text}
        self.cart = self._cart()
        self.specs = {s.spec_id: s for s in plan.custom_specs}
        self.pages = {p.page_id: p for p in plan.pages}
        self.sections = {c.section_id: c for c in plan.components}
        tokens = (plan.theme or {}).get("tokens") or {}
        self.light, self.dark = tokens.get("light") or {}, tokens.get("dark") or {}
        self.photos = Dealer(design.family_of(business_type), seed, self.light.get("primary", "#9a3412"))
        self.menu = sorted((p for p in plan.pages if p.in_menu and "[" not in p.route), key=lambda p: p.menu_order)
        self.target = next((p.route for key in ("booking", "order", "contact") for p in plan.pages
                            if key in p.page_id and "[" not in p.route), None) or self._form_page(plan)

    @staticmethod
    def _form_page(plan: BuildPlan) -> str | None:
        """When no page id says booking, order or contact ("reservations", "enquiry"), the main button goes to the
        first inner page that holds a form section (the planner's own rule for forms), not to the home page."""
        from agents.planning.assemble import form_sections
        forms = set(form_sections(plan))
        return next((p.route for p in plan.pages if p.route != "/" and "[" not in p.route
                     and forms & set(p.section_ids)), None)

    # ------------------------------------------------------------ texts and placeholders
    def fill(self, text: str) -> str:
        """{business_name} and other content keys replaced by their sample values; an unknown one is dropped."""
        def one(m: re.Match) -> str:
            value = self.sample.get(m.group(1))
            return value if isinstance(value, str) else (self.business if m.group(1) == "business_name" else "")
        return re.sub(r"\s{2,}", " ", re.sub(r"\{([a-z0-9_]+)\}", one, text)).strip()

    def day(self, n: int) -> date:
        """A sample date n days from the build (D-403): sample events are always ahead, sample posts just behind."""
        return date.today() + timedelta(days=n)

    def text(self, section_id: str, prop: str) -> str | None:
        value = self.texts.get((section_id, prop))
        return self.fill(value) if value else None

    # ------------------------------------------------------------ links
    def link(self, section: PlannedComponent, name: str) -> str:
        """A link nobody set: home links go home; the main call to action goes to booking or contact."""
        if "home" in name.lower() or "back" in name.lower():
            return "/"
        page = self.pages.get(section.page)
        on_page = [s for s in (page.section_ids if page else []) if any(k in s for k in ("contact", "booking"))]
        if "secondary" in name.lower():
            other = next((p.route for p in self.menu if p.route not in ("/", self.target)), None)
            if other:
                return other
        if self.target and (not page or page.route != self.target):
            return self.target
        return f"#section-{_suffix(on_page[0])}" if on_page else "/"

    def nav_links(self) -> list[dict]:
        return [{"label": p.title, "href": p.route} for p in self.menu]

    def footer_columns(self) -> list[dict]:
        pages = [self.pages[p] for p in self.plan.footer_links if p in self.pages] or self.menu
        return [{"title": "Pages", "links": [{"label": p.title, "href": p.route} for p in pages]}]

    # ------------------------------------------------------------ values shaped to their type
    def picture(self, field: str) -> str:
        return self.photos.person() if field in PERSON_FIELDS else self.photos.photo()

    def item(self, fields: list[dict], given: dict, key: str, n: int, owned: bool = False) -> dict:
        """One list item. `owned`: the row is the owner's; their values win, and optional fields they left out stay
        out instead of getting samples."""
        out: dict[str, Any] = {}
        for i, f in enumerate(fields):
            name, ftype, value = f["name"], f.get("type", "string"), given.get(f["name"])
            if "=>" in ftype:
                continue                                 # handlers inside items are left out, like top-level ones
            if ftype.startswith("{"):
                # The Needs List flattens a nested object: the fields after it are its own (actionLink: label, href).
                nested = given.get(name)
                out[name] = self.item(fields[i + 1:], nested if isinstance(nested, dict) else {}, key, n, owned)
                break
            if f.get("role") == "link" or name in ("href", "ctaHref", "link"):
                out[name] = self.target or "/"
            elif name == "id":
                out[name] = f"{key.replace('_', '-')}-{n}"
            elif owned and value not in (None, ""):
                out[name] = value
            elif owned and not f.get("required", True):
                continue
            elif f.get("no_sample") and not owned:
                continue                                 # e.g. item options: no made-up sizes on sample items (D-403)
            elif name in IMAGE_FIELDS or name in PERSON_FIELDS or f.get("kind") == "image":
                out[name] = self.picture(name)
            elif ftype == "boolean":
                out[name] = n == 1 if name.startswith("is") else bool(value)
            elif ftype == "money" or _PRICE.search(name.lower()):
                # round, rising amounts: a calculator or price list shows a working total, and under the sample
                # banner nobody takes Rs. 1,000 for a real price (D-225, D-241)
                out[name] = n * 1000 if ftype == "number" else site_locale.price(self.locale, n * 1000)
            elif ftype == "number":
                out[name] = value if isinstance(value, (int, float)) and not isinstance(value, bool) else n
            elif ftype == "number | string":
                out[name] = n
            elif ftype == "string[]":
                out[name] = [f"Sample {name} one", f"Sample {name} two"]
            elif isinstance(value, str) and value and not value.startswith("Sample "):
                out[name] = value
            else:
                out[name] = self.sample_text(name, key, n)
        return out

    def sample_text(self, field: str, key: str, n: int) -> str:
        last = key.split("_")[-1]
        noun = NOUNS.get(last) or one(last).capitalize() or "Item"     # one shared plural rule (D-342)
        if field == "iconName":
            return ICONS[(n - 1) % len(ICONS)]
        if field in ("name", "title", "label", "question") or field.endswith(("_name", "_title", "_label", "Name")):
            return f"{noun} {n}" + ("?" if field == "question" else "")
        if field in ("alt", "imageAlt"):
            return f"{noun} {n} photo"
        if field in FIELD_SAMPLES:                   # the site's own currency and this year (D-403)
            return (FIELD_SAMPLES[field].replace("Rs.", self.locale.currency).replace("2026", str(self.year))).strip()
        return f"Sample {field.replace('_', ' ').lower()} {n}"

    def items(self, need: dict, key: str) -> list[dict]:
        given, owned = self.sample.get(key), key in self.owner
        rows = given if isinstance(given, list) and given else [{}] * LIST_LENGTH
        return [self.item(need.get("item_fields") or [], r if isinstance(r, dict) else {}, key, n, owned)
                for n, r in enumerate(rows if owned else rows[:6], 1)]

    def structured(self, ntype: str, name: str, key: str) -> Any:
        """Inputs whose type has no item fields in the Needs List: shapes read from the component files."""
        if ntype == "SliderImageData":
            return {"src": self.photos.photo(), "alt": f"{name.replace('Image', '')} photo",
                    "label": "Before" if "before" in name.lower() else "After"}
        if ntype == "BlogPostAuthor":
            return {"name": "Sample Author", "title": "Writer", "avatarUrl": self.photos.person()}
        if ntype in ("SocialLinks", "SocialHandlesMap"):
            return dict(self.owner.get(key) or {})        # only the networks the owner gave (D-277)
        if ntype == "DaySchedule[]":
            if isinstance(self.owner.get(key), list):
                return owner_schedule(self.owner[key])
            return [{"day": d, "dayIndex": i, "isClosed": i == 0, **({} if i == 0 else
                     {"openTime": "09:00", "closeTime": "18:00", "displayHours": "9:00 AM - 6:00 PM"})}
                    for i, d in enumerate(DAYS)]
        if ntype == "BlogPostItem[]":
            return [{"id": f"post-{n}", "title": f"Sample post {n}", "date": self.day(-n).isoformat(),
                     "excerpt": "A short sample summary of this post.", "category": "News",
                     "imageUrl": self.photos.photo(1200), "href": f"/blog/sample-post-{n}", "readTime": "3 min read",
                     "author": {"name": "Sample Author", "avatarUrl": self.photos.person()}} for n in range(1, 4)]
        if ntype == "EventItem[]":
            return [{"id": f"event-{n}", "title": f"Sample event {n}", "date": _long_date(self.day(n * 7)),
                     "month": self.day(n * 7).strftime("%b").upper(), "day": str(self.day(n * 7).day),
                     "time": "6:00 PM - 8:00 PM", "location": "Sample venue",
                     "description": "A short sample description of this event.", "category": "Event",
                     "isoDate": self.day(n * 7).isoformat()} for n in range(1, 4)]
        if ntype == "Record<string, string[]>":
            return {self.day(n).isoformat(): list(TIME_SLOTS) for n in range(1, 6)}
        if ntype == "{ src: string; alt?: string }[]":
            return [{"src": self.photos.photo(), "alt": f"Photo {n}"} for n in range(1, 5)]
        if ntype == "{ label: string; value: string }[]":
            return [{"label": f"Sample detail {n}", "value": f"Sample value {n}"} for n in range(1, 4)]
        return None

    def content(self, need: dict, key: str) -> Any:
        ntype, name = need.get("type", "string"), need["name"]
        if key in self.plan.left_out_details:
            return None                                  # the business has none (no phone): the section leaves it out
        if (need["kind"] == "image" or name in IMAGE_FIELDS) and isinstance(self.owner.get(key), str):
            return self.owner[key]                       # the owner's picture, already a /uploads/ path
        if need["kind"] == "image" or name in IMAGE_FIELDS:
            return self.structured(ntype, name, key) if ntype == "SliderImageData" else self.photos.photo()
        if need.get("item_fields"):
            return self.items(need, key)
        shaped = self.structured(ntype, name, key)
        if shaped is not None:
            return shaped
        value = self.sample.get(key)
        if ntype == "string[]":
            return value if isinstance(value, list) and all(isinstance(v, str) for v in value) else \
                [f"Sample {name} one", f"Sample {name} two", f"Sample {name} three"]
        if ntype == "number":
            return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 1
        if ntype == "boolean":
            return bool(value)
        if name == "mapEmbedUrl":
            return f"https://www.google.com/maps?q={site_locale.map_place(self.locale).replace(' ', '+')}&output=embed"
        if isinstance(value, str) and value:
            return self.fill(value)
        return f"Sample {name}" if need.get("required") else None

    def live(self, need: dict, key: str) -> Any:
        ntype, name = need.get("type", "string"), need["name"]
        if name == "timeSlots":
            return list(TIME_SLOTS)
        shaped = self.structured(ntype, name, key)
        if shaped is not None:
            return shaped
        if need.get("item_fields"):
            return self.items(need, key)
        if name in IMAGE_FIELDS:
            return self.photos.photo()
        if ntype == "string[]":
            return ["Sample", "Tag"]
        return {"date": _long_date(self.day(-1)), "readTime": "3 min read", "category": "News",
                "content": "This is sample text for the post. The owner's own words replace it later.",
                }.get(name, f"Sample {name}")

    # ------------------------------------------------------------ one section
    def props(self, section: PlannedComponent) -> dict:
        out: dict[str, Any] = {}
        keys = {need["name"]: key for need, key in section_keys(section, self.specs)}
        for need in needs_of(section, self.specs):
            name, kind = need["name"], need["kind"]
            owner_logo = name == "logoUrl" and isinstance(self.owner.get(keys.get(name, name)), str)   # D-260
            if (name in LEFT_OUT and not owner_logo) or (kind == "code" and name != "copyright"):
                continue
            if kind == "copy":
                value = self.text(section.section_id, name)
                if value is None and need.get("required"):
                    value = self.business if name in ("title", "headline") else None
            elif kind == "setting":
                value = _setting(need, section.settings.get(name))
                if value is None and name == "links":
                    value = self.nav_links()
                elif value is None and name == "columns" and section.component_id == "footer":
                    value = self.footer_columns()
                elif value is None and name == "breadcrumbs" and section.page in self.pages:
                    page = self.pages[section.page]
                    value = [{"label": "Home", "href": "/"}, {"label": page.title, "isCurrent": True}] \
                        if page.route != "/" else None
                elif value is None and need.get("role") == "link":
                    value = self.link(section, name)
            elif kind == "live":       # D-482: a custom part loads its own tables (spec.reads); no "Sample" stand-in
                value = None if section.custom else self.live(need, keys.get(name, name))
            elif kind == "code":
                value = f"© {self.year} {self.business}. All rights reserved."
            else:
                value = self.content(need, keys.get(name, name))
                if keys.get(name, name) == "whatsapp" and isinstance(value, str):
                    value = whatsapp_number(value, self.locale.country_code)
            if value is not None:
                out[name] = value
        if section.component_id == "footer":
            out["variant"] = self.plan.direction.footer_variant
            if isinstance(self.owner.get("social_handles"), dict) and self.owner["social_handles"]:
                out["socials"] = dict(self.owner["social_handles"])      # no icons for networks nobody gave (D-277)
        if section.component_id in ("navbar", "footer", "seo-head", "location-map"):
            out.setdefault("brandName" if section.component_id != "location-map" else "businessName", self.business)
        return out

    def fallback(self, section: PlannedComponent) -> tuple[str, dict]:
        """A custom part, until the custom-part writer exists: a plain call-to-action section with its name and
        purpose (D-240)."""
        spec = self.specs.get(section.custom_spec_id or "")
        headline = self.text(section.section_id, "title") or (spec.name if spec else "Coming soon")
        return _name(FALLBACK_PART), {"headline": headline, "subheadline": spec.purpose if spec else "",
                                      "primaryCtaText": "Get in touch", "primaryCtaLink": self.target or "/",
                                      "variant": "panel"}

    def _cart(self) -> dict | None:
        """The order cart (D-283): a site with an order form AND a menu list in Site data lets visitors add items
        while they browse. {"key": its localStorage key, "order": the order page, "menu": the menu page}."""
        def page_of(section_id: str) -> str | None:
            return next((p.route for p in self.plan.pages if section_id in p.section_ids), None)
        order = next((sid for sid, spec in self.forms.items() if spec.get("items")), None)
        menu = next((c.section_id for c in self.plan.components
                     if c.section_id in self.lists and c.component_id == CART_MENU), None)
        if not (order and menu and page_of(order) and page_of(menu)):
            return None
        slug = re.sub(r"[^a-z0-9]+", "-", self.business.lower()).strip("-")
        return {"key": f"forge-cart-{slug}", "order": page_of(order), "menu": page_of(menu), "menu_section": menu}

    def render(self, section: PlannedComponent) -> tuple[str, str]:
        """(component name, JSX line) for one section. A model-written part (custom part or showcase section) gets
        the same props the compiler builds for it; without one, a custom part shows its fallback (D-228, D-230)."""
        part = self.written.get(section.section_id)
        if section.section_id in self.calls:          # a visitor call (track, cancel, list): drawn by code from its recipe
            return "RecipePage", f"<RecipePage {{...{_js(self.calls[section.section_id])}}} />"
        own = part and section.custom and self.specs.get(section.custom_spec_id or "") is not None \
            and self.specs[section.custom_spec_id].own_form   # a part with its own form keeps it (D-403)
        if section.section_id in self.forms and not own:   # a form on a recipe table: the code-built form (D-248)
            spec = self.forms[section.section_id]
            if self.cart and spec.get("items"):
                spec = {**spec, PAGE_ONLY_SPEC_KEYS[0]: {"key": self.cart["key"], "menuHref": self.cart["menu"]}}
            return "DataForm", f"<DataForm {{...{_js({'spec': spec})}}} />"
        if part:
            name, props = part["export_name"], self.props(section)
            self.modules[name] = client_module(name)          # D-401: the page imports the browser-only wrapper,
            self.client_parts[name] = part["module"]          # never the model's file itself
            if part.get("variant") and section.customise:       # a patched copy takes the extra props too (D-284)
                for p in section.customise.extra_props:         # the owner's own answer first (D-287), else the plan's sample
                    given = self.owner.get(snake(p.name))
                    if p.type == "string[]" and isinstance(given, str):
                        given = [x.strip() for x in given.split(",") if x.strip()]
                    elif p.type == "number" and isinstance(given, str):
                        given = float(given) if re.fullmatch(r"-?\d+(\.\d+)?", given.strip()) else None
                    elif p.type == "boolean" and isinstance(given, str):
                        given = given.strip().lower() in ("true", "yes", "1")
                    value = given if given not in (None, "", []) else p.sample
                    if value is not None:
                        props[p.name] = value
        elif section.custom or not section.component_id:
            name, props = self.fallback(section)
        else:
            name, props = _name(section.component_id), self.props(section)
        if section.section_id in self.lists and not (part and not part.get("variant")):   # a variant keeps the live rows and cart
            return name, self._listed(section, name, props)
        return name, f"<{name} {{...{_js(props)}}} />"

    def sample_slugs(self, prefix: str) -> list[str]:
        """The last part of every sample link under `prefix` ("/blog/") in the site's props, in order."""
        found: list[str] = []
        for c in self.plan.components:
            if c.component_id and not c.custom:
                for href in re.findall(r'"href":\s*"(' + re.escape(prefix) + r'[^"/]+)"', json.dumps(self.props(c))):
                    slug = href[len(prefix):]
                    if slug not in found:
                        found.append(slug)
        return found

    def item_pages(self) -> dict[str, dict]:
        """Per-item pages (SL-08, D-402): Site data table -> {"route", "column", "fields"} for every table a section
        lists whose rows have a name or title. One page per row at /<table>/<slug of the name>, read on every visit."""
        taken = {p.route for p in self.plan.pages}
        out = {}
        for table in dict.fromkeys(self.lists.values()):
            entity = next((e for e in self.plan.data_entities if e.name == table and e.role == "catalogue"), None)
            names = {f.name for f in entity.fields} if entity else set()
            column = next((n for n in ("name", "title") if n in names), None)
            base = "/" + re.sub(r"[^a-z0-9]+", "-", table.lower()).strip("-")
            if not column or any(r.startswith(base + "/") for r in taken):
                continue                         # a page of the same name is fine: its rows sit under it
            back = next((p.route for p in self.plan.pages if "[" not in p.route and any(
                self.lists.get(sid) == table for sid in p.section_ids)), "/")
            fields = [(f.name, f.label or f.name.replace("_", " ").capitalize(), f.type) for f in entity.fields
                      if f.name != column and not f.personal and not f.hides_row and f.type != "reference"]
            out[table] = {"route": base, "column": column, "fields": fields, "back": back}
        return out

    def _listed(self, section: PlannedComponent, name: str, props: dict) -> str:
        """A section whose list is the owner's Site data table, read when the page opens; its samples stay for
        when FORGE cannot be reached (D-268). `rows_<table>` is read once at the top of the page."""
        from agents.backend_generator.site_lists import column_map, list_input
        table, columns = self.lists[section.section_id], column_map(self.plan, section.section_id)
        rows, listed = f"rows_{table}", list_input(self.plan, section.section_id)
        if self.cart and section.section_id == self.cart["menu_section"]:
            props["cartKey"] = self.cart["key"]
        samples = props.pop(listed, [])
        page = self.item_pages().get(table) if any(isinstance(i, dict) and "href" in i for i in samples) else None
        link = f", {_js({'base': page['route'] + '/', 'column': page['column']})}" if page else ""
        extra = f" {listed}={{asItems({rows}, {_js(columns)}, {_js(samples)}{link})}}"
        if "category" in columns and "categories" in props:
            extra += f" categories={{asCategories({rows}, {_js(columns['category'][0])}, {_js(props.pop('categories'))})}}"
        return f"<{name} {{...{_js(props)}}}{extra} />"


# ---------------------------------------------------------------- model-written parts load in the browser only (D-401)
CLIENT_FOLDER = "components/forge-client"


def client_module(export_name: str) -> str:
    return f"@/{CLIENT_FOLDER}/{export_name}"


def client_wrapper(export_name: str, module: str) -> str:
    """A code-made file that loads a model-written part with `ssr: false`: `next build` bundles the part, but neither
    the build nor the dev server runs it; only the visitor's browser does. Same name and props as the part."""
    return (f'"use client"\n\n// Made by FORGE (D-401): the model-written part runs only in the visitor\'s browser.\n'
            f'import dynamic from "next/dynamic"\n\n'
            f'export const {export_name} = dynamic(() => import("{module}").then((m) => m.{export_name}), {{\n'
            f'  ssr: false,\n'
            f'  loading: () => (\n'
            f'    <div className="mx-auto max-w-6xl px-6 py-16" aria-busy="true">\n'
            f'      <div className="h-40 animate-pulse rounded-lg bg-muted" />\n'
            f'    </div>\n'
            f'  ),\n'
            f'}})\n')


# ---------------------------------------------------------------- files
def _imports(names: list[str], modules: dict[str, str] | None = None) -> str:
    return "\n".join(f'import {{ {n} }} from "{(modules or {}).get(n, f"@/components/{n}")}"'
                     for n in sorted(set(names)))


def _wrap(section_id: str, jsx: str) -> str:
    body = "\n".join("      " + line for line in jsx.splitlines())
    return f'    <div id="section-{_suffix(section_id)}" className="scroll-mt-20">\n{body}\n    </div>'


def _page(site: Site, page) -> str:
    rendered = [(sid, *site.render(site.sections[sid])) for sid in page.section_ids if sid in site.sections
                and site.sections[sid].component_id != fixed.SEO[1]]
    title = site.text(f"{page.page_id}.{fixed.SEO[0]}", "title") or f"{page.title} · {site.business}"
    description = site.text(f"{page.page_id}.{fixed.SEO[0]}", "description") or ""
    dynamic = "[" in page.route
    head = 'import type { Metadata } from "next"\n' + _imports([n for _, n, _ in rendered], site.modules)
    meta = f"export const metadata: Metadata = {_js({'title': {'absolute': title}, 'description': description})}"
    body = "\n".join(_wrap(sid, jsx) for sid, _, jsx in rendered)
    reads = sorted(set(re.findall(r"=\{asItems\(rows_(\w+)", body)))
    if reads and not dynamic:                     # the owner's lists, read on every visit (D-268)
        head += '\nimport { asCategories, asItems, siteRows } from "@/lib/site-lists"'
        meta += '\n\nexport const dynamic = "force-dynamic"'
        loads = "".join(f'  const rows_{t} = await siteRows("{t}")\n' for t in reads)
        return (f"{head}\n\n{meta}\n\nexport default async function Page() {{\n{loads}  return (\n    <>\n{body}\n"
                f"    </>\n  )\n}}\n")
    if dynamic:                                   # a library detail page (a blog post): one per sample link (D-402)
        param = re.search(r"\[(\w+)\]", page.route).group(1)
        slugs = site.sample_slugs(page.route.split("[", 1)[0]) or ["sample"]
        return (f"{head}\n\n{meta}\n\nexport function generateStaticParams() {{\n  return {_js(slugs)}.map((s) => "
                f"({{ {param}: s }}))\n}}\n\nexport default function Page() {{\n  return (\n"
                f"    <>\n{body}\n    </>\n  )\n}}\n")
    return f"{head}\n\n{meta}\n\nexport default function Page() {{\n  return (\n    <>\n{body}\n    </>\n  )\n}}\n"


def _item_page(table: str, page: dict) -> str:
    """One row of an owner's list on its own page (SL-08, D-402): found by the slug of its name, read on every visit;
    a name that matches no row is the site's 404 page."""
    fields = _js(page["fields"])
    return ('import type { Metadata } from "next"\nimport Link from "next/link"\nimport { notFound } from "next/navigation"\n'
            'import { findRow, shownValue, siteRows } from "@/lib/site-lists"\n\nexport const dynamic = "force-dynamic"\n\n'
            f'const FIELDS: [string, string, string][] = {fields}\n\n'
            'type Props = { params: Promise<{ slug: string }> }\n\n'
            'export async function generateMetadata({ params }: Props): Promise<Metadata> {\n'
            '  const { slug } = await params\n'
            f'  const row = findRow(await siteRows("{table}"), "{page["column"]}", slug)\n'
            f'  return {{ title: row ? String(row["{page["column"]}"]) : "Not found" }}\n}}\n\n'
            'export default async function Page({ params }: Props) {\n'
            '  const { slug } = await params\n'
            f'  const row = findRow(await siteRows("{table}"), "{page["column"]}", slug)\n'
            '  if (!row) notFound()\n'
            '  const photo = FIELDS.find(([name, , type]) => type === "image" && row[name])\n'
            '  return (\n'
            '    <main className="mx-auto max-w-3xl px-6 py-16">\n'
            f'      <Link href="{page["back"]}" className="text-sm text-muted-foreground hover:text-foreground">Back</Link>\n'
            f'      <h1 className="mt-4 text-3xl font-semibold text-foreground">{{String(row["{page["column"]}"])}}</h1>\n'
            '      {photo ? (\n'
            '        // eslint-disable-next-line @next/next/no-img-element\n'
            '        <img src={String(row[photo[0]])} alt="" className="mt-6 w-full rounded-lg object-cover" />\n'
            '      ) : null}\n'
            '      <dl className="mt-8 grid gap-4">\n'
            '        {FIELDS.filter(([name, , type]) => type !== "image" && shownValue(row[name], type)).map(([name, label, type]) => (\n'
            '          <div key={name} className="border-b border-border pb-3">\n'
            '            <dt className="text-sm text-muted-foreground">{label}</dt>\n'
            '            <dd className="mt-1 text-foreground">{shownValue(row[name], type)}</dd>\n'
            '          </div>\n'
            '        ))}\n'
            '      </dl>\n'
            '    </main>\n'
            '  )\n}\n')


def _page_path(route: str) -> str:
    clean = route.strip("/")
    return "app/page.tsx" if not clean else f"app/{clean}/page.tsx"


def _layout(site: Site) -> str:
    d, theme = site.plan.direction, site.plan.theme or {}
    wide = [c for c in site.plan.components if c.page == "all" and c.component_id not in (None, "not-found-page")]
    top = [c for c in wide if c.component_id == "navbar"]
    rest = [c for c in wide if c.component_id != "navbar"]
    rendered_top = [site.render(c) for c in top]
    rendered_rest = [site.render(c) for c in sorted(rest, key=lambda c: c.component_id != "footer")]
    fonts = theme.get("fonts") or {}
    families = sorted({fonts.get("heading") or DEFAULT_FONT, fonts.get("body") or DEFAULT_FONT})
    font_url = "https://fonts.googleapis.com/css2?" + "&".join(
        f"family={f.replace(' ', '+')}:wght@400;500;600;700" for f in families) + "&display=swap"
    banner = ('        <p role="note" className="bg-muted px-4 py-1.5 text-center text-xs text-muted-foreground">\n'
              "          Sample content: your own details, photos and prices replace it before the site goes live.\n"
              "        </p>\n") if site.samples_left else ""        # gone once the owner's details are all in (D-260)
    home_title = site.text(f"home.{fixed.SEO[0]}", "title") or site.business
    meta = {"title": {"default": home_title, "template": f"%s · {site.business}"},
            "description": site.text(f"home.{fixed.SEO[0]}", "description") or ""}
    logo, share = site.owner.get("logo"), site.owner.get("share_image")
    if isinstance(logo, str) and logo.endswith("-1600.webp"):      # the owner's logo in Storage has icons (D-270)
        base = logo.removesuffix("-1600.webp")
        meta["icons"] = {"icon": f"{base}-icon-32.png", "apple": f"{base}-icon-180.png"}
    if isinstance(share, str) and share.startswith("https://"):     # the card a shared link shows (D-270)
        meta["openGraph"] = {"title": home_title, "description": meta["description"], "siteName": site.business,
                             "images": [{"url": share, "width": 1200, "height": 630}]}
    dark = ' className="dark"' if theme.get("default_mode") == "dark" else ""
    cart_import = cart_panel = ""
    if site.cart:                                        # the visitor's running order (D-283)
        cart_import = '\nimport { CartPanel } from "@/components/CartPanel"'
        cart_panel = f'\n        <CartPanel cartKey={{{_js(site.cart["key"])}}} orderHref={{{_js(site.cart["order"])}}} />'
    attrs = (f'data-density="{d.density}" data-corners="{d.corners}" data-type="{d.type_scale}" '
             f'data-surfaces="{d.surfaces}" data-rhythm="{d.rhythm}" data-images="{d.images}" '
             f'data-headings="{d.headings}"')
    indent = lambda jsx: "\n".join("        " + line for line in jsx.splitlines())
    return f'''import type {{ Metadata }} from "next"
import "./globals.css"
{_imports([n for n, _ in rendered_top + rendered_rest], site.modules)}{cart_import}

// Written by FORGE's frontend agent (D-240) from the approved plan: theme, design direction and site-wide parts.
export const metadata: Metadata = {_js(meta)}

export default function RootLayout({{ children }}: Readonly<{{ children: React.ReactNode }}>) {{
  return (
    <html lang="{site.locale.language}"{dark}>
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link rel="stylesheet" href="{font_url}" />
      </head>
      <body className="min-h-screen antialiased" {attrs}>
{banner}{chr(10).join(indent(jsx) for _, jsx in rendered_top)}
        <main>{{children}}</main>
{chr(10).join(indent(jsx) for _, jsx in rendered_rest)}{cart_panel}
      </body>
    </html>
  )
}}
'''


def _globals(site: Site, template_css: str) -> str:
    theme = site.plan.theme or {}
    fonts = theme.get("fonts") or {}
    radius = theme.get("radius") or DEFAULT_RADIUS
    block = lambda sel, tokens, extra="": (f"{sel} {{\n{extra}" + "".join(f"  --{k}: {v};\n" for k, v in tokens.items())
                                          + "}\n")
    root = block(":root", site.light, f"  --radius: {radius};\n") if site.light else None
    css = re.sub(r":root\s*\{[^}]*\}\n?", root, template_css, count=1) if root else template_css
    heading, body = fonts.get("heading") or DEFAULT_FONT, fonts.get("body") or DEFAULT_FONT
    css += ("\n/* Written by FORGE's frontend agent (D-240): the theme's dark colours and fonts. */\n"
            + (block(".dark", site.dark) if site.dark else "")
            + f'@layer base {{\n  body {{ font-family: "{body}", ui-sans-serif, system-ui, sans-serif; }}\n'
            f'  h1, h2, h3, h4 {{ font-family: "{heading}", ui-sans-serif, system-ui, sans-serif; }}\n}}\n')
    return css


def _not_found(site: Site) -> str:
    part = next((c for c in site.plan.components if c.component_id == "not-found-page"), None)
    props = site.props(part) if part else {"title": "Page not found", "homeHref": "/"}
    return (f'import {{ NotFoundPage }} from "@/components/NotFoundPage"\n\nexport default function NotFound() {{\n'
            f"  return <NotFoundPage {{...{_js(props)}}} />\n}}\n")


def _sitemap(site: Site) -> str:
    routes = [p.route for p in site.plan.pages if "[" not in p.route]
    return ('import type { MetadataRoute } from "next"\n\nconst base = process.env.NEXT_PUBLIC_SITE_URL ?? '
            '"https://example.com"\n\nexport default function sitemap(): MetadataRoute.Sitemap {\n  return '
            f"{_js(routes)}.map((route) => ({{ url: `${{base}}${{route}}` }}))\n}}\n")


ROBOTS = ('import type { MetadataRoute } from "next"\n\nconst base = process.env.NEXT_PUBLIC_SITE_URL ?? '
          '"https://example.com"\n\nexport default function robots(): MetadataRoute.Robots {\n'
          '  return { rules: { userAgent: "*", allow: "/" }, sitemap: `${base}/sitemap.xml` }\n}\n')


def call_views(plan: BuildPlan) -> dict[str, dict]:
    """Section id -> the props RecipePage draws: the call's name, the owner's title and line, and its labelled form."""
    if not plan.visitor_calls:
        return {}
    from agents.database_generator import recipes
    from agents.database_generator.compile import compile_schema
    tables = compile_schema(plan.data_entities, "check_calls").schema_json["tables"]
    return {f"{c.call_id}.call": {"call": c.call_id, "title": c.title, "intro": c.intro, **recipes.view(c.recipe, tables)}
            for c in plan.visitor_calls}


def compile_site(plan: BuildPlan, business_type: str | None = None, seed: str = "",
                 written: dict | None = None, details: dict | None = None) -> dict[str, str]:
    """The site's own files, by path. Overlaid on site_template/ and the catalogue by the build worker. `written`
    = the model-written parts that passed the gate (section id -> {"module", "export_name"}); their own files are
    added by the caller."""
    from agents.build_worker import TEMPLATE
    site = Site(plan, business_type, seed or business_type or "site", written, details)
    files = {_page_path(p.route): _page(site, p) for p in plan.pages}
    files["app/layout.tsx"] = _layout(site)
    files["app/globals.css"] = _globals(site, (TEMPLATE / "app" / "globals.css").read_text(encoding="utf-8"))
    files["app/not-found.tsx"] = _not_found(site)
    files["app/sitemap.ts"] = _sitemap(site)
    files["app/robots.ts"] = ROBOTS
    files["lib/locale.ts"] = ("// Written by FORGE from the plan's locale (D-403).\nexport const locale = "
                              + _js({"currency": site.locale.currency, "numberFormat": site_locale.number_format(site.locale),
                                     "timeZone": site.locale.time_zone, "language": site.locale.language}) + "\n")
    for table, page in site.item_pages().items():        # one page per row of an owner's list (SL-08, D-402)
        files[f"app{page['route']}/[slug]/page.tsx"] = _item_page(table, page)
    if site.forms:                                       # what each form may send, checked by the site's routes (D-248)
        from agents.backend_generator.agent import schemas_ts
        files["lib/schemas.ts"] = schemas_ts(site.forms)
    if plan.data_entities:                               # the calls the site may make; without it the preview keeps
        from agents.backend_generator.agent import routes_json   # the template's empty list and refuses every
        files["lib/routes.json"] = routes_json(plan)              # visitor call (D-334)
    files["content/site.json"] = _js({"business_name": site.business, "sample_content": site.samples_left,
                                      "menu": site.nav_links(), "direction_preset": plan.direction_preset}) + "\n"
    for name, module in site.client_parts.items():      # D-401
        files[f"{CLIENT_FOLDER}/{name}.tsx"] = client_wrapper(name, module)
    return dict(sorted(files.items()))


def input_summary(plan: BuildPlan, business_type: str | None = None) -> dict:
    """What the frontend agent receives, for the studio's "what the frontend agent received" panel."""
    by_id = {c.section_id: c for c in plan.components}
    theme = plan.theme or {}
    return {
        "business_type": business_type,
        "pages": [{"title": p.title, "route": p.route, "sections": [
            {"section": s, "component": by_id[s].component_id or "custom part",
             "variant": by_id[s].settings.get("variant")} for s in p.section_ids if s in by_id
            and by_id[s].component_id != fixed.SEO[1]]} for p in plan.pages],
        "site_wide": [c.component_id for c in plan.components if c.page == "all"],
        "direction": {"preset": plan.direction_preset, **plan.direction.model_dump(exclude={"chosen"})},
        "theme": {"fonts": theme.get("fonts"), "primary": ((theme.get("tokens") or {}).get("light") or {}).get("primary"),
                  "mode": theme.get("default_mode", "light")},
        "texts": len(plan.texts), "content_fields": len(plan.content_schema),
    }
