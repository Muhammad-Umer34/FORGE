"""Slot booking on a real PostgreSQL (D-344): the visitor picks a day, then one of that day's free slots. A slot is
gone only when every still-open combination of the other choices is booked, for any number of choices."""
import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import psycopg
import pytest

from agents.database_generator import provision
from agents.database_generator.slots import slot_pick_contract, slot_pick_entities
from agents.planning import data_patterns as dp
from backend.core.config import settings
from backend.services import site_data
from backend.services.site_data import SiteDataError, Storage
from pg_support import migrate_test_database, requires_db

TZ = ZoneInfo("Asia/Karachi")


def _url() -> str:
    return provision.plain_url(settings.TEST_DATABASE_URL or "")


def test_the_recipe_in_slot_mode_has_no_times_on_the_booking_and_no_working_hours():
    entities, problems = dp.expand([{"pattern": "appointments", "switches": {"time_style": "slots"}}])
    by = {e.name: e for e in entities}
    assert problems == [] and "working_hours" not in by and "days_off" not in by
    assert {f.name for f in by["appointments"].fields} >= {"slot_id", "staff_id"}
    assert not {"start_at", "end_at"} & {f.name for f in by["appointments"].fields}
    pick = slot_pick_entities(entities, "appointments")
    assert pick["field"] == "slot_id" and pick["target"] == "slots" and pick["others"] == ["staff_id"]
    assert slot_pick_entities(dp.expand([{"pattern": "appointments"}])[0], "appointments") is None


@pytest.fixture(scope="module")
def site():
    migrate_test_database()
    site_data.use_pool(None)
    site_data.pool(_url())
    with psycopg.connect(_url(), autocommit=True) as conn:
        user = conn.execute("INSERT INTO users (email, password_hash, display_name) VALUES (%s, 'x', 'T') RETURNING id",
                            (f"t{uuid.uuid4().hex[:8]}@example.com",)).fetchone()[0]
        project = str(conn.execute("INSERT INTO projects (owner_id, name) VALUES (%s, 'Slots') RETURNING id",
                                   (user,)).fetchone()[0])
    entities, _ = dp.expand([{"pattern": "appointments", "switches": {"time_style": "slots", "lead_time": "none"},
                              "names": {"staff": "instructors"}}])
    made = provision.provision(entities, _url(), project)
    provision.register(_url(), project, made, "req_slots")
    storage = Storage(project, made["schema"], made["role"], made["contract"])
    yield storage
    provision.drop(_url(), project)
    with psycopg.connect(_url(), autocommit=True) as conn:
        conn.execute("DELETE FROM users WHERE id = %s", (user,))
    site_data.pool().close()
    site_data.use_pool(None)


def _day() -> datetime:
    day = datetime.now(TZ).date() + timedelta(days=9)
    return datetime.combine(day, time(0), TZ)


def _owner_adds(storage, table, **values):
    cols = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    with psycopg.connect(_url(), autocommit=True) as conn:
        return str(conn.execute(f"INSERT INTO {storage.schema}.{table} ({cols}) VALUES ({marks}) RETURNING id",
                                list(values.values())).fetchone()[0])


@requires_db
def test_a_visitor_sees_only_the_free_slots_of_the_day_and_a_slot_goes_when_every_instructor_is_booked(site):
    assert slot_pick_contract(site.contract["tables"], "appointments")["field"] == "slot_id"
    d = _day()
    with psycopg.connect(_url(), autocommit=True) as conn:                      # the preview's sample rows too
        conn.execute(f"DELETE FROM {site.schema}.appointments")
        conn.execute(f"DELETE FROM {site.schema}.slots")
        conn.execute(f"DELETE FROM {site.schema}.instructors")
    two = [_owner_adds(site, "instructors", name=f"I{i}") for i in range(2)]
    ten = _owner_adds(site, "slots", starts_at=d + timedelta(hours=10), ends_at=d + timedelta(hours=11))
    noon = _owner_adds(site, "slots", starts_at=d + timedelta(hours=12), ends_at=d + timedelta(hours=13))
    _owner_adds(site, "slots", starts_at=d + timedelta(days=1, hours=10), ends_at=d + timedelta(days=1, hours=11))
    day = d.date().isoformat()
    free = site_data.free_slots(site, "appointments", day, {})
    assert [s["label"] for s in free] == ["10:00 – 11:00", "12:00 – 13:00"]      # only that day's, earliest first

    def book(slot, who):
        return site_data.submit(site, "appointments", {"client_name": "A", "phone": "0300 1234567", "slot_id": slot,
                                                       "staff_id": who})
    book(ten, two[0])
    assert [s["id"] for s in site_data.free_slots(site, "appointments", day, {})] == [ten, noon]       # I1 is still free at ten
    assert [s["id"] for s in site_data.free_slots(site, "appointments", day, {"staff_id": two[0]})] == [noon]
    assert [s["id"] for s in site_data.free_slots(site, "appointments", day, {"staff_id": two[1]})] == [ten, noon]
    book(ten, two[1])
    assert [s["id"] for s in site_data.free_slots(site, "appointments", day, {})] == [noon]            # all booked: gone
    with pytest.raises(SiteDataError, match="already booked together") as refused:
        book(ten, two[0])
    assert refused.value.status == 409
    assert site_data.free_slots(site, "appointments", "2001-01-01", {}) == []                          # a day in the past
    with pytest.raises(SiteDataError):
        site_data.free_slots(site, "instructors", day, {})


@requires_db
def test_the_owner_sees_a_slot_by_its_time_not_by_an_empty_name(site):
    d = _day()
    slot = _owner_adds(site, "slots", starts_at=d + timedelta(hours=15), ends_at=d + timedelta(hours=16))
    who = _owner_adds(site, "instructors", name="Named")
    site_data.submit(site, "appointments", {"client_name": "A", "phone": "0300 1234567", "slot_id": slot, "staff_id": who})
    shown = site_data.owner_rows(site, "appointments")["names"]["slot_id"]
    assert shown[slot].endswith("15:00")
