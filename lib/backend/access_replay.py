"""
The authorisation replay: send every case of the access matrix to the site's real Supabase REST API (PostgREST)
as a visitor, as user A on A's own rows and as user B on A's rows, and compare what happened with the matrix.

Row Level Security hides rows; it does not raise errors. A user who may not read a table gets "200 OK" with an
empty list, and an update or delete they may not make succeeds on zero rows. So an empty result counts as
denied, and the select, update and delete cases only mean something when the database is seeded with rows owned
by user A: without them every case looks "denied" whatever the policies say. (mutations.py proves the replay is
not vacuous.)

Any other answer (table not found, bad request, server error, no connection) is neither allowed nor denied: the
case fails and says why, so a broken setup cannot pass as "everything is denied".
"""
from dataclasses import dataclass

import httpx

from lib.backend.access_matrix import ReplayCase

_WHO = {
    "anon": "a visitor who is not signed in",
    "user_a_own": "a signed-in user",
    "user_b_on_a": "another signed-in user",
    "admin": "an admin",
}
_ROWS = {"anon": "rows", "user_a_own": "their own rows", "user_b_on_a": "rows they do not own", "admin": "other people's rows"}
_VERBS = {"select": "read", "insert": "add", "update": "change", "delete": "delete"}


@dataclass(frozen=True)
class ReplayResult:
    case: ReplayCase
    status_code: int  # 0 when no response arrived
    allowed: bool
    passed: bool
    detail: str


def _order(case: ReplayCase) -> tuple[bool, bool]:
    """Deletes last, and cases expected to be denied before those expected to be allowed."""
    return case.op == "delete", case.expect == "allow"


def _verdict(op: str, response: httpx.Response) -> tuple[bool | None, str]:
    """(allowed, detail). allowed is None when the answer is neither a clear yes nor a clear no."""
    try:
        body = response.json()
    except ValueError:
        body = None
    status = response.status_code
    if status in (401, 403) or (isinstance(body, dict) and body.get("code") == "42501"):
        return False, f"refused ({status})"
    if op == "insert" and isinstance(body, dict) and body.get("code") == "23505":
        return True, "the row was accepted (it only clashed with an existing one)"
    if op == "insert" and status == 201:
        return True, "row added"
    if op != "insert" and status == 200 and isinstance(body, list):
        return bool(body), f"{len(body)} row(s)"
    message = body.get("message", "") if isinstance(body, dict) else ""
    return None, f"unexpected answer {status} {message}".strip()


def run_replay(
    cases: list[ReplayCase],
    rest_url: str,
    anon_key: str,
    user_a_jwt: str,
    user_b_jwt: str,
    owner_columns: dict[str, str],
    user_a_id: str,
    sample_rows: dict[str, dict],
    client: httpx.Client | None = None,
    user_b_id: str = "",
) -> list[ReplayResult]:
    """Run the cases against {rest_url}/rest/v1. Results come back in the order the cases were given."""
    tokens = {"anon": anon_key, "user_a_own": user_a_jwt, "user_b_on_a": user_b_jwt}
    own_ids = {"anon": None, "user_a_own": user_a_id, "user_b_on_a": user_b_id or None}
    http = client or httpx.Client(timeout=30)

    def send(case: ReplayCase) -> httpx.Response | str:
        owner_column = owner_columns.get(case.table)
        sample = dict(sample_rows.get(case.table) or {})
        headers = {"apikey": anon_key, "Authorization": f"Bearer {tokens[case.actor]}"}
        url = f"{rest_url.rstrip('/')}/rest/v1/{case.table}"
        if case.op == "select":
            scope = {owner_column: f"eq.{user_a_id}"} if owner_column and case.actor == "user_b_on_a" else {}
            return http.get(url, params={"select": "*", **scope}, headers=headers)
        if case.op == "insert":
            if not sample:
                return "no sample row to insert"
            if owner_column and case.actor != "anon":  # B tries to add a row that belongs to A
                sample[owner_column] = user_a_id
            return http.post(url, json=sample, headers={**headers, "Prefer": "return=minimal"})
        # Update and delete always aim at A's rows. Tables without an owner column aim at rows like the sample.
        target = {owner_column: f"eq.{user_a_id}"} if owner_column else {k: f"eq.{v}" for k, v in sample.items() if isinstance(v, (str, int))}
        if not target:
            return "no owner column and no sample row, so there is no row to aim at"
        headers["Prefer"] = "return=representation"
        if case.op == "delete":
            return http.delete(url, params=target, headers=headers)
        # The owner column is set to the actor's own id: nothing changes for A, and B is caught taking A's row.
        body = {owner_column: own_ids[case.actor] or user_a_id} if owner_column else sample
        return http.patch(url, params=target, json=body, headers=headers)

    def run(case: ReplayCase) -> ReplayResult:
        try:
            answer = send(case)
        except httpx.HTTPError as error:
            answer = f"no answer from the API: {error}"
        if isinstance(answer, str):
            return ReplayResult(case=case, status_code=0, allowed=False, passed=False, detail=answer)
        allowed, detail = _verdict(case.op, answer)
        passed = allowed is not None and allowed == (case.expect == "allow")
        return ReplayResult(case, answer.status_code, bool(allowed), passed, detail)

    try:
        done = {index: run(case) for index, case in sorted(enumerate(cases), key=lambda item: _order(item[1]))}
    finally:
        if client is None:
            http.close()
    return [done[index] for index in range(len(cases))]


def failures(results: list[ReplayResult]) -> list[str]:
    """One plain sentence per case that did not go the way the access matrix says."""
    lines = []
    for result in results:
        if result.passed:
            continue
        case = result.case
        who, verb, rows = _WHO[case.actor], _VERBS[case.op], _ROWS[case.actor]
        if result.allowed:
            lines.append(f"{case.table}: {who} could {verb} {rows} (expected deny)")
        elif case.expect == "allow":
            lines.append(f"{case.table}: {who} could not {verb} {rows} (expected allow; the API said: {result.detail})")
        else:  # expected deny and not allowed, yet failed: the answer was not a clear refusal
            lines.append(f"{case.table}: could not check whether {who} can {verb} {rows}: {result.detail}")
    return lines
