"""Friend test Day 3 (D-300): an admission form from the owner's own fields, no required link to an empty list, one
delivery-area field, an address only for delivery. Offline: no database, no model."""
from agents.backend_generator.agent import form_specs
from agents.clarification import profile
from agents.clarification.schemas import IntakeFact
from agents.planning import data_patterns
from test_backend_agent import bakery_plan
from test_planning import CHOSEN, DataDesign, RecipeChoice, SiteDesign, _live_brief, _sections, built_plan, page

ASKED = ("Admission form with student name, class (Matric or FSc), subjects, batch (morning or evening), parent phone. "
         "Also a message for the teacher.")


def academy_plan():
    brief = _live_brief("academy", [("contact-form", "must")], ["home", "contact"], ["contact-form"])
    site = SiteDesign(direction=CHOSEN, pages=[page("home", "/", "Home"), page("contact", "/contact", "Admission")],
                      sections=_sections(("contact", "contact-form", "contact-form")))
    return built_plan(brief, site, DataDesign(recipes=[RecipeChoice(pattern="admissions", feature_ids=["contact-form"])], routes=[]))[1]


def test_an_admission_table_has_no_job_application_fields():
    names = {f.name for e in academy_plan().data_entities for f in e.fields}
    assert {"student_name", "phone", "status"} <= names
    assert not names & {"cv_link", "cover_note", "opening_id"}


def test_the_owners_form_fields_join_the_table_in_their_words():
    plan = academy_plan()
    wanted = ["Class (Matric or FSc)", "Batch (morning or evening)", "Subjects", "Student name"]
    added = data_patterns.hold_form_fields(plan, wanted)
    table = plan.data_entities[0]
    by = {f.name: f for f in table.fields}
    assert added == {"admissions.class", "admissions.batch", "admissions.subjects"}      # the name was already there
    assert by["class"].type == "choice" and by["class"].options == ["Matric", "FSc"] and by["class"].label == "Class"
    assert by["batch"].options == ["morning", "evening"] and by["subjects"].type == "text"
    assert [f.name for f in table.fields][-1] == "status"                              # the owner's status column stays last
    assert data_patterns.hold_form_fields(plan, wanted) == set()                         # never twice


def test_form_field_facts_must_be_in_the_request():
    raw = [IntakeFact(key="form_field", value="Class (Matric or FSc)", evidence="class (Matric or FSc)"),
           IntakeFact(key="form_field", value="Blood group", evidence="blood group")]
    kept, flags = profile.facts_from_model(raw, ASKED)
    assert [f.value for f in kept] == ["Class (Matric or FSc)"] and flags == ["dropped_unverified_fact:form_field"]


def test_a_job_form_never_needs_an_opening_that_does_not_exist():
    fields = {f["name"]: f for e in data_patterns.expand([{"pattern": "applications", "switches": {"position_list": "yes"}}], {})[0]
              for f in [{"name": x.name, "required": x.required} for x in e.fields]}
    assert fields["opening_id"]["required"] is False and fields["email"]["required"] is False


def test_the_delivery_area_is_one_field():
    plan = bakery_plan()
    order = next(e for e in plan.data_entities if e.name == "orders")
    from agents.state import DataField
    order.fields = [f for f in order.fields if f.name != "area"]
    order.fields.append(DataField(name="delivery_area", type="text", label="Delivery area", required=False))
    data_patterns.hold_areas(plan, ["DHA", "Gulberg"])
    areas = [f for f in order.fields if "area" in f.name]
    assert len(areas) == 1 and areas[0].type == "choice" and areas[0].options == ["DHA", "Gulberg"]


def test_the_address_shows_only_for_delivery():
    spec = next(s for s in form_specs(bakery_plan()).values() if s["table"] == "orders")
    by = {f["name"]: f for f in spec["fields"]}
    assert by["address"]["showWhen"] == {"field": "fulfilment", "value": "Delivery"}
    assert "Delivery" in by["fulfilment"]["options"]
    assert all("showWhen" not in f for n, f in by.items() if n != "address")


def test_business_details_use_owner_words_not_component_words():
    from agents.content_merge.form_handler import form_view
    from agents.state import ContentField
    fields = [ContentField(key="features_grid_features", label="Features grid features", kind="list", type="text", required=True),
              ContentField(key="members", label="Members", kind="list", type="text", required=True),
              ContentField(key="timezone_note", label="Timezone note", kind="fact", type="text", required=False)]
    labels = {f["label"] for g in form_view(fields, {}) for f in g["fields"]}
    assert {"What you offer (3 to 6 short points)", "Your team", "Your time zone"} <= labels
