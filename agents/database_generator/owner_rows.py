"""The owner's own words become real rows (friend test, Day 2, D-299).

A salon owner who typed "haircut Rs 1500, 45 minutes", "beauticians Sana, Hina and Rabia" and "open 11am to 8pm, closed
on Mondays" should find those in Site data, not "Service 1" and an empty list. The facts come from the business profile
(already checked against the request's words); this module only places them in the tables the plan made, by the recipe
each table came from. Code only, no model. The rows are the owner's, not samples (is_sample stays false).
"""
import logging

from agents.clarification.profile import DAY_NAMES
from agents.fallback_log import fallback_decided
from agents.state import BuildPlan

logger = logging.getLogger("forge.owner_rows")



def stated_hours(plan: dict) -> list[dict]:
    """The week the owner described in their request, in the details form's shape; [] when they gave none."""
    week = {}
    for f in plan.get("profile") or []:
        day, _, span = str(f.get("value", "")).partition("=")
        if f.get("key") == "open_hours" and f.get("sure") and day in DAY_NAMES:
            opens, _, closes = span.partition("-")
            week[day] = {"day": day, "closed": True} if span == "closed" else {"day": day, "opens": opens, "closes": closes}
    return [week[d] for d in DAY_NAMES if d in week]


def _pairs(plan: BuildPlan, key: str) -> dict[str, str]:
    """"Haircut=1500" facts -> {"haircut": "1500"}; a name seen twice keeps the first."""
    out: dict[str, str] = {}
    for f in plan.profile:
        name, _, value = f.value.partition("=")
        if f.key == key and f.sure and value:
            out.setdefault(name.strip().lower(), value)
    return out


def _shown_fields(e) -> list[str]:
    """The yes/no fields that hide a row when "no" (the recipe's `hides_row` mark, D-304), set to yes on the owner's
    rows. A plan stored before the mark has none marked: then the old names decide, and the log says so (D-305)."""
    marked = [f.name for f in e.fields if f.hides_row]
    if marked:
        return marked
    named = [f.name for f in e.fields if f.name in ("available", "visible")]
    if named:
        fallback_decided("owner_rows_names", f"{e.name}: {', '.join(named)}")
    return named


def _items(plan: BuildPlan) -> list[str]:
    return list(dict.fromkeys(f.value for f in plan.profile if f.key == "item" and f.sure))


def rows_from_profile(plan: BuildPlan) -> dict[str, list[dict]]:
    """Rows by table name. Only tables of a known recipe, only when the owner said enough for a valid row."""
    prices, minutes = _pairs(plan, "item_price"), _pairs(plan, "item_minutes")
    out: dict[str, list[dict]] = {}
    for e in plan.data_entities:
        columns = {f.name for f in e.fields}
        if e.pattern == "appointments" and "duration" in columns and e.role == "catalogue":   # renamed tables still match
            rows = []
            for name in _items(plan):
                if name.lower() not in minutes:
                    continue                                    # a service needs its length, or booking cannot work
                row = {"name": name, "duration": minutes[name.lower()]}
                if name.lower() in prices and "price" in columns:
                    row["price"] = prices[name.lower()]
                rows.append(row)
            out[e.name] = rows
        elif e.pattern == "appointments" and e.role == "catalogue" and "services" in columns and "duration" not in columns:
            out[e.name] = [{"name": f.value} for f in plan.profile if f.key == "staff" and f.sure]
        elif e.pattern == "appointments" and {"day", "opens", "closes"} <= columns:
            rows = []
            for f in plan.profile:
                day, _, span = f.value.partition("=")
                if f.key == "open_hours" and f.sure and day in DAY_NAMES and span != "closed":
                    opens, _, closes = span.partition("-")
                    rows.append({"day": day, "opens": opens, "closes": closes})
            out[e.name] = rows
        elif e.pattern in ("orders", "catalogue") and e.role == "catalogue" and "name" in columns and (shown := _shown_fields(e)):
            rows = []
            for name in _items(plan):
                row = {"name": name}
                if name.lower() in prices and "price" in columns:
                    row["price"] = prices[name.lower()]
                row.update({field: True for field in shown})
                rows.append(row)
            out[e.name] = rows
    return {name: rows for name, rows in out.items() if rows}


def add_rows(storage, plan: BuildPlan) -> dict[str, int]:
    """Put the rows in the site's tables. A table that already has rows is left alone, so a second build (Try again)
    never doubles them; a row the checks refuse is skipped and logged. Returns how many rows each table got."""
    from backend.services import site_data

    added: dict[str, int] = {}
    for table, rows in rows_from_profile(plan).items():
        try:
            if site_data.owner_rows(storage, table)["rows"]:
                continue
        except site_data.SiteDataError:
            continue
        for row in rows:
            try:
                site_data.owner_add(storage, table, row)
                added[table] = added.get(table, 0) + 1
            except site_data.SiteDataError as error:
                logger.warning("Owner row for %s skipped: %s", table, error)
    return added
