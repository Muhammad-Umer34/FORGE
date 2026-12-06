"""A long notice rule must not make the sample rows fail (friend test A1, D-298). No database needed."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from agents.database_generator.seed import _start_after, seed_rows
from agents.state import DataEntity, DataField, DataRule


def _orders(hours: int) -> DataEntity:
    return DataEntity(
        name="orders", sample_rows=3,
        fields=[DataField(name="customer_name", type="text"), DataField(name="needed_at", type="datetime")],
        rules=[DataRule(rule_id="orders.lead_time", kind="lead_time", params={"start": "needed_at", "hours": hours})],
    )


@pytest.mark.parametrize("hours", [0, 2, 24, 48, 72, 168, 720])
def test_every_sample_date_is_past_the_notice(hours):
    rows = seed_rows([_orders(hours)])["orders"]
    limit = datetime.now(ZoneInfo("Asia/Karachi")) + timedelta(hours=hours)
    assert rows and all(r["needed_at"] > limit for r in rows)


def test_start_after_grows_with_the_notice():
    assert _start_after([_orders(48)]) == 3
    assert _start_after([_orders(72)]) == 4
    assert _start_after([_orders(720)]) == 31
