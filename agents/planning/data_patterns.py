# D:\FYP\FORGE-1\agents\planning\data_patterns.py
"""
Data recipes (D-242): components/data_patterns.json lists record types, fields and rules for the kinds of data small
business sites keep (messages, time bookings, sessions with seats, orders and quotes, catalogues, applications).
The model only picks recipes, switch values, extra fields and names; this module expands them into the plan's data
model, writes each rule's plain-English sentence, and checks that a data model only uses what code can compile.
"""
import json
import re
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from agents.state import DataEntity, DataField, DataRule, overlap_resources

PATTERNS_FILE = Path(__file__).resolve().parents[2] / "components" / "data_patterns.json"
NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
# Words PostgreSQL or our generated code reserve; a table or field may not use them (planning check 26).
RESERVED = {"all", "and", "any", "array", "as", "asc", "between", "by", "case", "cast", "check", "collate", "column",
            "constraint", "create", "created_at", "current_date", "current_time", "current_user", "default", "delete",
            "desc", "distinct", "do", "else", "end", "except", "false", "fetch", "for", "foreign", "from", "grant",
            "group", "having", "id", "in", "index", "insert", "intersect", "into", "is", "is_sample", "join", "key",
            "like", "limit", "not", "null", "offset", "on", "only", "or", "order", "primary", "references", "select",
            "session_user", "set", "some", "table", "then", "to", "true", "union", "unique", "update", "user",
            "using", "values", "when", "where", "window", "with"}
TIME_TYPES = {"datetime", "date"}
_PERSONAL = re.compile(r"(^|_)(name|email|phone|address)($|_)")
# Recipes mark the yes/no field that hides a row ("hides_row", D-304). A field the model or the owner adds has no
# mark, so these names still mark it, as before; stored tables from before D-304 are read with the same names.
HIDES_ROW_NAMES = ("visible", "available", "open")

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load() -> dict[str, dict]:
    """Recipes by id, read once."""
    data = json.loads(PATTERNS_FILE.read_text(encoding="utf-8"))
    return {p["id"]: p for p in data["patterns"]}


def wants_reviews(brief) -> bool:
    """The owner chose visitor reviews that wait for approval (clarification, agent-plumbing Day 3)."""
    return any(f.key == "visitor_reviews" and f.value == "approve" and f.sure for f in brief.profile)


def recipes_for(feature_id: str, business_type: str | None) -> list[str]:
    """Recipes that can serve a brief feature, best first: a recipe whose business words match comes first."""
    words = (business_type or "").lower()
    found = [p for p in load().values() if feature_id in p["features"]]
    return [p["id"] for p in sorted(found, key=lambda p: not any(w in words for w in p.get("business_words", [])))]


# ---------------------------------------------------------------- expansion
def _matches(when: dict | None, values: dict[str, str]) -> bool:
    for switch, wanted in (when or {}).items():
        allowed = wanted if isinstance(wanted, list) else [wanted]
        if values.get(switch) not in allowed:
            return False
    return True


def _number(recipe: dict, switch: str, value: str) -> Any:
    option = next((o for o in _switch(recipe, switch)["options"] if o["value"] == value), {})
    return option.get("number", value)


def _switch(recipe: dict, switch_id: str) -> dict:
    return next(s for s in recipe["switches"] if s["id"] == switch_id)


def _fill(value: Any, recipe: dict, values: dict[str, str]) -> Any:
    """'$switch' -> that switch's number; recurse into lists and dicts."""
    if isinstance(value, str) and value.startswith("$"):
        return _number(recipe, value[1:], values[value[1:]])
    if isinstance(value, list):
        return [_fill(v, recipe, values) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, recipe, values) for k, v in value.items()}
    return value


def resolve_switches(recipe: dict, chosen: dict[str, str], locked: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Owner's locked answers first, then the model's choices, then defaults. Returns (values, problems)."""
    values, problems = {}, []
    for s in recipe["switches"]:
        allowed = {o["value"] for o in s["options"]}
        owner = locked.get(f"{recipe['id']}.{s['id']}")
        model = chosen.get(s["id"])
        if owner in allowed:
            values[s["id"]] = owner
        elif model is not None and model not in allowed:
            problems.append(f"switch '{recipe['id']}.{s['id']}' has no option '{model}'")
            values[s["id"]] = s["default"]
        else:
            values[s["id"]] = model if model is not None else s["default"]
    problems += [f"recipe '{recipe['id']}' has no switch '{k}'" for k in chosen if k not in values]
    return values, problems


def _locked_by(when: dict | None, recipe_id: str, locked: dict[str, str]) -> bool:
    """Locked only when every answer it depends on came from the owner (one "Let FORGE decide" leaves it editable)."""
    shape = {s["id"] for s in load().get(recipe_id, {}).get("switches", []) if s.get("shape")}   # picks which fields exist
    asked = [s for s in (when or {}) if s not in shape]
    return bool(asked) and all(f"{recipe_id}.{s}" in locked for s in asked)


def personal_name(name: str, ftype: str) -> bool:
    """A field that likely holds a person's details when visitors send it (a product's "name" is not)."""
    return ftype in ("email", "phone") or bool(_PERSONAL.search(name))


def expand(instances: list[dict], locked: dict[str, str] | None = None) -> tuple[list[DataEntity], list[str]]:
    """
    Recipes + switch values -> record types. An instance is {"pattern", "switches", "names", "labels", "feature_ids"}:
    `names` renames record types ("staff" -> "stylists") everywhere they are used, `labels` sets what the owner sees.
    Returns (entities, problems); problems are for the plan checks and fix rounds.
    """
    locked = locked or {}
    entities: dict[str, DataEntity] = {}
    problems: list[str] = []
    for inst in instances:
        recipe = load().get(inst.get("pattern", ""))
        if not recipe:
            problems.append(f"no recipe '{inst.get('pattern')}'")
            continue
        values, found = resolve_switches(recipe, inst.get("switches") or {}, locked)
        problems += found
        names = {k: v for k, v in (inst.get("names") or {}).items() if v}
        rename = lambda n: names.get(n, n)          # noqa: E731
        made: dict[str, DataEntity] = {}
        for spec in recipe["entities"]:
            if not _matches(spec.get("when"), values):
                continue
            fields = []
            for f in spec["fields"]:
                if not _matches(f.get("when"), values):
                    continue
                data = {k: v for k, v in f.items() if k != "when"}
                data = _fill(data, recipe, values)
                if data.get("default") is not None:
                    data["default"] = str(data["default"])
                if data.get("reference"):
                    data["reference"] = rename(data["reference"])
                data["personal"] = data.get("personal", False) or (spec["role"] == "submission"
                                                                    and personal_name(data["name"], data["type"]))
                data["locked"] = _locked_by(f.get("when"), recipe["id"], locked)
                fields.append(DataField(**data))
            name = rename(spec["name"])
            made[name] = DataEntity(
                name=name, label=(inst.get("labels") or {}).get(spec["name"]) or spec["label"], role=spec["role"],
                pattern=recipe["id"], purpose=spec.get("purpose", ""), fields=fields,
                feature_ids=list(inst.get("feature_ids") or []),
                links=list(dict.fromkeys(f.reference for f in fields if f.reference)),
                sample_rows=spec.get("sample_rows", 3), public_status=spec.get("public_status", ""),
                public_columns=list(spec.get("public_columns", [])))
        for r in recipe["rules"]:
            target = made.get(rename(r["entity"]))
            if not target or not _matches(r.get("when"), values):
                continue
            params = _fill(r["params"], recipe, values)
            for key in ("hours", "days_off"):              # params that name record types
                if isinstance(params.get(key), str):
                    params[key] = rename(params[key])
            numbers = [v[1:] for v in r["params"].values() if isinstance(v, str) and v.startswith("$")]
            target.rules.append(DataRule(                      # "(your answer)" only when every part was the owner's
                rule_id="", kind=r["kind"], params=params,
                locked=_locked_by(r.get("when"), recipe["id"], locked)
                and all(f"{recipe['id']}.{n}" in locked for n in numbers)))
        for name, e in made.items():
            if name in entities:
                old = entities[name]
                if e.pattern == "catalogue" or old.pattern == "catalogue":   # the other recipe's own list serves it
                    if old.pattern == "catalogue":
                        entities[name] = e
                    continue
                problems.append(f"two recipes both make '{name}'; rename one")
                continue
            entities[name] = e
    out = list(entities.values())
    finish(out)
    return out, problems


def finish(entities: list[DataEntity]) -> None:
    """Code-owned details: rule ids, rule sentences, links. Run after any change (expansion, edits, patches)."""
    by_name = {e.name: e for e in entities}
    for e in entities:
        e.links = list(dict.fromkeys([*(f.reference for f in e.fields if f.reference), *e.links]))
        for f in e.fields:
            f.hides_row = f.type == "boolean" and (f.hides_row or f.name in HIDES_ROW_NAMES)
        drop_duplicate_rules(e)
        relax_visitor_unique(e)
        seen: dict[str, int] = {}
        for r in e.rules:
            seen[r.kind] = seen.get(r.kind, 0) + 1
            r.rule_id = f"{e.name}.{r.kind}" + (f".{seen[r.kind]}" if seen[r.kind] > 1 else "")
            r.label = describe(e, r, by_name)


def relax_visitor_unique(e: DataEntity) -> None:
    """D-484: a field visitors type on a submission table cannot be one no two rows may share (a visitor cannot know
    what others sent; every row already has its own code for visitor pages). Such a field stays, optional and not
    unique, so the form never refuses a visitor for someone else's value. Their own contact details keep `unique`
    (one sign-up per email)."""
    if e.role != "submission":
        return
    for f in e.fields:
        if f.unique and f.filled_by == "visitor" and not f.personal:
            f.unique, f.required = False, False


def drop_duplicate_rules(e: DataEntity) -> None:
    """The same rule twice (same kind and settings, e.g. a recipe's and the planner's) is kept once: two copies make
    two triggers, and the database gate sees the first copy refuse what the second copy's test expects (D-477).
    The copy kept is on, or locked, when either copy was."""
    kept: list[DataRule] = []
    for r in e.rules:
        twin = next((k for k in kept if k.kind == r.kind and k.params == r.params), None)
        if twin is None:
            kept.append(r)
        else:
            twin.enabled, twin.locked = twin.enabled or r.enabled, twin.locked or r.locked
    e.rules = kept


def prompt_view(recipe_id: str, locked: dict[str, str]) -> dict:
    """What call 2 is told about a recipe: its switches (owner answers marked) and what it makes right now."""
    recipe = load()[recipe_id]
    values, _ = resolve_switches(recipe, {}, locked)
    entities, _ = expand([{"pattern": recipe_id}], locked)
    return {
        "pattern": recipe_id, "label": recipe["label"],
        "switches": [{"switch": s["id"], "question": s["question"], "options": [o["value"] for o in s["options"]],
                      "default": s["default"], **({"owner": values[s["id"]]}
                                                  if f"{recipe_id}.{s['id']}" in locked else {})}
                     for s in recipe["switches"]],
        "makes": [{"name": e.name, "role": e.role, "fields": [f"{f.name}:{f.type}" for f in e.fields],
                   "rules": [r.label for r in e.rules]} for e in entities],
    }


def one_line(recipe_id: str) -> str:
    """A recipe in one line for call 2 (D-403), so the model can choose any of them, not only the ones the business
    type's words put first: its label, the features it serves and the record types it makes."""
    recipe = load()[recipe_id]
    makes = ", ".join(f"{e['name']} ({e.get('role', 'submission')})" for e in recipe.get("entities", []))
    serves = ", ".join(recipe.get("features") or []) or "no fixed feature (choose it by its label)"
    return f"{recipe_id}: {recipe['label']}; serves {serves}; makes {makes}"


def build(design, locked: dict[str, str], status_steps: dict[str, list[str]] | None = None,
          owner_rules: list[str] | None = None) -> tuple[list[DataEntity], list[dict], list[str]]:
    """Call 2's choices -> (record types, the recipes with their final switch values, problems). `design` is a
    planning DataDesign: recipes expanded by code, extra fields added, custom record types converted. `status_steps`
    are the owner's own steps by record type (clarification, D-313): they replace the recipe's steps."""
    instances, recipes = [], []
    for r in design.recipes:
        recipe = load().get(r.pattern)
        inst = {"pattern": r.pattern, "switches": {s.switch: s.value for s in r.switches},
                "names": {x.entity: x.name for x in r.renames if x.name},
                "labels": {x.entity: x.label for x in r.renames if x.label}, "feature_ids": list(r.feature_ids)}
        instances.append(inst)
        if recipe:
            recipes.append({**inst, "switches": resolve_switches(recipe, inst["switches"], locked)[0]})
    entities, problems = expand(instances, locked)
    by_name = {e.name: e for e in entities}
    finish(entities)                                   # rule ids as listed to the planner ("appointments.within_hours")
    for c in design.entities:
        if c.name in by_name:
            problems.append(f"custom record type '{c.name}' has the same name as one a recipe makes")
            continue
        e = c.to_entity()
        for f in e.fields:
            f.personal = f.personal or (e.role == "submission" and personal_name(f.name, f.type))
        by_name[e.name] = e
        entities.append(e)
    entities, cut = reshape(entities, design)
    problems += cut
    by_name = {e.name: e for e in entities}
    for x in design.extra_fields:
        e = by_name.get(x.entity)
        if not e:
            problems.append(f"extra field '{x.field.name}' is for '{x.entity}', which the plan does not have")
        elif any(f.name == x.field.name for f in e.fields):
            problems.append(f"'{x.entity}' already has a field '{x.field.name}'")
        else:
            f = x.field.to_field()
            f.personal = f.personal or (e.role == "submission" and personal_name(f.name, f.type))
            e.fields.append(f)
    for x in getattr(design, "extra_rules", []):
        e = by_name.get(x.entity)
        if not e:
            problems.append(f"a {x.rule.kind} rule is for '{x.entity}', which the plan does not have")
        else:
            e.rules.append(x.rule.to_rule())
    drop_items_field(entities)
    problems += apply_status_steps(entities, status_steps or {}, {k: v for inst in instances for k, v in (inst.get("names") or {}).items() if v})
    finish(entities)
    problems += owner_rules_kept(entities, getattr(design, "owner_rules", []) or [], owner_rules or [])
    return entities, recipes, problems


def owner_rules_kept(entities: list[DataEntity], built: list, asked: list[str]) -> list[str]:
    """Every rule the owner stated is carried by rules of the plan, or told as not possible (data blocks)."""
    by_text = {b.text.strip(): b for b in built}
    out = []
    for text in asked:
        b = by_text.get(text.strip())
        if b is None:
            out.append(f"the owner's rule '{text}' is not in owner_rules: build it with rules, or give not_possible")
            continue
        if b.not_possible:
            continue
        e = next((x for x in entities if x.name == b.entity), None)
        have = {r.kind for r in e.rules if r.enabled} if e else set()
        if not e or not b.kinds or set(b.kinds) - have:
            out.append(f"the owner's rule '{text}' says it is built with {b.kinds} on '{b.entity}', which the plan does not have")
    return out


def _mentions(r: DataRule, name: str) -> bool:
    """Does a rule name this field or record type in any of its settings?"""
    def found(v: Any) -> bool:
        if isinstance(v, str):
            return v == name or v.partition(".")[0] == name
        if isinstance(v, dict):
            return any(found(k) or found(x) for k, x in v.items())
        if isinstance(v, (list, tuple)):
            return any(found(x) for x in v)
        return False
    return found({k: v for k, v in r.params.items() if k not in ("moves", "ignore_statuses", "count_statuses",
                                                                   "when_value", "op")})


def reshape(entities: list[DataEntity], design) -> tuple[list[DataEntity], list[str]]:
    """A recipe as a first draft (docs/data-building-blocks.md): drop the record types, fields and rules this business
    does not use. What depends on a dropped thing goes with it (a link to a dropped list, a rule on a dropped field),
    except what the owner's answers locked: that is a problem the plan checks report."""
    problems: list[str] = []
    drop = set(getattr(design, "drop_entities", []) or [])
    gone_fields = {(x.entity, x.field) for x in getattr(design, "remove_fields", []) or []}
    gone_rules = set(getattr(design, "remove_rules", []) or [])
    names = {e.name for e in entities}
    for n in sorted(drop - names):
        problems.append(f"drop_entities names '{n}', which the plan does not have")
    for e_name, f_name in sorted(gone_fields):
        e = next((x for x in entities if x.name == e_name), None)
        if not e or not any(f.name == f_name for f in e.fields):
            problems.append(f"remove_fields names '{e_name}.{f_name}', which the plan does not have")
    known = {r.rule_id for e in entities for r in e.rules}
    problems += [f"remove_rules names '{r}', which the plan does not have" for r in sorted(gone_rules - known)]
    kept: list[DataEntity] = [e for e in entities if e.name not in drop]
    changed = True
    while changed:                                     # a dropped field can take a rule, a dropped list a link, and so on
        changed = False
        for e in kept:
            for f in list(e.fields):
                if (e.name, f.name) in gone_fields or (f.reference and f.reference in drop):
                    if f.locked:
                        problems.append(f"'{e.name}.{f.name}' was set by the owner's answers and can't be removed")
                        gone_fields.discard((e.name, f.name))
                        continue
                    e.fields.remove(f)
                    gone_fields.add((e.name, f.name))
                    changed = True
            for r in list(e.rules):
                why = (r.rule_id in gone_rules or any(_mentions(r, n) for n in drop)
                       or any(_mentions(r, f_name) for e_name, f_name in gone_fields if e_name == e.name))
                if why:
                    if r.locked and r.rule_id in gone_rules:
                        problems.append(f"rule '{r.rule_id}' was set by the owner's answers and can't be removed")
                        continue
                    e.rules.remove(r)
                    changed = True
    for x in getattr(design, "optional_fields", []) or []:   # a standard field this business does not insist on (D-403)
        e = next((k for k in kept if k.name == x.entity), None)
        f = next((g for g in e.fields if g.name == x.field), None) if e else None
        if not f:                       # nothing to make optional: no reason to stop the plan (D-476, acceptance U03)
            logger.info("optional_fields names %s.%s, which the plan does not have; skipped", x.entity, x.field)
        elif f.locked:
            problems.append(f"'{x.entity}.{x.field}' was set by the owner's answers and can't be made optional")
        else:
            f.required = False
    drop_items_field(kept)
    return kept, problems


def drop_items_field(entities: list[DataEntity]) -> None:
    """D-476 (acceptance U03): a record's item lines (order_items of orders) are sent as `items`, so a record that has
    them keeps no field of its own named items; both would arrive under the same name."""
    for e in entities:
        has_lines = any(c.role == "submission" and c.name != e.name and
                        any(f.type == "reference" and f.reference == e.name for f in c.fields) for c in entities)
        if has_lines and any(f.name == "items" for f in e.fields):
            e.fields = [f for f in e.fields if f.name != "items"]
            logger.info("%s has item lines, so its own 'items' field was dropped", e.name)


def apply_status_steps(entities: list[DataEntity], steps_by_table: dict[str, list[str]], renames: dict[str, str]) -> list[str]:
    """The owner's own status steps (D-313, forge-chatbot Day 4): the record type's status choice gets exactly these
    steps and its status_flow rule moves one step at a time, with Cancelled (when it is a step) reachable from every
    step before the last one. A record type the plan does not have, or steps that do not start where a new row starts,
    are left as the recipe made them and reported (a record type the plan does not have is skipped quietly). Returns problems for the plan checks."""
    problems: list[str] = []
    for table, steps in steps_by_table.items():
        e = next((x for x in entities if x.name == renames.get(table, table)), None)
        if e is None:                                    # the site has no such record type (the feature was dropped): nothing to do
            continue
        status = next((f for f in e.fields if f.name == "status" and f.type == "choice"), None)
        if status is None:
            problems.append(f"status steps for '{table}', which has no status choice")
            continue
        if len(steps) < 2 or len(set(steps)) != len(steps) or steps[0] != status.options[0]:
            problems.append(f"status steps for '{table}' must be 2 or more different steps starting with '{status.options[0]}'")
            continue
        if e.public_status and e.public_status not in steps:
            problems.append(f"status steps for '{table}' must keep '{e.public_status}', which the public site reads")
            continue
        cancel = next((s for s in steps if s.lower() == "cancelled"), None)
        path = [s for s in steps if s != cancel]
        moves = {a: [b] + ([cancel] if cancel else []) for a, b in zip(path, path[1:])}
        status.options, status.default = list(steps), steps[0]
        rule = next((r for r in e.rules if r.kind == "status_flow"), None)
        if rule is None:
            rule = DataRule(rule_id="", kind="status_flow", params={"field": "status"})
            e.rules.append(rule)
        rule.params = {**rule.params, "field": "status", "moves": moves}
        rule.locked = True
    return problems


_STOP = {"the", "a", "an", "their", "your", "our", "his", "her", "its", "of", "for", "and", "or", "to", "with", "s"}


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower().replace("'s", " ")) if w not in _STOP]


def detail_covered(detail: str, entities: list[DataEntity]) -> bool:
    """A visitor detail ("pet's breed") is held when one field, read with its record type, has all its words:
    "breed" on appointments, or "name" on pets. Plural record type names count ("pets" holds "pet")."""
    wanted = _words(detail)
    if not wanted:
        return True
    for e in entities:
        for f in e.fields:
            text = " ".join(_words(f"{e.name} {e.label} {f.name} {f.label}"))
            if all(any(t.startswith(w) or w.startswith(t) for t in text.split()) for w in wanted):
                return True
    return False



def hold_details(plan, details: list[str]) -> set[str]:
    """D-251: a detail the request says visitors give, with no field holding it, gets an optional text field with the
    visitor's own words as its label, on the record type their form sends (D2: the model named a field "Guests" for
    "number of people", and fix rounds did not add one). Returns the fields added, as "<entity>.<field>"."""
    posted = [r.entity for r in plan.api_routes if r.method == "POST"]
    targets = [e for e in plan.data_entities if e.role == "submission" and e.name in posted]
    if not targets:
        return set()
    target, added = next((e for e in targets if e.pattern), targets[0]), set()
    for detail in details:
        if detail_covered(detail, plan.data_entities):
            continue
        name = "_".join(_words(detail))[:41].strip("_")
        if not name:
            continue
        if not name[0].isalpha() or name in RESERVED:
            name = f"visitor_{name}"[:41].strip("_")
        if not NAME.match(name) or any(f.name == name for f in target.fields):
            continue
        label = detail.strip()[:1].upper() + detail.strip()[1:]
        target.fields.append(DataField(name=name, type="text", required=False, label=label[:80], max_length=500,
                                       personal=personal_name(name, "text")))
        added.add(f"{target.name}.{name}")
    return added

def hold_form_fields(plan, wanted: list[str]) -> set[str]:
    """Friend test B2, bakery: the form fields the owner listed ("Class (Matric or FSc)", "Message on the cake") are
    fields of the table their form sends, in their own words; "(A or B)" makes a choice. A field the table already has
    is not added twice. Returns the fields added, as "<entity>.<field>"."""
    posted = [r.entity for r in plan.api_routes if r.method == "POST"]
    targets = [e for e in plan.data_entities if e.role == "submission" and e.name in posted]
    if not targets:
        return set()
    target, added = next((e for e in targets if e.pattern), targets[0]), set()
    for text in wanted:
        label, _, rest = text.partition("(")
        options = [o.strip(" .") for o in re.split(r",|\bor\b", rest.rstrip(") ")) if o.strip(" .")] if rest else []
        label = label.strip()
        if not label or detail_covered(label, plan.data_entities):
            continue
        name = "_".join(_words(label))[:41].strip("_")
        if not name or not name[0].isalpha() or name in RESERVED:
            name = f"visitor_{name}"[:41].strip("_")
        if not NAME.match(name) or any(f.name == name for f in target.fields):
            continue
        label = label[:1].upper() + label[1:]
        status = next((i for i, f in enumerate(target.fields) if f.name == "status"), len(target.fields))
        if len(options) >= 2:
            field = DataField(name=name, type="choice", options=options[:12], required=False, label=label[:80])
        else:
            field = DataField(name=name, type="text", required=False, label=label[:80], max_length=500,
                              personal=personal_name(name, "text"))
        target.fields.insert(status, field)                  # before the owner's status column
        added.add(f"{target.name}.{name}")
    return added


def hold_areas(plan, areas: list[str]) -> set[str]:
    """D-269: the owner delivers only to named places, so the form that takes a delivery address also asks for the
    area, as a choice of exactly those places; the database refuses any other (Round 4, H6). Required when the address
    is. Returns the field added, as "<entity>.area"."""
    if not areas:
        return set()
    posted = {r.entity for r in plan.api_routes if r.method == "POST"}
    target = next((e for e in plan.data_entities if e.role == "submission" and e.name in posted
                   and any(f.name == "address" for f in e.fields)), None)
    if target is None or any(f.name == "area" for f in target.fields):
        return set()
    twin = next((f for f in target.fields if "area" in f.name.split("_") and f.type in ("text", "choice")), None)
    if twin is not None:                       # the planner already added one ("delivery_area"): it becomes the choice (D3)
        twin.type, twin.options, twin.locked, twin.max_length = "choice", list(areas), True, None
        twin.label = twin.label or "Delivery area"
        return {f"{target.name}.{twin.name}"}
    address = next(f for f in target.fields if f.name == "address")
    at = target.fields.index(address) + 1
    target.fields.insert(at, DataField(name="area", type="choice", options=list(areas), label="Delivery area",
                                       required=address.required, locked=True))
    return {f"{target.name}.area"}


def switch_fields() -> dict[str, dict]:
    """The yes/no fields of the owner's lists, by "table.field" (Day 3): turning one off hides the row from the site.
    Each is {"recipe", "entity_label", "label"}."""
    out = {}
    for recipe in load().values():
        for e in recipe["entities"]:
            if e["role"] == "catalogue":
                for f in e["fields"]:
                    if f["type"] == "boolean":
                        out[f"{e['name']}.{f['name']}"] = {"recipe": recipe["id"], "entity_label": e["label"],
                                                          "label": f.get("label", f["name"])}
    return out


def switch_help() -> str:
    """The EXISTING FIELDS list for the intake prompt."""
    return "\n".join(f'- {k}: "{v["label"]}" on each row of "{v["entity_label"]}"; off hides the row from the site'
                     for k, v in switch_fields().items())


def hold_radius(plan, radius_km: str | None) -> None:
    """Day 2: the owner said how far they deliver. The form that takes a delivery address says so on the address field.
    Distances are not checked (the owner decides each order)."""
    if not radius_km:
        return
    posted = {r.entity for r in plan.api_routes if r.method == "POST"}
    for e in plan.data_entities:
        if e.role == "submission" and e.name in posted:
            for f in e.fields:
                if f.name == "address" and "within" not in f.label:
                    f.label = f"{f.label or 'Delivery address'} (we deliver within {radius_km} km)"


# ---------------------------------------------------------------- plain-English rule sentences
def _field(e: DataEntity | None, name: str) -> DataField | None:
    return next((x for x in e.fields if x.name == name), None) if e else None


def _q(e: DataEntity | None, name: str) -> str:
    """A field as the owner sees it, in quotes: "Date and time"."""
    f = _field(e, name)
    return f'"{f.label if f and f.label else name.replace("_", " ")}"'


def _ref_label(e: DataEntity, field: str, by_name: dict[str, DataEntity]) -> str:
    f = _field(e, field)
    target = by_name.get(f.reference or "") if f else None
    return one((target.label if target and target.label else (f.label if f and f.label else field)).lower())


def one(label: str) -> str:
    """A plural label read as one item: "class times" -> "class time", "stylists" -> "stylist"."""
    if label.startswith("items "):                            # "items for rent" -> "item for rent"
        return "item " + label[len("items "):]
    if label.endswith("ies"):
        return label[:-3] + "y"
    if label.endswith(("ches", "shes", "xes", "sses", "zzes")):       # "branches" -> "branch", not "branche" (D-342)
        return label[:-2]
    return label[:-1] if label.endswith("s") and not label.endswith("ss") else label


def _hours(h: Any) -> str:
    h = float(h)
    if h >= 24 and h % 24 == 0:
        days = int(h // 24)
        return f"{days} day" + ("s" if days > 1 else "")
    return f"{h:g} hour" + ("s" if h != 1 else "")


def _start(e: DataEntity, p: dict, by_name: dict[str, DataEntity]) -> str:
    if p.get("via"):
        parent = by_name.get((_field(e, p["via"]) or DataField(name="x", type="text")).reference or "")
        return f"The {_ref_label(e, p['via'], by_name)}'s {_q(parent, p['start'])}"
    return _q(e, p["start"])


def describe(e: DataEntity, r: DataRule, by_name: dict[str, DataEntity]) -> str:
    """The sentence the owner reads on the review screen; code-made, never by a model."""
    p, what, k = r.params, (e.label or e.name).lower(), r.kind
    if k == "unique_together":
        return f"Only one {one(what)} per {' and '.join(_q(e, f) for f in p.get('fields', []))}"
    if k == "no_overlap":
        res = overlap_resources(p)
        if res:
            same = " and ".join(_ref_label(e, x, by_name) for x in res)
            return f"No two {what} for the same {same} at overlapping times"
        return f"No two {what} at overlapping times"
    if k == "capacity":
        extra = "extra bookings go on the waitlist" if p.get("overflow") == "waitlist" else "extra bookings are refused"
        if p.get("parent"):
            parent = by_name.get((_field(e, p["parent"]) or DataField(name="x", type="text")).reference or "")
            counting = f", counting {_q(e, p['sum'])}" if p.get("sum") else ""
            return (f"Each {_ref_label(e, p['parent'], by_name)} takes at most its {_q(parent, p['parent_capacity'])}"
                    f"{counting}; {extra}")
        count = _q(e, p["sum"]) if p.get("sum") else "bookings"
        at = " and ".join(_q(e, f) for f in p.get("group_by", []))
        return f"At most {p.get('max')} in total of {count} at the same {at}; {extra}"
    if k == "within_hours":
        who = f" of the chosen {_ref_label(e, p['resource'], by_name)}" if p.get("resource") else ""
        return f"Only during the working hours{who}, and not on days off"
    if k == "lead_time":
        if not p.get("hours"):
            return f"{_start(e, p, by_name)} can't be in the past"
        return f"{_start(e, p, by_name)} must be at least {_hours(p['hours'])} ahead"
    if k == "max_advance":
        return f"{_start(e, p, by_name)} can be at most {int(p['days'])} days ahead"
    if k == "status_flow":
        moves = "; ".join(f"{a} → {', '.join(b)}" for a, b in p.get("moves", {}).items())
        return f"{_q(e, p['field'])} can only move: {moves}"
    if k == "range":
        return f"{_q(e, p['field'])} from {p.get('min'):g} to {p.get('max'):g}"
    if k == "required_if":
        must = "must be yes" if p.get("equals") is True else "is needed"
        return f"{_q(e, p['field'])} {must} when {_q(e, p['when_field'])} is {p['when_value']}"
    if k == "end_from_duration":
        parent = by_name.get((_field(e, p["via"]) or DataField(name="x", type="text")).reference or "")
        return (f"{_q(e, p['end'])} is worked out from the chosen {_ref_label(e, p['via'], by_name)}'s "
                f"{_q(parent, p.get('duration', 'duration'))}")
    if k == "narrows":
        parent = by_name.get((_field(e, p["field"]) or DataField(name="x", type="text")).reference or "")
        return (f"Only {(parent.label if parent and parent.label else p['field']).lower()} whose "
                f"{_q(parent, p['match']) if parent else p['match']} is the chosen {_q(e, p['by'])}")
    if k == "computed":
        def term(t):
            x = computed_term(e, t, by_name)
            if isinstance(x, str):
                return str(t)
            kind, parent, value = x
            return (f"{float(value):g}" if kind == "number" else _q(e, value) if kind == "field"
                    else f"the chosen {_ref_label(e, str(t).partition('.')[0], by_name)}'s {_q(parent, value)}")
        terms = [term(t) for t in p.get("terms", [])]
        op = p.get("op", "sum")
        joined = (f"{COMPUTED_OPS[op]} {' and '.join(terms)}" if op in ("min", "max")
                  else f" {COMPUTED_OPS.get(op, '+')} ".join(terms))
        return f"{_q(e, p['target'])} is worked out: {joined}"
    if k == "copy_from_reference":
        via = _ref_label(e, p["via"], by_name)
        what = " and ".join(_q(e, x["own"]) for x in p["pairs"])
        return f"{what[:1].upper() + what[1:]} are taken from the chosen {via}" if len(p["pairs"]) > 1 \
            else f"{what[:1].upper() + what[1:]} is taken from the chosen {via}"
    if k == "date_order":
        days = p.get("min_days")
        tail = (f", by at least {int(days)} day" + ("s" if int(days) > 1 else "")) if days and int(days) > 0 else ""
        return f"{_q(e, p['end'])} must be after {_q(e, p['start'])}{tail}"
    return k


# ---------------------------------------------------------------- what code can compile (planning checks 20-23, 26)
MAX_BLOCK_FIELDS = 5          # a combination rule names at most 5 fields (docs/data-building-blocks.md)


def _rule_filled(e: DataEntity) -> set[str]:
    return e.rule_filled()


NUMBERS = {"number", "money", "duration"}
COMPUTED_OPS = {"sum": "plus", "difference": "minus", "product": "times", "min": "the smaller of", "max": "the larger of"}


def same_kind(a: DataField, b: DataField) -> bool:
    """Two fields whose values can be compared: links to the same list, or the same plain type."""
    if a.type == "reference" or b.type == "reference":
        return a.type == b.type and a.reference == b.reference and not a.multiple and not b.multiple
    return a.type == b.type or {a.type, b.type} <= {"text", "choice"}


def computed_term(e: DataEntity, term: str, by_name: dict[str, DataEntity]) -> tuple[str, DataEntity | None, str] | str:
    """A term of a computed rule -> ("number", None, value) | ("field", None, name) | ("link", parent, name), or why
    it is not usable."""
    t = str(term).strip()
    try:
        return "number", None, str(float(t))
    except ValueError:
        pass
    link, _, name = t.partition(".")
    if not name:
        f = _field(e, link)
        return ("field", None, link) if f and f.type in NUMBERS else f"'{t}' is not a number field of '{e.name}'"
    f = _field(e, link)
    if not f or f.type != "reference" or f.multiple or f.reference not in by_name:
        return f"'{link}' in '{t}' is not a single link of '{e.name}'"
    target = _field(by_name[f.reference], name)
    return (("link", by_name[f.reference], name) if target and target.type in NUMBERS
            else f"'{name}' is not a number field of '{f.reference}'")


def problems_in(entities: list[DataEntity]) -> list[str]:
    """Everything the SQL compiler relies on. Empty = safe to compile."""
    out: list[str] = []
    by_name = {e.name: e for e in entities}
    for e in entities:
        if not NAME.match(e.name) or e.name in RESERVED:
            out.append(f"26: record type name '{e.name}' is not allowed")
        names = [f.name for f in e.fields]
        if len(names) != len(set(names)):
            out.append(f"26: '{e.name}' has two fields with the same name")
        fields = {f.name: f for f in e.fields}
        for f in e.fields:
            if not NAME.match(f.name) or f.name in RESERVED:
                out.append(f"26: field name '{e.name}.{f.name}' is not allowed")
            if f.type == "reference" or f.reference:
                if f.type != "reference" or f.reference not in by_name:
                    out.append(f"20: '{e.name}.{f.name}' links to '{f.reference}', which is not defined")
            if f.type == "choice" and not (2 <= len(f.options) <= 20):
                out.append(f"23: choice field '{e.name}.{f.name}' needs 2 to 20 options")
            if f.type == "choice" and f.default is not None and f.default not in f.options:
                out.append(f"23: '{e.name}.{f.name}' default '{f.default}' is not one of its options")
            if (e.role == "submission" and f.filled_by != "visitor" and f.required and f.default is None
                    and f.name != "status" and f.name not in _rule_filled(e)):
                out.append(f"26: '{e.name}.{f.name}' is filled by the {f.filled_by}, so a visitor's row has no value: "
                           "make it optional, give it a default, or work it out with a rule")
        for r in e.rules:
            out += [f"22: rule '{r.rule_id or r.kind}' on '{e.name}': {m}" for m in _rule_problems(e, r, fields, by_name)]
    out += _loops(entities)
    return out


def rule_problems(e: DataEntity, r: DataRule, entities: list[DataEntity]) -> list[str]:
    """What is wrong with one rule on its record type, in short words (the plan screen's "+ Add a rule")."""
    return _rule_problems(e, r, {f.name: f for f in e.fields}, {x.name: x for x in entities})


def _rule_problems(e: DataEntity, r: DataRule, fields: dict[str, DataField],
                   by_name: dict[str, DataEntity]) -> list[str]:
    p, out = r.params, []

    def need(key: str, types: set[str] | None = None, optional: bool = False, on: DataEntity | None = None):
        name = p.get(key)
        where = on or e
        pool = {f.name: f for f in where.fields}
        if name is None:
            if not optional:
                out.append(f"needs '{key}'")
            return None
        if name not in pool:
            out.append(f"'{key}' names '{name}', which '{where.name}' does not have")
            return None
        if types and pool[name].type not in types:
            out.append(f"'{key}' field '{name}' must be one of {sorted(types)}")
        return pool[name]

    def need_name(name: str, types: set[str], key: str) -> None:
        if name not in fields:
            out.append(f"'{key}' names '{name}', which '{e.name}' does not have")
        elif fields[name].type not in types:
            out.append(f"'{key}' field '{name}' must be one of {sorted(types)}")

    def parent_of(key: str) -> DataEntity | None:
        f = need(key, {"reference"})
        return by_name.get(f.reference or "") if f else None

    k = r.kind
    if k == "unique_together":
        if not p.get("fields") or any(x not in fields for x in p["fields"]):
            out.append("'fields' must name fields of the record type")
        elif not 1 <= len(set(p["fields"])) == len(p["fields"]) <= MAX_BLOCK_FIELDS:
            out.append(f"'fields' must be 1 to {MAX_BLOCK_FIELDS} different fields")
    elif k == "no_overlap":
        for x in overlap_resources(p):
            need_name(x, {"reference", "text", "choice"}, "resources")
        s, t = need("start", TIME_TYPES), need("end", TIME_TYPES)
        if s and t and s.type != t.type:
            out.append("start and end must have the same type")
    elif k == "capacity":
        if p.get("overflow") not in ("refuse", "waitlist"):
            out.append("'overflow' must be refuse or waitlist")
        if p.get("sum"):
            need("sum", {"number"})
        if p.get("parent"):
            parent = parent_of("parent")
            if parent:
                need("parent_capacity", {"number"}, on=parent)
        elif not p.get("group_by") or any(x not in fields for x in p["group_by"]) or not _positive(p.get("max")):
            out.append("needs 'parent' and 'parent_capacity', or 'group_by' fields and a positive 'max'")
        if p.get("overflow") == "waitlist" and "Waitlist" not in (fields.get("status").options if fields.get("status") else []):
            out.append("a waitlist needs a status option 'Waitlist'")
    elif k == "within_hours":
        need("start", {"datetime"}), need("end", {"datetime"})
        need("resource", {"reference"}, optional=True)
        hours, off = by_name.get(p.get("hours", "")), by_name.get(p.get("days_off", ""))
        if not hours or not {"day", "opens", "closes"} <= {f.name for f in hours.fields}:
            out.append("'hours' must name a record type with day, opens and closes")
        if p.get("days_off") and (not off or "date" not in {f.name for f in off.fields}):
            out.append("'days_off' must name a record type with a date")
    elif k in ("lead_time", "max_advance"):
        number = p.get("hours" if k == "lead_time" else "days")
        if not isinstance(number, (int, float)) or number < 0:
            out.append("needs a number of hours or days, 0 or more")
        if p.get("via"):
            parent = parent_of("via")
            if parent:
                need("start", TIME_TYPES, on=parent)
        else:
            need("start", TIME_TYPES)
    elif k == "status_flow":
        f = need("field", {"choice"})
        moves = p.get("moves") or {}
        if f and (not moves or any(a not in f.options or any(b not in f.options for b in bs) for a, bs in moves.items())):
            out.append("'moves' must use the status options")
    elif k == "range":
        need("field", {"number", "money", "duration"})
        if not (isinstance(p.get("min"), (int, float)) and isinstance(p.get("max"), (int, float)) and p["min"] <= p["max"]):
            out.append("needs numbers 'min' <= 'max'")
    elif k == "required_if":
        need("field")
        w = need("when_field", {"choice", "boolean", "text"})
        if w is not None and w.type == "choice" and p.get("when_value") not in w.options:
            out.append(f"'when_value' must be one of {w.options}")
    elif k == "end_from_duration":
        s, t = need("start", {"datetime"}), need("end", {"datetime"})
        parent = parent_of("via")
        if parent:
            need("duration", {"duration"}, on=parent)
    elif k == "narrows":
        parent = parent_of("field")
        by = need("by")
        match = need("match", on=parent) if parent else None
        if by and match and not same_kind(by, match):
            out.append(f"'{by.name}' and '{parent.name}.{match.name}' must hold the same kind of value")
        if by and p.get("by") == p.get("field"):
            out.append("'by' must be another field")
    elif k == "computed":
        need("target", NUMBERS)
        if p.get("op") not in COMPUTED_OPS:
            out.append(f"'op' must be one of {sorted(COMPUTED_OPS)}")
        terms = p.get("terms") or []
        if not 2 <= len(terms) <= MAX_BLOCK_FIELDS:
            out.append(f"'terms' must be 2 to {MAX_BLOCK_FIELDS} fields or numbers")
        out += [x for x in (computed_term(e, t, by_name) for t in terms) if isinstance(x, str)]
        if p.get("target") in [str(t).strip() for t in terms]:
            out.append("'target' can't be one of its own terms")
    elif k == "copy_from_reference":
        pairs = p.get("pairs") or []
        if not pairs or len(pairs) > 8 or any(not isinstance(x, dict) for x in pairs):
            out.append("needs 1 to 8 'pairs'")
            pairs = []
        via = parent_of("via")
        for x in pairs:
            own = fields.get(x.get("own", ""))
            src = {f.name: f for f in via.fields}.get(x.get("parent", "")) if via else None
            if own is None:
                out.append(f"'own' names '{x.get('own')}', which '{e.name}' does not have")
            if via and src is None:
                out.append(f"'parent' names '{x.get('parent')}', which '{via.name}' does not have")
            if own is not None and src is not None and own.type != src.type:
                out.append(f"'{own.name}' and '{src.name}' must have the same type")
            if own is not None and own.type == "reference":
                out.append(f"'{own.name}' is a link; links cannot be copied")
    elif k == "date_order":
        s, t = need("start", TIME_TYPES | {"time"}), need("end", TIME_TYPES | {"time"})
        if s and t and s.type != t.type:
            out.append("start and end must have the same type")
        if p.get("min_days") is not None and not isinstance(p["min_days"], (int, float)):
            out.append("'min_days' must be a number")
    return out


def _positive(x: Any) -> bool:
    return isinstance(x, (int, float)) and x > 0


def _loops(entities: list[DataEntity]) -> list[str]:
    """Required links must not form a loop, or no first row could ever be saved (check 21)."""
    needs = {e.name: {f.reference for f in e.fields if f.reference and f.required and not f.multiple} for e in entities}
    out, state = [], {}

    def visit(n: str, path: list[str]) -> None:
        state[n] = 1
        for m in needs.get(n, ()):
            if state.get(m) == 1:
                out.append(f"21: required links form a loop: {' -> '.join(path + [m])}")
            elif m in needs and not state.get(m):
                visit(m, path + [m])
        state[n] = 2

    for n in needs:
        if not state.get(n):
            visit(n, [n])
    return out
