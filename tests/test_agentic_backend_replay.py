"""The authorisation replay against a fake PostgREST (httpx.MockTransport): no network."""
import json

import httpx
import pytest

from agents.agentic.backend.access_matrix import ReplayCase, load_matrix, replay_cases
from agents.agentic.backend.authz_replay import failures, run_replay

ANON, A_JWT, B_JWT = "anon-key", "jwt-a", "jwt-b"
A_ID, B_ID = "aaaaaaaa-0000-0000-0000-000000000001", "bbbbbbbb-0000-0000-0000-000000000002"
ROW = {"id": 1, "owner_id": A_ID, "body": "hello"}
METHODS = {"select": "GET", "insert": "POST", "update": "PATCH", "delete": "DELETE"}
VERBS = [("select", "read"), ("insert", "add"), ("update", "change"), ("delete", "delete")]
OWNER_ONLY = {(A_JWT, method) for method in METHODS.values()}
MATRIX = load_matrix("""
tables:
  - table: notes
    owner: {select: allow, insert: allow, update: allow, delete: allow}
""")


def _fake_rest(permitted: set[tuple[str, str]], calls: list[httpx.Request]):
    """A PostgREST that lets (token, method) pairs through and hides rows from everyone else, as RLS does."""
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        token = request.headers["Authorization"].removeprefix("Bearer ")
        allowed = (token, request.method) in permitted
        if request.method == "POST":
            if allowed:
                return httpx.Response(201)
            return httpx.Response(401 if token == ANON else 403, json={"code": "42501", "message": "RLS"})
        return httpx.Response(200, json=[ROW] if allowed else [])
    return handle


def _run(cases, permitted=OWNER_ONLY, handler=None, **overrides):
    calls: list[httpx.Request] = []
    client = httpx.Client(transport=httpx.MockTransport(handler or _fake_rest(permitted, calls)))
    arguments = dict(
        rest_url="https://site.example.test/", anon_key=ANON, user_a_jwt=A_JWT, user_b_jwt=B_JWT,
        owner_columns={"notes": "owner_id"}, user_a_id=A_ID, user_b_id=B_ID, sample_rows={"notes": {"body": "hello"}},
        client=client,
    )
    return run_replay(cases, **{**arguments, **overrides}), calls


def test_a_backend_that_matches_the_matrix_passes_every_case():
    cases = replay_cases(MATRIX)
    results, calls = _run(cases)
    assert [result.case for result in results] == cases  # results come back in the order given
    assert len(calls) == 12
    assert all(result.passed for result in results)
    assert failures(results) == []
    assert {r.allowed for r in results if r.case.actor == "user_a_own"} == {True}
    assert {r.allowed for r in results if r.case.actor != "user_a_own"} == {False}


@pytest.mark.parametrize("op, verb", VERBS)
def test_a_leak_to_another_user_fails_that_operation(op, verb):
    results, _ = _run(replay_cases(MATRIX), permitted=OWNER_ONLY | {(B_JWT, METHODS[op])})
    assert failures(results) == [f"notes: another signed-in user could {verb} rows they do not own (expected deny)"]
    (failed,) = [result for result in results if not result.passed]
    assert failed.allowed and failed.case == ReplayCase("notes", op, "user_b_on_a", "deny")


@pytest.mark.parametrize("op, verb", VERBS)
def test_an_owner_who_is_locked_out_fails_that_operation(op, verb):
    results, _ = _run(replay_cases(MATRIX), permitted=OWNER_ONLY - {(A_JWT, METHODS[op])})
    (line,) = failures(results)
    assert line.startswith(f"notes: a signed-in user could not {verb} their own rows (expected allow")


def test_a_visitor_who_can_read_is_reported():
    results, _ = _run(replay_cases(MATRIX), permitted=OWNER_ONLY | {(ANON, "GET")})
    assert failures(results) == ["notes: a visitor who is not signed in could read rows (expected deny)"]


def test_requests_have_the_shape_postgrest_expects():
    actors = ("anon", "user_a_own", "user_b_on_a")
    cases = [ReplayCase("notes", op, actor, "deny") for op in METHODS for actor in actors]
    _, calls = _run(cases)
    sent = {(call.method, call.headers["Authorization"]): call for call in calls}
    assert all(call.headers["apikey"] == ANON for call in calls)
    assert all(call.url.path == "/rest/v1/notes" for call in calls)
    assert set(sent) == {(m, f"Bearer {t}") for m in METHODS.values() for t in (ANON, A_JWT, B_JWT)}

    assert dict(sent["GET", f"Bearer {A_JWT}"].url.params) == {"select": "*"}
    assert dict(sent["GET", f"Bearer {ANON}"].url.params) == {"select": "*"}
    assert dict(sent["GET", f"Bearer {B_JWT}"].url.params) == {"select": "*", "owner_id": f"eq.{A_ID}"}

    assert json.loads(sent["POST", f"Bearer {A_JWT}"].content) == {"body": "hello", "owner_id": A_ID}
    # B tries to add a row that belongs to A.
    assert json.loads(sent["POST", f"Bearer {B_JWT}"].content) == {"body": "hello", "owner_id": A_ID}
    assert json.loads(sent["POST", f"Bearer {ANON}"].content) == {"body": "hello"}

    for method in ("PATCH", "DELETE"):
        for token in (ANON, A_JWT, B_JWT):
            call = sent[method, f"Bearer {token}"]
            assert dict(call.url.params) == {"owner_id": f"eq.{A_ID}"}
            assert call.headers["Prefer"] == "return=representation"
    assert json.loads(sent["PATCH", f"Bearer {A_JWT}"].content) == {"owner_id": A_ID}
    assert json.loads(sent["PATCH", f"Bearer {B_JWT}"].content) == {"owner_id": B_ID}  # B tries to take A's row


def test_deletes_run_last_and_denied_cases_run_before_allowed_ones():
    _, calls = _run(replay_cases(MATRIX))
    order = [(call.method, call.headers["Authorization"].removeprefix("Bearer ")) for call in calls]
    assert [method for method, _ in order[-3:]] == ["DELETE"] * 3
    assert "DELETE" not in [method for method, _ in order[:-3]]
    assert order[-1] == ("DELETE", A_JWT)  # the one delete that should work goes last of all
    others = order[:-3]
    first_allowed = min(index for index, (_, token) in enumerate(others) if token == A_JWT)
    assert all(token == A_JWT for _, token in others[first_allowed:])


def test_a_table_without_an_owner_column_aims_at_rows_like_the_sample():
    cases = [ReplayCase("faqs", op, "anon", "deny") for op in METHODS]
    results, calls = _run(cases, owner_columns={}, sample_rows={"faqs": {"slug": "hours"}})
    sent = {call.method: call for call in calls}
    assert all(result.passed for result in results)
    assert dict(sent["GET"].url.params) == {"select": "*"}
    assert dict(sent["DELETE"].url.params) == dict(sent["PATCH"].url.params) == {"slug": "eq.hours"}
    assert json.loads(sent["PATCH"].content) == {"slug": "hours"}


def test_cases_that_cannot_be_sent_fail_instead_of_passing_as_denied():
    cases = [ReplayCase("faqs", op, "anon", "deny") for op in ("insert", "update", "delete")]
    results, calls = _run(cases, owner_columns={}, sample_rows={})
    assert calls == []
    assert [(r.passed, r.allowed, r.status_code) for r in results] == [(False, False, 0)] * 3
    assert all(line.startswith("faqs: could not check whether a visitor who is not signed in can") for line in
               failures(results))


@pytest.mark.parametrize("response", [
    httpx.Response(404, json={"code": "PGRST205", "message": "Could not find the table"}),
    httpx.Response(500, text="oops"),
    httpx.Response(200, json={"not": "a list"}),
])
def test_an_unclear_answer_fails_the_case_even_when_deny_was_expected(response):
    results, _ = _run([ReplayCase("notes", "select", "anon", "deny")], handler=lambda request: response)
    assert [(r.passed, r.allowed, r.status_code) for r in results] == [(False, False, response.status_code)]
    assert "could not check" in failures(results)[0]


def test_a_permission_error_code_counts_as_denied_whatever_the_status():
    refused = httpx.Response(400, json={"code": "42501", "message": "permission denied for table notes"})
    results, _ = _run([ReplayCase("notes", "update", "anon", "deny")], handler=lambda request: refused)
    assert results[0].passed and not results[0].allowed


def test_no_connection_fails_the_case():
    def down(request):
        raise httpx.ConnectError("connection refused")

    results, _ = _run([ReplayCase("notes", "select", "anon", "deny")], handler=down)
    assert (results[0].passed, results[0].status_code) == (False, 0)
    assert "no answer from the API" in results[0].detail
