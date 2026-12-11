"""Fixes from the Go Drive run (D-478 - D-482): no theme question in the chat, the location shown on the summary
instead of asked, no second custom form beside a ready one, one form per table on a page, and no "Sample" stand-in
for a custom part's stored data."""
from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs, prompts
from agents.clarification.tools import Toolbox
from agents.frontend_generator.custom_writer import props_interface
from agents.planning import assemble, checks
from agents.state import (ApiRoute, BuildPlan, ClarificationState, CustomComponentSpec, FormRule, Limits,
                          Need, PlannedComponent, PlannedPage)
from agents.clarification.slots import init_slots

CAT = load_catalogue()
BRIEF = ("I want a website for my driving school, Go Drive, with branches in Johar Town and DHA. Learners book a "
         "lesson online: they pick a branch, a date, a free slot, an instructor and a car. The fee is the "
         "instructor's fee plus the car's fee.")


def box() -> Toolbox:
    return Toolbox(ClarificationState(slots=init_slots()), CAT, Limits(), BRIEF)


def call(b: Toolbox, tool: str, **kwargs):
    return b.run(tool, dict(b._tools)[tool][1](**kwargs))


def custom(b: Toolbox, name: str, **extra):
    return call(b, "add_part", kind="custom", name=name, page="Booking", needs_data=True, owner_words=BRIEF,
                shows="branches, free slots, instructors and cars with their fees and a read-only total",
                visitor_action="Learner picks a branch, date, slot, instructor and car, then books a lesson", **extra)


# ---------------------------------------------------------------- chat
def test_the_location_is_never_asked_and_the_summary_shows_it():
    assert "never ask where the business is" in prompts.CHAT_SYSTEM.lower()
    line = briefs.clarified_text(briefs.draft_brief(ClarificationState(slots=init_slots()), CAT),
                                 ClarificationState(slots=init_slots()))
    assert "Location settings: phone numbers +92, prices in Rs., times in Asia/Karachi" in line   # home default


def test_a_custom_form_beside_the_ready_form_is_refused_with_the_way_forward():
    b = box()
    assert call(b, "add_part", kind="library", feature_id="booking", owner_words=BRIEF).content.startswith("Saved")
    r = custom(b, "Branch lesson booking")
    assert r.content.startswith("Not saved") and "booking" in r.content and "record(kind=rule)" in r.content
    assert not [i for i in b.c.requested_items if i.resolution == "custom"]
    assert custom(b, "Branch lesson booking", second_form=True).content.startswith("Saved")    # the owner asked for two


def test_the_same_custom_form_under_another_name_is_one_part():
    b = box()
    assert custom(b, "Branch lesson booking").content.startswith("Saved")
    again = custom(b, "Branch booking choices and total")
    assert "updated" in again.content
    assert len([i for i in b.c.requested_items if i.resolution == "custom"]) == 1


def test_a_custom_part_tells_limits_only_when_it_has_some():
    b = box()
    plain = custom(b, "Lesson planner").content
    assert "will not" not in plain
    told = custom(box(), "Lesson planner", cannot_promise=["take payments"]).content
    assert "will not: take payments" in told


# ---------------------------------------------------------------- planner
def _plan() -> BuildPlan:
    route = ApiRoute(route_id="POST /api/data/appointments", method="POST", path="/api/data/appointments",
                     entity="appointments", used_by=["booking.booking", "booking.custom-a"])
    read = ApiRoute(route_id="GET /api/data/cars", method="GET", path="/api/data/cars", entity="cars",
                    used_by=["booking.custom-a"])
    return BuildPlan(
        pages=[PlannedPage(page_id="booking", route="/booking", title="Booking",
                           section_ids=["booking.booking", "booking.custom-a"])],
        components=[PlannedComponent(section_id="booking.booking", page="booking", feature_id="booking",
                                     component_id="booking-form"),
                    PlannedComponent(section_id="booking.custom-a", page="booking", role="custom", custom=True,
                                     feature_id="custom-a", custom_spec_id="spec-a")],
        custom_specs=[CustomComponentSpec(spec_id="spec-a", feature_id="custom-a", name="A", page="booking",
                                          purpose="Book a lesson")],
        api_routes=[route, read],
        form_rules=[FormRule(section_id="booking.booking", route_id=route.route_id),
                    FormRule(section_id="booking.custom-a", route_id=route.route_id)])


def test_two_forms_saving_to_one_table_on_a_page_keep_the_ready_one():
    plan = _plan()
    assemble.drop_twin_forms(plan)
    assert [c.section_id for c in plan.components] == ["booking.booking"]
    assert plan.pages[0].section_ids == ["booking.booking"] and not plan.custom_specs
    assert [r.route_id for r in plan.api_routes] == ["POST /api/data/appointments"]     # the custom part's read went
    assert plan.merged_forms == {"custom-a": "booking.booking"} and plan.assumptions


def test_custom_stored_data_is_no_prop_and_an_unlinked_one_is_refused():
    assert "slots" not in props_interface("A", [{"name": "slots", "kind": "live", "type": "text"},
                                                {"name": "intro", "kind": "copy", "type": "text"}])
    plan = _plan()
    plan.custom_specs[0].needs = [Need(name="free_slots", kind="live", type="choice")]
    assert any("shows stored data (free_slots)" in x for x in checks._data(plan, Limits()))
    plan.custom_specs[0].reads = ["cars"]
    assert not any("shows stored data" in x for x in checks._data(plan, Limits()))


# ---------------------------------------------------------------- the backend gate's test order (D-483, D-484)
def _orders(**code):
    from agents.state import DataEntity, DataField
    return DataEntity(name="orders", role="submission", fields=[
        DataField(name="customer_name", type="text", personal=True),
        DataField(name="tracking_code", type="text", **code)])


def test_the_test_order_gets_a_fresh_value_for_a_field_no_two_rows_may_share():
    from agents.backend_generator.gate import sample_payload
    plan = BuildPlan(data_entities=[_orders(unique=True)])
    spec = {"table": "orders", "fields": [{"name": "customer_name", "kind": "text"},
                                          {"name": "tracking_code", "kind": "text"}]}
    seeded = {"orders": [{"customer_name": "Sample name 1", "tracking_code": "Sample tracking code 1"}]}
    payload = sample_payload(spec, seeded, plan)
    assert payload["tracking_code"] != "Sample tracking code 1"
    assert payload["customer_name"] == "Sample name 1"                 # other fields stay the sample row's


def test_a_unique_field_visitors_type_is_relaxed_and_contact_details_keep_theirs():
    from agents.planning.data_patterns import finish
    from agents.state import DataEntity, DataField
    orders = _orders(unique=True)
    signups = DataEntity(name="signups", role="submission",
                         fields=[DataField(name="email", type="email", personal=True, unique=True)])
    finish([orders, signups])
    code = orders.fields[1]
    assert not code.unique and not code.required
    assert signups.fields[0].unique
