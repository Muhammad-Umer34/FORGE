"""The owner's typed facts become real rows (friend test B1, F1, F2; D-299). Offline: recorded facts, no database."""
import pytest

from agents.clarification import profile
from agents.clarification.schemas import IntakeFact
from agents.database_generator import owner_rows
from agents.state import BusinessFact
from test_backend_agent import bakery_plan, salon_plan

SALON = ("Ladies salon in Johar Town. Haircut Rs 1500 (45 minutes), facial Rs 3000, bridal makeup Rs 25,000. "
         "Beauticians Sana, Hina and Rabia. Open 11am to 8pm, closed on Mondays.")


def fact(key, value, evidence):
    return IntakeFact(key=key, value=value, evidence=evidence)


RAW = [fact("item", "haircut", "Haircut"), fact("item", "bridal makeup", "bridal makeup"),
       fact("item_price", "Haircut=1500", "Haircut Rs 1500"), fact("item_price", "bridal makeup=25000", "bridal makeup Rs 25,000"),
       fact("item_minutes", "Haircut=45", "Haircut Rs 1500 (45 minutes)"), fact("item_minutes", "bridal makeup=120", "bridal makeup"),
       fact("staff", "Sana", "Sana"), fact("staff", "Hina", "Hina"),
       fact("open_hours", "tuesday=11:00-20:00", "Open 11am to 8pm"), fact("open_hours", "monday=closed", "closed on Mondays")]


def _plan(raw=RAW, text=SALON, make=salon_plan):
    plan = make()
    plan.profile, _ = profile.facts_from_model(raw, text)
    for f in plan.profile:
        f.sure = True
    return plan


def test_facts_are_kept_in_a_fixed_form_and_invented_ones_dropped():
    kept, flags = profile.facts_from_model(RAW + [fact("item_price", "Haircut=9999", "Haircut Rs 1500"),
                                                  fact("open_hours", "funday=11:00-20:00", "Open 11am to 8pm"),
                                                  fact("open_hours", "friday=20:00-11:00", "Open 11am to 8pm"),
                                                  fact("staff", "Zara", "Zara")], SALON)
    values = {(f.key, f.value) for f in kept}
    assert ("item_price", "Haircut=1500") in values and ("item_price", "bridal makeup=25000") in values
    assert ("open_hours", "Tuesday=11:00-20:00") in values and ("open_hours", "Monday=closed") in values
    assert not any(v in ("Haircut=9999", "Zara") or v.startswith(("Funday", "Friday")) for _, v in values)
    assert len(flags) == 4


def test_a_salon_gets_services_staff_and_hours():
    rows = owner_rows.rows_from_profile(_plan())
    services = next(v for k, v in rows.items() if v and "duration" in v[0])
    assert services == [{"name": "haircut", "duration": "45", "price": "1500"},
                        {"name": "bridal makeup", "duration": "120", "price": "25000"}]
    assert [r["name"] for k, v in rows.items() for r in v if "duration" not in r and "day" not in r] == ["Sana", "Hina"]
    hours = next(v for v in rows.values() if v and "day" in v[0])
    assert hours == [{"day": "Tuesday", "opens": "11:00", "closes": "20:00"}]      # Monday is closed: no row


def test_a_service_without_a_length_is_not_made_up():
    raw = [fact("item", "haircut", "Haircut"), fact("item_price", "Haircut=1500", "Haircut Rs 1500")]
    rows = owner_rows.rows_from_profile(_plan(raw))
    assert not any(v and "duration" in v[0] for v in rows.values())


def test_a_bakery_menu_gets_its_items_and_prices():
    text = "Home bakery. Chocolate cake Rs 3500 and red velvet cake Rs 4000."
    raw = [fact("item", "chocolate cake", "Chocolate cake"), fact("item", "red velvet cake", "red velvet cake"),
           fact("item_price", "chocolate cake=3500", "Chocolate cake Rs 3500")]
    rows = owner_rows.rows_from_profile(_plan(raw, text, bakery_plan))
    assert rows == {"catalogue_items": [{"name": "chocolate cake", "price": "3500", "available": True},
                                        {"name": "red velvet cake", "available": True}]}


def test_nothing_said_means_no_rows():
    plan = salon_plan()
    assert owner_rows.rows_from_profile(plan) == {}


def test_a_second_build_does_not_double_the_rows(monkeypatch):
    from backend.services import site_data
    added, have = [], {"stylists": True}
    monkeypatch.setattr(site_data, "owner_rows", lambda storage, table: {"rows": [1] if have.get(table) else []})
    monkeypatch.setattr(site_data, "owner_add", lambda storage, table, row: added.append((table, row["name"] if "name" in row else row["day"])))
    out = owner_rows.add_rows(None, _plan())
    assert ("stylists", "Sana") not in added and out.get("stylists") is None       # the list already has rows
    assert any(t == "services" for t, _ in added)


def test_the_stated_business_name_replaces_your_salon():
    from agents.planning import assemble
    plan = salon_plan()
    assert plan.sample_content["business_name"].startswith("Your ")
    plan.profile = [BusinessFact(key="business_name", value="Style Studio Salon", owner_words="Style Studio Salon", sure=True)]
    assemble.use_stated_name(plan)
    assert plan.sample_content["business_name"] == "Style Studio Salon"
    plan.profile[0].sure = False
    plan.sample_content["business_name"] = "Your Salon"
    assemble.use_stated_name(plan)
    assert plan.sample_content["business_name"] == "Your Salon"          # an unsure name is never used


def test_the_details_form_starts_with_the_hours_the_owner_typed():
    from backend.routes.business_details import stated_hours
    plan = _plan().model_dump(mode="json")
    assert stated_hours(plan) == [{"day": "Monday", "closed": True},
                                  {"day": "Tuesday", "opens": "11:00", "closes": "20:00"}]
    assert stated_hours({}) == []


def test_the_first_build_gets_the_typed_hours_and_name():
    from agents.orchestrator.graph import _stated_details
    plan = _plan()
    plan.profile.append(BusinessFact(key="business_name", value="Style Studio Salon", owner_words="Style Studio Salon", sure=True))
    out = _stated_details(plan)
    assert out["business_name"] == "Style Studio Salon" and out["hours"][1] == {"day": "Tuesday", "opens": "11:00", "closes": "20:00"}
    assert _stated_details(salon_plan()) == {}
