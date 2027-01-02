"""
Rows of the site's database that are also typed into its code (plans/data-plan.md, part A, step 6).

Such a copy stays as it was when the owner changes a price, and hides that the database did not answer. The program compares the rows a site
starts with to the texts in src/. A long text, a phone number or an email address counts on its own. A short one ("Soup") can be there
by chance, so it counts only when another row of the same list is in the same place.
"""
import html
import json
import re

from psycopg import sql

from lib.agents import codemap

LONG = 25                              # characters that nobody types twice by chance
Texts = dict[tuple[str, str], list[str]]           # (table, column) -> what its rows say


def texts(conn, tables: list[str]) -> Texts:
    """The written columns of these tables. Addresses of pictures are left out: a page may use the same picture."""
    found: Texts = {}
    for table in tables:
        columns = [name for (name,) in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s "
            "AND udt_name IN ('text', 'varchar', 'bpchar', 'citext') ORDER BY ordinal_position", (table,)).fetchall()]
        for column in columns:
            values = [v for (v,) in conn.execute(sql.SQL("SELECT {c}::text FROM {t} WHERE {c} IS NOT NULL LIMIT 1000").format(
                c=sql.Identifier(column), t=sql.Identifier("public", table))).fetchall()]
            found[table, column] = [v for v in values if not re.match(r"/|https?://", v)]
    return found


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def find(rows: Texts, pieces: list[str]) -> dict[str, list[int]]:
    """{'"Soup", "Bread" of dishes': the pieces they are in}. `pieces`: the texts of one file, or the lines of one page."""
    said = [(n, _plain(p), _digits(p)) for n, p in enumerate(pieces) if p.strip()]
    found: dict[str, list[int]] = {}
    for (table, _), values in rows.items():
        hits: dict[str, int] = {}
        for value in dict.fromkeys(values):
            plain, digits = _plain(value), _digits(value)
            phone = len(digits) >= 7 and not re.search(r"[^\W\d_]", value)
            own = len(plain) >= LONG or "@" in plain or phone
            at = next((n for n, text, numbers in said if (phone and digits in numbers) or (plain in text if own else plain == text)), None)
            if at is not None and own:
                found[f'"{value[:60]}" of {table}'] = [at]
            elif at is not None and len(plain) > 2:
                hits[value] = at
        # A value that several rows share is a kind ("starter"), not a row's own text.
        if len(hits) > 1 and len(set(values)) == len(values):
            found[", ".join(f'"{v[:40]}"' for v in list(hits)[:3]) + f" of {table}"] = list(hits.values())
    return found


_LOOKED_UP = ("switch_case", "binary_expression", "literal_type", "import_statement")       # compared with, not shown


def _pieces(rel: str, text: str) -> list[tuple[str, int]]:
    """Every text in a file that a page can show, with its line."""
    if rel.endswith(".json"):
        found = []
        def walk(value) -> None:
            if isinstance(value, str):
                found.append((value, 1))
            elif isinstance(value, (list, dict)):
                for item in value.values() if isinstance(value, dict) else value:
                    walk(item)
        try:
            walk(json.loads(text))
        except ValueError:
            pass                                                   # the build says so
        return found
    pieces = []
    language = codemap._TS if rel.endswith(".ts") else codemap._TSX
    for node in codemap._walk(codemap.tree_sitter.Parser(language).parse(text.encode()).root_node):
        up = node.parent
        if node.type == "jsx_text":
            pieces.append((html.unescape(codemap._text(node)), node.start_point[0] + 1))
        elif node.type in ("string", "template_string") and up is not None and up.type not in _LOOKED_UP \
                and not (up.type == "pair" and up.child_by_field_name("key") == node):
            pieces.append((re.sub(r"\\(.)", r"\1", codemap._text(node)[1:-1]), node.start_point[0] + 1))
    return pieces


def in_code(sandbox, rows: Texts) -> list[tuple[str, int, str]]:
    """(file, line, what is copied) for the site's own code."""
    found = []
    for rel in sandbox.list_files() if any(rows.values()) else ():
        if rel.startswith("src/") and rel.endswith((*codemap._CODE, ".json")) and not rel.startswith(codemap._STOCK):
            pieces = _pieces(rel, sandbox.read_file(rel))
            found += [(rel, pieces[at[0]][1], what) for what, at in find(rows, [text for text, _ in pieces]).items()]
    return found
