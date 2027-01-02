"""
The admin side of a site, written by this program and not by a model: who is an admin is a private list in the database, and what
an admin may do in each table is what the access matrix says. The admin page (templates/admin) is the same file in every site; it is
drawn from src/admin/tables.json, which `describe` reads from the real tables.

Nobody can put themselves on the list: it is in a schema that the site's API does not show, no role of the site may read or write it, and
only FORGE (or the owner, in Supabase) adds an id. Somebody taken off the list loses the rights with the next request.
"""
import json
import re

from lib import settings
from lib.backend import access_matrix, sql_safety

FOLDER = "supabase/migrations/"
END = "_site_admin.sql"

LIST = """-- Written by FORGE from spec/access-matrix.yaml. Do not edit: check writes it again.
CREATE SCHEMA IF NOT EXISTS private;
REVOKE ALL ON SCHEMA private FROM PUBLIC;
CREATE TABLE IF NOT EXISTS private.site_admins (
  user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE, added_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE private.site_admins ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON private.site_admins FROM PUBLIC, anon, authenticated;
CREATE OR REPLACE FUNCTION private.is_admin() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS
  $$ SELECT EXISTS (SELECT 1 FROM private.site_admins WHERE user_id = auth.uid()) $$;
REVOKE ALL ON FUNCTION private.is_admin() FROM PUBLIC, anon;
GRANT USAGE ON SCHEMA private TO authenticated;
GRANT EXECUTE ON FUNCTION private.is_admin() TO authenticated;
CREATE OR REPLACE FUNCTION public.am_i_admin() RETURNS boolean LANGUAGE sql STABLE SET search_path = '' AS $$ SELECT private.is_admin() $$;
REVOKE ALL ON FUNCTION public.am_i_admin() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.am_i_admin() TO authenticated;
"""
_IS = "(SELECT private.is_admin())"
_RULE = {"select": f"USING ({_IS})", "insert": f"WITH CHECK ({_IS})", "update": f"USING ({_IS}) WITH CHECK ({_IS})", "delete": f"USING ({_IS})"}
_WRITTEN = re.compile(r'CREATE POLICY forge_admin_(\w+) ON public\."(\w+)"')


def rules(wanted: list[tuple[str, str]]) -> str:
    """The migration that gives admins these (table, operation) pairs."""
    return LIST + "".join(f'\nGRANT {op.upper()} ON public."{table}" TO authenticated;\n'
                          f'CREATE POLICY forge_admin_{op} ON public."{table}" FOR {op.upper()} TO authenticated {_RULE[op]};\n' for table, op in wanted)


def write(sandbox) -> None:
    """Bring the site's admin migration up to date with its tables and its access matrix. A saved one is never touched: what came
    later goes into a new file.
    shortcut: a right taken away from admins later is not removed here (that needs DROP POLICY); the access checks then report it."""
    matrix, model = access_matrix.of_site(sandbox.root)
    if not (matrix and model and model.content):
        return
    saved = set(sandbox.git("ls-tree", "-r", "--name-only", "HEAD", FOLDER).output.split())
    files = {}
    for rel in sandbox.list_files():
        if rel.startswith(FOLDER) and rel.endswith(".sql"):
            if rel.endswith(END) and rel not in saved:
                sandbox.path(rel).unlink()
            else:
                files[rel.removeprefix(FOLDER)] = sandbox.read_file(rel)
    made = set().union(*(sql_safety.created_tables(text) for text in files.values()))
    done = {(table, op) for name, text in files.items() if name.endswith(END) for op, table in _WRITTEN.findall(text)}
    wanted = [(entry.table, op) for entry in matrix.tables if entry.table in made for op in access_matrix.allowed_ops(entry, "admin")]
    if wanted := [pair for pair in wanted if pair not in done]:
        newest = max((int(name[:14]) for name in files if re.match(r"\d{14}_", name)), default=20000101000000)
        sandbox.write_file(f"{FOLDER}{newest + 1}{END}", rules(wanted))


# ---------------------------------------------------------------- the admin page
PAGE = settings.TEMPLATE.with_name("admin")
TABLES, WORDS = "src/admin/tables.json", "src/admin/words.json"
_KINDS = {"bool": "bool", "int2": "integer", "int4": "integer", "int8": "integer", "numeric": "number", "float4": "number", "float8": "number",
          "date": "date", "time": "time", "timestamptz": "datetime", "timestamp": "local", "json": "json", "jsonb": "json", "text": "", "varchar": "", "bpchar": "", "citext": ""}
_IMAGE = re.compile(r"image|photo|picture|logo|avatar|thumbnail", re.I)
_LONG = re.compile(r"description|text|notes?$|body|content|message|bio|comment|answer|address|summary", re.I)
_TITLE = re.compile(r"(\w+_)?(name|title|label|question|subject)|email|day", re.I)
_PLACE = re.compile(r"(sort|display)?_?(order|position|rank)", re.I)
_SHOWN = re.compile(r"(is_)?(active|available|visible|published|enabled|shown|listed|live)", re.I)
_LITERAL = re.compile(r"'((?:[^']|'')*)'(?:::[\w \"]+(?:\(\d+\))?)?|\(?(-?\d+(?:\.\d+)?)\)?(?:::\w+)?|(true|false)")
_ONE_OF = re.compile(r"CHECK \(+\"?\w+\"?\)?(?:::\w+)? = ANY \(+ARRAY\[((?:'(?:[^']|'')*'(?:::[\w ]+)?(?:, )?)+)\][\w: \[\]()]*\)")
_COLUMNS = """SELECT c.table_name, c.column_name, c.udt_name, c.is_nullable = 'YES', c.column_default,
  c.is_generated = 'ALWAYS' OR c.is_identity = 'YES',
  CASE WHEN c.udt_name = 'numeric' THEN c.numeric_scale::int END,
  (SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder) FROM pg_enum e WHERE e.enumtypid = to_regtype(quote_ident(c.udt_schema) || '.' || quote_ident(c.udt_name)))
  FROM information_schema.columns c WHERE c.table_schema = 'public' ORDER BY c.table_name, c.ordinal_position"""
_RULES = """SELECT t.relname, k.contype::text, (SELECT array_agg(a.attname::text ORDER BY p.n) FROM unnest(k.conkey) WITH ORDINALITY p(num, n)
    JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = p.num), pg_get_constraintdef(k.oid), k.confrelid::regclass::text, f.relname,
  (SELECT a.attname::text FROM pg_attribute a WHERE a.attrelid = k.confrelid AND a.attnum = k.confkey[1]), k.confdeltype::text
  FROM pg_constraint k JOIN pg_class t ON t.oid = k.conrelid LEFT JOIN pg_class f ON f.oid = k.confrelid
  WHERE k.connamespace = 'public'::regnamespace"""


def _plain(name: str) -> str:
    """menu_items -> Menu items, is_available -> Available, category_id -> Category, image_url -> Image."""
    text = re.sub(r"^is_(?=.)|(?<=.)_(id|url)$", "", name).replace("_", " ").strip() or name
    return text[0].upper() + text[1:]


def describe(conn, matrix: access_matrix.AccessMatrix, model: access_matrix.DataModel) -> list[dict]:
    """What the admin page needs to know about each table an admin may see, read from the real database. In the matrix's order."""
    if not model.content:
        return []
    columns: dict[str, list[tuple]] = {}
    for table, *column in conn.execute(_COLUMNS).fetchall():
        columns.setdefault(table, []).append(tuple(column))
    keys, refs, choices, goes_too = {}, {}, {}, {}
    for table, kind, names, text, target, target_name, target_column, on_delete in conn.execute(_RULES).fetchall():
        if kind == "p":
            keys[table] = names
        elif kind == "f" and len(names) == 1:
            refs[table, names[0]] = (target, target_name, target_column)
        elif kind == "c" and len(names) == 1 and (found := _ONE_OF.fullmatch(text)):
            choices[table, names[0]] = [v.replace("''", "'") for v in re.findall(r"'((?:[^']|'')*)'", found[1])]
        if kind == "f" and on_delete == "c" and target != "auth.users":
            goes_too.setdefault(target_name, set()).add(table)
    people = {t.name: t.owner_column for t in model.tables}
    out = []
    for entry in matrix.tables:
        ops, key = access_matrix.allowed_ops(entry, "admin"), keys.get(entry.table, [])
        if "select" not in ops or entry.table not in columns:
            continue
        found = []
        for name, udt, nullable, default, made, decimals, enum in columns[entry.table]:
            target, target_name, target_column = refs.get((entry.table, name), ("", "", ""))
            literal = _LITERAL.fullmatch(default or "")
            kind = "list" if udt.startswith("_") else _KINDS.get(udt, "other") or ("image" if _IMAGE.search(name) else "long" if _LONG.search(name) else "text")
            person = target == "auth.users" or name == people.get(entry.table)
            # filled: the database has a value of its own when none is sent. auto: nobody types it (an id, the time it was added)
            column = {"name": name, "kind": "person" if person else kind, "nullable": nullable, "filled": bool(default or made),
                      "auto": bool(made or default and not literal and (name in key or kind in ("datetime", "local")))}
            if literal:
                column["default"] = next(g for g in literal.groups() if g is not None).replace("''", "'")
            if decimals:
                column["decimals"] = decimals
            if options := enum or choices.get((entry.table, name)):
                column["options"] = options
            if target_name and not person:
                column["ref"] = {"table": target_name, "column": target_column}
            found.append(column)
        plain = [c["name"] for c in found if c["kind"] in ("text", "long") and not c["auto"] and not {"options", "ref"} & set(c)]
        title = next((n for n in plain if _TITLE.fullmatch(n)), plain[0] if plain else None)
        order = ([[c["name"], False] for c in found if c["auto"] and c["kind"] in ("datetime", "local")][:1]
                 or [[c["name"], True] for c in found if c["kind"] == "integer" and _PLACE.fullmatch(c["name"])][:1] or ([[title, True]] if title else []))
        out.append({"name": entry.table, "ops": ops, "key": key, "title": title, "order": order + [[k, True] for k in key if [k, True] not in order],
                    "hide": next((c["name"] for c in found if c["kind"] == "bool" and _SHOWN.fullmatch(c["name"])), None),
                    "goes_too": sorted(goes_too.get(entry.table, set()) - {entry.table}), "columns": found})
    return out


def write_page(sandbox, tables: list[dict]) -> None:
    """Put the admin page in the site, in its newest form. The words in words.json that somebody translated stay."""
    def write(rel: str, text: str) -> None:
        if not sandbox.path(rel).is_file() or sandbox.read_file(rel) != text:
            sandbox.write_file(rel, text, protected_ok=True)
    if not tables and not sandbox.path(TABLES).is_file():
        return
    for item in PAGE.rglob("*.tsx"):
        write(item.relative_to(PAGE).as_posix(), item.read_text(encoding="utf-8"))
    write(TABLES, json.dumps(tables, indent=1, ensure_ascii=False) + "\n")
    words = json.loads((PAGE / WORDS).read_text(encoding="utf-8"))
    try:
        now = json.loads(sandbox.read_file(WORDS)) if sandbox.path(WORDS).is_file() else {}
    except ValueError:
        return                                         # the type check says what is wrong in it
    now = now if isinstance(now, dict) else {}
    names = {}
    for table in tables:
        names[table["name"]] = _plain(table["name"])
        for other in table["goes_too"]:
            names.setdefault(other, _plain(other))
        for column in table["columns"]:
            if column["kind"] != "person":
                names[f"{table['name']}.{column['name']}"] = _plain(column["name"])
                names |= {f"{table['name']}.{column['name']}.{option}": _plain(option) for option in column.get("options", [])}
    def kept(standard: dict, mine) -> dict:
        mine = mine if isinstance(mine, dict) else {}
        return {k: mine[k] if isinstance(mine.get(k), str) and mine[k].strip() else v for k, v in standard.items()}
    write(WORDS, json.dumps({**kept({k: v for k, v in words.items() if k != "names"}, now), "names": kept(names, now.get("names"))}, indent=1, ensure_ascii=False) + "\n")


def has_page(root) -> bool:
    """The site has an admin page with something on it."""
    try:
        return bool(json.loads((root / TABLES).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return False
