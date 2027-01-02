"""
Program checks on migration SQL: destructive statements, the migration file rules, and edits to old migrations.

This is pattern matching, not a SQL parser. Comments and quoted strings are blanked before matching, statements
are split on ';' outside dollar-quoted blocks, and the statements inside a dollar-quoted body (a function or a
DO block, which does run) are checked one by one as well.
"""
import re
from dataclasses import dataclass

_NOISE = re.compile(r"--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'", re.S)
_DOLLAR_TAG = re.compile(r"\$[A-Za-z_]*\$")
_FLAGS = re.I | re.S
_NAME = r'[\w."]+'

_ALTER_DROP = re.compile(
    r"\bALTER\s+TABLE\b.*?\bDROP\s+(?!CONSTRAINT\b|DEFAULT\b|NOT\s+NULL\b|IDENTITY\b|EXPRESSION\b)", _FLAGS)
_ALTER_TABLE = re.compile(r"\bALTER\s+TABLE\b", _FLAGS)
_DROP = re.compile(r"\bDROP\s+\w+", _FLAGS)
_TRUNCATE = re.compile(r"\bTRUNCATE\b", _FLAGS)
_GRANT_OR_REVOKE = re.compile(r"\b(GRANT|REVOKE)\b", _FLAGS)
_DISABLE_RLS = re.compile(r"\bALTER\s+TABLE\b.*?\bDISABLE\s+ROW\s+LEVEL\s+SECURITY\b", _FLAGS)
_GRANT_TO = re.compile(r"\bGRANT\b.*\bTO\s+(.+)", _FLAGS)
_DELETE = re.compile(r"\bDELETE\s+FROM\b", _FLAGS)
_UPDATE = re.compile(rf"\bUPDATE\s+(?:ONLY\s+)?{_NAME}(?:\s+(?:AS\s+)?(?!SET\b)\w+)?\s+SET\b", _FLAGS)
_WHERE = re.compile(r"\bWHERE\b", _FLAGS)

_MIGRATION_NAME = re.compile(r"\d{14}_[a-z0-9]+(?:_[a-z0-9]+)*\.sql")
_TRANSACTION = re.compile(r"\s*(BEGIN|COMMIT|ROLLBACK|START\s+TRANSACTION)\b", _FLAGS)
_CREATE_TABLE = re.compile(
    rf"\bCREATE\s+(?:(?:GLOBAL\s+|LOCAL\s+)?TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\s+(IF\s+NOT\s+EXISTS\s+)?({_NAME})",
    _FLAGS)
_ENABLE_RLS = re.compile(
    rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?({_NAME})\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY\b", _FLAGS)


@dataclass(frozen=True)
class Finding:
    kind: str
    statement: str
    line: int


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def strip_noise(sql: str) -> str:
    """The SQL with comments and single-quoted strings blanked out. Same length, same line breaks."""
    # shortcut: E'..\'..' escapes and nested block comments are not understood; use a real SQL parser if they matter.
    out, pos = [], 0
    while pos < len(sql):
        noise, tag = _NOISE.search(sql, pos), _DOLLAR_TAG.search(sql, pos)
        if tag and (not noise or tag.start() < noise.start()):  # a dollar-quoted body is kept: it may hold code
            close = sql.find(tag.group(), tag.end())
            body_end = len(sql) if close < 0 else close
            out.append(sql[pos:tag.end()] + strip_noise(sql[tag.end():body_end]))
            pos = body_end
            if close >= 0:
                out.append(tag.group())
                pos += len(tag.group())
        elif noise:
            out.append(sql[pos:noise.start()] + _blank(noise.group()))
            pos = noise.end()
        else:
            break
    return "".join(out) + sql[pos:]


def dollar_bodies(clean: str) -> list[tuple[int, int, int, int]]:
    """(tag start, body start, body end, closing tag end) of each outermost dollar-quoted block."""
    spans, pos = [], 0
    while tag := _DOLLAR_TAG.search(clean, pos):
        close = clean.find(tag.group(), tag.end())
        body_end = len(clean) if close < 0 else close
        pos = min(len(clean), body_end + len(tag.group()))
        spans.append((tag.start(), tag.end(), body_end, pos))
    return spans


def statements(clean: str) -> list[tuple[str, int]]:
    """(statement, offset) for each statement, split on ';' outside dollar-quoted blocks. Blank ones are dropped."""
    bodies = dollar_bodies(clean)
    cuts = [i for i, char in enumerate(clean) if char == ";" and not any(a <= i < d for a, _, _, d in bodies)]
    found, start = [], 0
    for cut in [*cuts, len(clean)]:
        if clean[start:cut].strip():
            found.append((clean[start:cut], start))
        start = cut + 1
    return found


def without_bodies(clean: str) -> str:
    """The text with every dollar-quoted block blanked out, tags included."""
    for start, _, _, end in dollar_bodies(clean):
        clean = clean[:start] + _blank(clean[start:end]) + clean[end:]
    return clean


def _units(clean: str, offset: int = 0) -> list[tuple[str, int]]:
    """Every statement to check: top-level statements (bodies blanked) and the statements inside each body."""
    units = []
    for text, start in statements(clean):
        units.append((without_bodies(text), offset + start))
        for _, body_start, body_end, _ in dollar_bodies(text):
            units.extend(_units(text[body_start:body_end], offset + start + body_start))
    return sorted(units, key=lambda unit: unit[1])


def _granted_roles(unit: str) -> set[str]:
    match = _GRANT_TO.search(unit)
    if not match:
        return set()
    roles = re.split(r"\b(?:WITH|GRANTED)\b", match.group(1), flags=re.I)[0]
    return {re.sub(r"^GROUP\s+", "", role.strip(), flags=re.I).strip('"').lower() for role in roles.split(",")}


_PLAIN_GRANT = re.compile(r"^\s*GRANT\s+(.+?)\s+ON\s+(?:TABLE\s+)?(.+?)\s+TO\s", _FLAGS)


def plain_grant(statement: str) -> tuple[set[str], set[str]] | None:
    """The operations and the tables of `GRANT select, insert ON [TABLE] a, b TO ...`. None for every other shape
    (ALL, ALL TABLES IN SCHEMA, a column list, a sequence, a function): those are never waved through."""
    match = _PLAIN_GRANT.match(statement)
    if not match:
        return None
    ops = {op.strip().lower() for op in match.group(1).split(",")}
    tables = {_table_key(name.strip()) for name in match.group(2).split(",")}
    if not ops <= {"select", "insert", "update", "delete"} or not all(re.fullmatch(r"\w+", t) for t in tables):
        return None
    return ops, tables


def _kinds(unit: str) -> list[str]:
    kinds = []
    if _ALTER_DROP.search(unit):
        kinds.append("drop_column")
    elif _DROP.search(unit) and not _ALTER_TABLE.search(unit):
        kinds.append("drop")
    if _TRUNCATE.search(unit) and not _GRANT_OR_REVOKE.search(unit):
        kinds.append("truncate")
    if _DISABLE_RLS.search(unit):
        kinds.append("disable_rls")
    if _granted_roles(unit) & {"anon", "public"}:
        kinds.append("grant_anon")
    if _DELETE.search(unit) and not _WHERE.search(unit):
        kinds.append("delete_without_where")
    if _UPDATE.search(unit) and not _WHERE.search(unit):
        kinds.append("update_without_where")
    return kinds


def destructive_findings(sql: str) -> list[Finding]:
    """Statements that destroy data or open a table up. Each statement is reported once per kind."""
    findings = []
    for unit, offset in _units(strip_noise(sql)):
        lead = len(unit) - len(unit.lstrip())
        shown = " ".join(sql[offset + lead:offset + len(unit)].split())[:200]
        line = sql.count("\n", 0, offset + lead) + 1
        findings.extend(Finding(kind=kind, statement=shown, line=line) for kind in _kinds(unit))
    return findings


def _table_key(name: str) -> str:
    key = name.replace('"', "").lower()
    return key.removeprefix("public.")


def migration_rule_problems(name: str, sql: str) -> list[str]:
    """Plain-sentence problems where one migration file breaks the migration rules."""
    problems = []
    if not _MIGRATION_NAME.fullmatch(name):
        problems.append(
            f"'{name}' is not a valid migration name. Use a 14-digit timestamp, an underscore and a short "
            "snake_case description, for example 20260101120000_create_notes.sql."
        )
    clean = strip_noise(sql)
    for text, _ in statements(without_bodies(clean)):
        if match := _TRANSACTION.match(text):
            word = " ".join(match.group(1).upper().split())
            problems.append(f"{name}: remove '{word}'. Each migration already runs inside its own transaction.")
    searchable = " ; ".join(unit for unit, _ in _units(clean))
    secured = {_table_key(match.group(1)) for match in _ENABLE_RLS.finditer(searchable)}
    for match in _CREATE_TABLE.finditer(searchable):
        table = match.group(2)
        if not match.group(1):
            problems.append(f"{name}: CREATE TABLE {table} must use IF NOT EXISTS.")
        if _table_key(table) not in secured:
            problems.append(f"{name}: the table {table} is created without ENABLE ROW LEVEL SECURITY in this file.")
    return problems


def created_tables(sql: str) -> set[str]:
    return {_table_key(match.group(2)) for match in _CREATE_TABLE.finditer(strip_noise(sql))}


_ROWS_ONLY = re.compile(r"\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b", _FLAGS)


def content_rule_problems(name: str, sql: str) -> list[str]:
    """Plain-sentence problems where one file of starting rows breaks the rules: it changes rows and nothing else."""
    problems = [] if _MIGRATION_NAME.fullmatch(name) else [
        f"'{name}' is not a valid name. Use a 14-digit timestamp, an underscore and a short description, for example 20260101120001_menu.sql."]
    for text, _ in statements(strip_noise(sql)):
        if text.strip() and not _ROWS_ONLY.match(text):
            problems.append(f"{name}: only INSERT, UPDATE and DELETE are allowed here, not '{' '.join(text.split())[:60]}'. Tables and rules go in supabase/migrations/.")
    return problems + [f"{name}: {f.statement} would change every row: add a WHERE" for f in destructive_findings(sql) if f.kind.endswith("_without_where")]


def changed_old_migrations(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Names of migrations that already existed and were edited or deleted. Old migrations are append-only."""
    def same(a: str, b: str | None) -> bool:
        return b is not None and a.replace("\r\n", "\n") == b.replace("\r\n", "\n")

    return sorted(name for name, text in before.items() if not same(text, after.get(name)))
