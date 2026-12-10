# D:\FYP\FORGE-1\agents\backend_generator\site_lists.py
"""
Lists the owner keeps in Site data, shown by the site's pages (H3, D-268). A section that lists things for sale (a
menu, a product grid, a price list) shows the site's catalogue table, read when the page opens, so the owner keeps
one list in one place. The business details form then stops asking for that list, and for the inputs of sections
that are now the code-built order or booking form. All by code, from the plan; the stored plan is not changed.
"""
from agents.planning.content_schema import load_needs, needs_of, section_keys
from agents.state import BuildPlan, ContentField, DataEntity

import json
from pathlib import Path

# Item input -> the catalogue columns it can show, in order of preference (components/list_columns.json, D-403).
COLUMN_FOR = {k: tuple(v) for k, v in json.loads(
    (Path(__file__).resolve().parents[2] / "components" / "list_columns.json").read_text(encoding="utf-8"))["columns"].items()}


def review_need(component_id: str | None) -> dict | None:
    """The list input of a library component that can show visitor reviews: component_needs.json marks it with
    `shows_reviews` (item input -> review column). The catalogue decides, not a list of component ids here."""
    entry = load_needs().get(component_id or "")
    return next((n for n in (entry["needs"] if entry else []) if n.get("shows_reviews")), None)


def shows_reviews(component_id: str | None) -> bool:
    return review_need(component_id) is not None


def reviews_table(plan: BuildPlan) -> DataEntity | None:
    """The record type of visitor reviews the owner shows (a submission table with a public status)."""
    return next((e for e in plan.data_entities if e.role == "submission" and e.public_status and e.public_columns), None)


def _shows(e: DataEntity) -> bool:
    """A list the owner keeps that a section can show: a catalogue table whose rows have a name or title (D-403: a
    price is no longer needed, so flats, courses or team members show live too)."""
    return e.role == "catalogue" and bool({f.name for f in e.fields} & {"name", "title"})


def _sells(e: DataEntity) -> bool:
    return _shows(e) and any(f.type == "money" for f in e.fields)


def _items_need(section, specs) -> dict | None:
    """The section's list of things for sale: the list input whose content keys include "items"."""
    return next((n for n in needs_of(section, specs) if n["kind"] == "list" and ("items" in (n.get("content_keys") or [])
                 or (shows_reviews(section.component_id) and n["name"] == review_need(section.component_id)["name"]))), None)


def site_lists(plan: BuildPlan) -> dict[str, str]:
    """Section id -> the catalogue table its list shows. The table serving the section's feature wins; otherwise the
    site's only table of things for sale, or its only list."""
    from agents.planning.assemble import form_sections
    specs = {s.spec_id: s for s in plan.custom_specs}
    tables = [e for e in plan.data_entities if _shows(e)]
    selling = [e for e in tables if _sells(e)]
    forms = set(form_sections(plan))                     # forms draw the code-built form, not a list
    out = {}
    shown = reviews_table(plan)
    for c in plan.components:
        if shown and shows_reviews(c.component_id) and not c.custom and c.section_id not in forms and _items_need(c, specs):
            out[c.section_id] = shown.name       # approved reviews; the typed list stays as the fallback
            continue
        if not tables or c.section_id in forms or shows_reviews(c.component_id) or not _items_need(c, specs):
            continue
        table = next((e for e in tables if c.feature_id in e.feature_ids),         # the table serving its feature,
                     selling[0] if len(selling) == 1 else tables[0] if len(tables) == 1 else None)   # else the only one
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
    need = _items_need(section, specs) or {}
    reviews = {k: (v,) for k, v in (need.get("shows_reviews") or {}).items()}   # review column per item input
    out = {}
    for f in need.get("item_fields") or []:
        column = next((c for c in (reviews.get(f["name"], ()) if table.public_status else COLUMN_FOR.get(f["name"], ()))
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
