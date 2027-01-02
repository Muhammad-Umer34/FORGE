"""
The access matrix: for every table, what each kind of person may do (see, add, change, delete).

The Planner writes it, the site owner reads it in plain words, the Reviewer checks policies against it, and
the authorisation replay (access_replay.py) turns it into real requests. No AI in this module.
"""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

Rule = Literal["allow", "deny"]
ACTORS = ("anon", "owner", "other_user", "admin")
OPS = ("select", "insert", "update", "delete")
REPLAY_ACTORS = {"anon": "anon", "user_a_own": "owner", "user_b_on_a": "other_user"}

_VERBS = {"select": "see", "insert": "add", "update": "change", "delete": "delete"}


class Column(BaseModel):
    name: str
    type: str
    nullable: bool = True


class Why(BaseModel):
    """Why a page or table is in the plan, kept with the site so the owner can ask later."""
    source: Literal["owner", "followed site", "FORGE"] = "FORGE"
    reason: str = Field("", description="one short sentence for the owner")
    asked: str = Field("", description="only for source owner: the owner's words that ask for it, copied exactly")


class Table(BaseModel):
    name: str
    columns: list[Column] = Field(default_factory=list)
    owner_column: str | None = None  # the column that references auth.users, e.g. "owner_id"
    why: Why = Field(default_factory=Why)


class DataModel(BaseModel):
    tables: list[Table] = Field(default_factory=list)
    content: bool = Field(False, description="leave this false: a program sets it")     # the site starts with rows (supabase/content) and has FORGE's admin rules


class TableAccess(BaseModel):
    """One table's rules. An operation that is not listed is denied."""
    table: str
    anon: dict[str, Rule] = Field(default_factory=dict)
    owner: dict[str, Rule] = Field(default_factory=dict)
    other_user: dict[str, Rule] = Field(default_factory=dict)
    admin: dict[str, Rule] = Field(default_factory=dict)


class AccessMatrix(BaseModel):
    tables: list[TableAccess] = Field(default_factory=list)


@dataclass(frozen=True)
class ReplayCase:
    table: str
    op: str  # one of OPS
    actor: str  # "anon", "user_a_own" (A on A's own rows) or "user_b_on_a" (B on A's rows)
    expect: Rule


def rule_for(access: TableAccess, actor: str, op: str) -> Rule:
    return getattr(access, actor).get(op, "deny")


def allowed_ops(access: TableAccess, actor: str) -> list[str]:
    return [op for op in OPS if rule_for(access, actor, op) == "allow"]


def find_table(matrix: AccessMatrix, table: str) -> TableAccess | None:
    return next((entry for entry in matrix.tables if entry.table == table), None)


def load_matrix(text: str) -> AccessMatrix:
    """Read the YAML form. Anything unexpected raises ValueError with a plain message."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValueError(f"The access matrix is not valid YAML: {error}") from None
    if not isinstance(data, dict) or not isinstance(data.get("tables"), list):
        raise ValueError("The access matrix must have a 'tables' list.")
    entries = []
    for entry in data["tables"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("table"), str) or not entry["table"]:
            raise ValueError("Every entry in the access matrix needs a 'table' name.")
        table = entry["table"]
        rules: dict[str, dict[str, str]] = {}
        for actor, ops in entry.items():
            if actor == "table":
                continue
            if actor not in ACTORS:
                raise ValueError(f"Table '{table}': unknown actor '{actor}'. Use one of: {', '.join(ACTORS)}.")
            if not isinstance(ops, dict):
                raise ValueError(f"Table '{table}': the rules for '{actor}' must be a mapping such as select: allow.")
            for op, rule in ops.items():
                if op not in OPS:
                    raise ValueError(f"Table '{table}': unknown operation '{op}'. Use one of: {', '.join(OPS)}.")
                if rule not in ("allow", "deny"):
                    raise ValueError(f"Table '{table}': {actor}.{op} must be 'allow' or 'deny', not '{rule}'.")
            rules[actor] = dict(ops)
        entries.append(TableAccess(table=table, **rules))
    return AccessMatrix(tables=entries)


def dump_matrix(matrix: AccessMatrix) -> str:
    """Write the YAML form, with every operation spelled out."""
    tables = [
        {"table": entry.table, **{actor: {op: rule_for(entry, actor, op) for op in OPS} for actor in ACTORS}}
        for entry in matrix.tables
    ]
    return yaml.safe_dump({"tables": tables}, sort_keys=False)


def content_tables(matrix: AccessMatrix) -> list[str]:
    """The tables that hold what the site's owner writes (menu, services, opening hours): others read them and nobody but an admin
    changes them. They start with rows. All other tables are filled by visitors and start empty."""
    others = ("anon", "owner", "other_user")
    return [entry.table for entry in matrix.tables
            if any(rule_for(entry, who, "select") == "allow" for who in ("anon", "other_user"))
            and not any(rule_for(entry, who, op) == "allow" for who in others for op in ("insert", "update", "delete"))]


def of_site(root: Path) -> tuple[AccessMatrix | None, DataModel | None]:
    """The site's own plan for its data: its access matrix and its data model, None for a file that is not there."""
    matrix, model = root / "spec" / "access-matrix.yaml", root / "spec" / "data-model.json"
    return (load_matrix(matrix.read_text(encoding="utf-8")) if matrix.is_file() else None,
            DataModel.model_validate(json.loads(model.read_text(encoding="utf-8"))) if model.is_file() else None)


def has_content(root: Path) -> bool:
    """A site of the new kind: its database exists as files, and starts with what its owner writes (`DataModel.content`)."""
    try:
        model = DataModel.model_validate_json((root / "spec" / "data-model.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):                 # not there, or being written just now
        return False
    return model.content and any((root / "supabase" / "migrations").glob("*.sql"))


def can_move(root: Path) -> bool:
    """A site with a database from before supabase/content: what its owner writes is typed in its code, and can move into its tables."""
    try:
        matrix, model = of_site(root)
    except (OSError, ValueError):
        return False
    return bool(matrix and model and not model.content and content_tables(matrix) and any((root / "supabase" / "migrations").glob("*.sql")))


def filled(root: Path) -> list[str]:
    """The tables this site starts with rows in; empty for a site from before supabase/content."""
    matrix, model = of_site(root)
    return content_tables(matrix) if matrix and model and model.content else []


def check_against_model(matrix: AccessMatrix, model: DataModel) -> list[str]:
    """Plain-sentence problems where the matrix and the data model disagree."""
    problems = []
    by_name = {table.name: table for table in model.tables}
    covered = {entry.table for entry in matrix.tables}
    for name in by_name:
        if name not in covered:
            problems.append(f"The table '{name}' has no entry in the access matrix, so nobody knows who may use it.")
    for entry in matrix.tables:
        table = by_name.get(entry.table)
        if table is None:
            problems.append(f"The access matrix mentions '{entry.table}', but the data model has no such table.")
        elif not table.owner_column and any(
            rule_for(entry, "owner", op) != rule_for(entry, "other_user", op) for op in OPS
        ):
            problems.append(
                f"The table '{entry.table}' treats a row's owner differently from other signed-in users, "
                "but it has no owner column to tell them apart."
            )
        elif model.content and table.owner_column and entry.table in content_tables(matrix):
            problems.append(
                f"The table '{entry.table}' is written by the site's owner, so it must be there before anybody signs up. Remove its "
                f"column '{table.owner_column}' and set owner_column to null. If signed-in people add their own rows to it, allow that for owner."
            )
    return problems


def _join(words: list[str], last: str) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {last} {words[-1]}"


def _can(who: str, allowed: list[str], things: str, nothing: str = "") -> str:
    """'Who can see and add things but cannot change or delete them.'"""
    denied = [op for op in OPS if op not in allowed]
    if not allowed:
        return f"{who} cannot see or change {nothing or things}."
    sentence = f"{who} can {_join([_VERBS[op] for op in allowed], 'and')} {things}"
    if denied:
        sentence += f" but cannot {_join([_VERBS[op] for op in denied], 'or')} them"
    return sentence + "."


def plain_words(matrix: AccessMatrix) -> list[str]:
    """One short line per table that a site owner with no technical background can read."""
    lines = []
    for entry in matrix.tables:
        things = entry.table.replace("_", " ")
        owner, other = allowed_ops(entry, "owner"), allowed_ops(entry, "other_user")
        parts = [_can("visitors who are not signed in", allowed_ops(entry, "anon"), things, nothing="anything")]
        if owner == other:
            parts.append(_can("Signed-in users", owner, things))
        else:
            parts.append(_can("You", owner, f"your own {things}"))
            parts.append(_can("Other signed-in users", other, f"your {things}"))
        if allowed_ops(entry, "admin"):
            parts.append(_can("Admins", allowed_ops(entry, "admin"), f"all {things}"))
        lines.append(f"{things.capitalize()}: {' '.join(parts)}")
    return lines


def replay_cases(matrix: AccessMatrix, admin: bool = False) -> list[ReplayCase]:
    """12 real requests per table: each operation as a visitor, as user A on A's rows, as user B on A's rows. With `admin`, 4 more:
    as an admin on A's rows."""
    return [
        ReplayCase(table=entry.table, op=op, actor=actor, expect=rule_for(entry, matrix_actor, op))
        for entry in matrix.tables
        for op in OPS
        for actor, matrix_actor in (REPLAY_ACTORS | ({"admin": "admin"} if admin else {})).items()
    ]
