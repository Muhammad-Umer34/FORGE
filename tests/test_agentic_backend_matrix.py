"""The access matrix: reading and writing it, checking it against the data model, plain words, replay cases."""
import pytest

from agents.agentic.backend.access_matrix import (
    Column, DataModel, ReplayCase, Table, check_against_model, dump_matrix, load_matrix, plain_words, replay_cases,
    rule_for,
)

NOTES = """
tables:
  - table: notes
    anon: {select: deny}
    owner: {select: allow, insert: allow, update: allow, delete: allow}
    other_user: {select: deny}
    admin: {select: allow}
"""


def _model(owner_column="owner_id") -> DataModel:
    columns = [Column(name="id", type="uuid", nullable=False), Column(name="body", type="text")]
    return DataModel(tables=[Table(name="notes", columns=columns, owner_column=owner_column)])


def test_load_reads_rules_and_missing_operations_are_denied():
    entry = load_matrix(NOTES).tables[0]
    assert entry.table == "notes"
    assert rule_for(entry, "owner", "delete") == "allow"
    assert rule_for(entry, "anon", "insert") == "deny"
    assert rule_for(entry, "admin", "update") == "deny"


def test_dump_and_load_round_trip():
    matrix = load_matrix(NOTES)
    again = load_matrix(dump_matrix(matrix))
    assert replay_cases(again) == replay_cases(matrix)
    assert "other_user" in dump_matrix(matrix)


@pytest.mark.parametrize("text, words", [
    ("tables:\n  - table: notes\n    stranger: {select: allow}\n", "unknown actor 'stranger'"),
    ("tables:\n  - table: notes\n    anon: {upsert: allow}\n", "unknown operation 'upsert'"),
    ("tables:\n  - table: notes\n    anon: {select: maybe}\n", "'allow' or 'deny'"),
    ("tables:\n  - anon: {select: allow}\n", "needs a 'table' name"),
    ("notes: []\n", "'tables' list"),
    ("tables: [", "not valid YAML"),
])
def test_load_rejects_bad_input_in_plain_words(text, words):
    with pytest.raises(ValueError, match=words):
        load_matrix(text)


def test_check_against_model_finds_nothing_when_they_agree():
    assert check_against_model(load_matrix(NOTES), _model()) == []


def test_check_against_model_reports_each_disagreement():
    matrix = load_matrix(NOTES + "  - table: ghosts\n    anon: {select: allow}\n")
    model = _model(owner_column=None)
    model.tables.append(Table(name="orders"))
    problems = check_against_model(matrix, model)
    assert len(problems) == 3
    assert any("'orders' has no entry" in p for p in problems)
    assert any("'ghosts'" in p and "no such table" in p for p in problems)
    assert any("'notes'" in p and "no owner column" in p for p in problems)


def test_plain_words_for_a_private_table():
    assert plain_words(load_matrix(NOTES)) == [
        "Notes: visitors who are not signed in cannot see or change anything. "
        "You can see, add, change and delete your own notes. "
        "Other signed-in users cannot see or change your notes. "
        "Admins can see all notes but cannot add, change or delete them."
    ]


def test_plain_words_for_a_public_read_only_table():
    text = "tables:\n  - table: menu_items\n    anon: {select: allow}\n    owner: {select: allow}\n" \
           "    other_user: {select: allow}\n"
    assert plain_words(load_matrix(text)) == [
        "Menu items: visitors who are not signed in can see menu items but cannot add, change or delete them. "
        "Signed-in users can see menu items but cannot add, change or delete them."
    ]


def test_replay_cases_are_twelve_per_table_and_follow_the_matrix():
    cases = replay_cases(load_matrix(NOTES))
    assert len(cases) == 12
    assert {case.actor for case in cases} == {"anon", "user_a_own", "user_b_on_a"}
    assert ReplayCase("notes", "delete", "user_a_own", "allow") in cases
    assert ReplayCase("notes", "select", "user_b_on_a", "deny") in cases
    assert all(case.expect == "deny" for case in cases if case.actor != "user_a_own")
