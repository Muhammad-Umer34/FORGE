"""
The mutation check: weakened copies of a migration, used to prove the authorisation replay is not vacuous.

Each mutant is the whole migration with ONE security rule loosened. The caller applies a mutant to a scratch
database, runs the replay, and expects it to FAIL. A mutant the replay still passes means the replay (or its
seed rows) cannot see that rule, so a green replay proves less than it seems. No AI here.
"""
import re
from dataclasses import dataclass

from agents.agentic.backend.sql_safety import statements, strip_noise

_FLAGS = re.I | re.S
_POLICY = re.compile(r"\s*(?:CREATE|ALTER)\s+POLICY\s+(\"[^\"]+\"|\w+)\s+ON\s+([\w.\"]+)", _FLAGS)
_CREATE_POLICY = re.compile(r"\s*CREATE\s+POLICY\b", _FLAGS)
_ENABLE_RLS = re.compile(
    r"\s*ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?([\w.\"]+)\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY\b", _FLAGS)
_CLAUSES = {
    "using_true": ("USING", re.compile(r"\bUSING\s*\(", _FLAGS)),
    "check_true": ("WITH CHECK", re.compile(r"\bWITH\s+CHECK\s*\(", _FLAGS)),
}
_UID = r"auth\s*\.\s*uid\s*\(\s*\)"
_EQUALS = r"(?<![<>!=:])=(?![=>])"
_UID_EQUALS = (
    re.compile(rf"{_UID}\s*\)?\s*({_EQUALS})", _FLAGS),  # auth.uid() = col, (select auth.uid()) = col
    re.compile(rf"({_EQUALS})\s*\(?\s*(?:SELECT\s+)?{_UID}", _FLAGS),  # col = auth.uid(), col = (select auth.uid())
)


@dataclass(frozen=True)
class Mutant:
    kind: str
    description: str
    sql: str


def _closing_paren(text: str, opened: int) -> int:
    """Index of the ')' that closes the '(' at `opened`, or -1."""
    depth = 0
    for index in range(opened, len(text)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if depth == 0:
            return index
    return -1


def _line(sql: str, offset: int) -> int:
    return sql.count("\n", 0, offset) + 1


def _without(sql: str, start: int, end: int) -> str:
    """The SQL with one statement removed, its ';' included."""
    end = end + 1 if sql[end:end + 1] == ";" else end
    return sql[:start] + sql[end:]


def policy_mutants(sql: str) -> list[Mutant]:
    """Every single-change weakening of the migration: one mutant per place of each kind."""
    clean = strip_noise(sql)  # same length as sql, so offsets found here are valid there
    mutants = []
    for text, start in statements(clean):
        end = start + len(text)
        policy = _POLICY.match(text)
        if policy:
            name = f"policy {policy.group(1)} on {policy.group(2)}"
            for kind, (label, pattern) in _CLAUSES.items():
                for clause in pattern.finditer(text):
                    opened = start + clause.end() - 1
                    closed = _closing_paren(clean, opened)
                    if closed < 0 or clean[opened + 1:closed].strip().lower() == "true":
                        continue
                    mutants.append(Mutant(kind, f"{name}: {label} now lets every row through",
                                          f"{sql[:opened + 1]}true{sql[closed:]}"))
            if _CREATE_POLICY.match(text):
                mutants.append(Mutant("drop_policy", f"{name}: removed", _without(sql, start, end)))
        elif table := _ENABLE_RLS.match(text):
            mutants.append(Mutant("disable_rls", f"Row Level Security is never enabled on {table.group(1)}",
                                  _without(sql, start, end)))
    sites = sorted({match.start(1) for pattern in _UID_EQUALS for match in pattern.finditer(clean)})
    mutants.extend(
        Mutant("flip_uid", f"line {_line(sql, site)}: the auth.uid() comparison now matches everyone except the owner",
               f"{sql[:site]}<>{sql[site + 1:]}")
        for site in sites
    )
    return mutants
