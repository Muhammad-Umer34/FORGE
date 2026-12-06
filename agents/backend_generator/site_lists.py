# D:\FYP\FORGE-1\agents\backend_generator\site_lists.py
"""
Lists the owner keeps in Site data, shown by the site's pages (H3, D-268). A section that lists things for sale (a
menu, a product grid, a price list) shows the site's catalogue table, read when the page opens, so the owner keeps
one list in one place. The business details form then stops asking for that list, and for the inputs of sections
that are now the code-built order or booking form. All by code, from the plan; the stored plan is not changed.
"""
from agents.planning.content_schema import needs_of, section_keys
from agents.state import BuildPlan, ContentField, DataEntity

# Item input -> the catalogue columns it can show, in order of preference.
COLUMN_FOR = {"name": ("name", "title"), "title": ("name", "title"), "price": ("price",),
              "description": ("description",), "category": ("category",), "imageUrl": ("photo", "image"),
              "image": ("photo", "image"), "id": ("id",)}


# Review column -> the Testimonials item input it shows (the reviewer's role is not asked for, so it stays empty).
REVIEW_COLUMN_FOR = {"quote": ("comment",), "author": ("name",), "rating": ("rating",)}
REVIEW_SECTIONS = ("testimonials",)          # shortcut: only Testimonials shows reviews today; add a component id here to show them elsewhere


def reviews_table(plan: BuildPlan) -> DataEntity | None:
    """The record type of visitor reviews the owner shows (a submission table with a public status)."""
    return next((e for e in plan.data_entities if e.role == "submission" and e.public_status and e.public_columns), None)


def _sells(e: DataEntity) -> bool:
    names = {f.name for f in e.fields}
    return e.role == "catalogue" and bool(names & {"name", "title"}) and any(f.type == "money" for f in e.fields)


def _items_need(section, specs) -> dict | None:
    """The section's list of things for sale: the list input whose content keys include "items"."""
    return next((n for n in needs_of(section, specs) if n["kind"] == "list" and ("items" in (n.get("content_keys") or [])
                 or (section.component_id in REVIEW_SECTIONS and n["name"] == "items"))), None)


def site_lists(plan: BuildPlan) -> dict[str, str]:
    """Section id -> the catalogue table its list shows. The table serving the section's feature wins; otherwise the
    site's only table of things for sale."""
    from agents.planning.assemble import form_sections
    specs = {s.spec_id: s for s in plan.custom_specs}
    tables = [e for e in plan.data_entities if _sells(e)]
    forms = set(form_sections(plan))                     # forms draw the code-built form, not a list
    out = {}
    shown = reviews_table(plan)
    for c in plan.components:
        if shown and c.component_id in REVIEW_SECTIONS and not c.custom and c.section_id not in forms                 and _items_need(c, specs):
            out[c.section_id] = shown.name       # approved reviews; the typed list stays as the fallback
            continue
        if not tables or c.section_id in forms or c.component_id in REVIEW_SECTIONS or not _items_need(c, specs):
            continue
        table = next((e for e in tables if c.feature_id in e.feature_ids), tables[0] if len(tables) == 1 else None)
        if table:
            out[c.section_id] = table.name
    return out


def list_input(plan: BuildPlan, section_id: str) -> str:
    """The name of the section's input that takes the list ("items", "services")."""
    specs = {s.spec_id: s for s in plan.custom_specs}
    return _items_need(next(c for c in plan.components if c.section_id == section_id), specs)["name"]


def column_map(plan: BuildPlan, section_id: str) -> dict[str, list[str]]:
    """Item input -> [column, column type] for one linked section; inputs with no column are left out."""
    specs = {s.spec_id: s for s in plan.custom_specs}
    section = next(c for c in plan.components if c.section_id == section_id)
    table = next(e for e in plan.data_entities if e.name == site_lists(plan)[section_id])
    types = {f.name: f.type for f in table.fields} | {"id": "id"}
    out = {}
    for f in (_items_need(section, specs) or {}).get("item_fields") or []:
        column = next((c for c in (REVIEW_COLUMN_FOR if table.public_status else COLUMN_FOR).get(f["name"], ())
                       if c in types), None)
        if column:
            out[f["name"]] = [column, types[column]]
    return out


def owner_fields(plan: BuildPlan) -> list[ContentField]:
    """The business details the owner is asked for: the plan's content schema without what Site data supplies."""
    from agents.backend_generator.agent import form_specs
    specs = {s.spec_id: s for s in plan.custom_specs}
    forms, lists = set(form_specs(plan)), site_lists(plan)
    from_data: dict[str, set[str]] = {}                  # section id -> its keys that Site data supplies
    for c in plan.components:
        if c.section_id in lists and lists[c.section_id] != getattr(reviews_table(plan), "name", None):
            listed = _items_need(c, specs)["name"]
            from_data[c.section_id] = {k for n, k in section_keys(c, specs)
                                       if n["kind"] == "list" and n["name"] in (listed, "categories")}
    def supplied(f: ContentField) -> bool:
        return bool(f.needed_by) and all(s in forms or f.key in from_data.get(s, ()) for s in f.needed_by)
    return [f for f in plan.content_schema if not supplied(f)]
