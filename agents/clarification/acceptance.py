# D:\FYP\FORGE-1\agents\clarification\acceptance.py
"""
Acceptance-test validation (code, no model) - decisions D-119, D-120.
The test-generation call sees only the confirmed brief. This module checks what came back:
every test cites a real feature, nothing tests an unsupported item, every 'must' feature has a
happy path, every form has a negative test. There is no cap on the number of tests (D-212).
"""
from agents.catalogue import load_catalogue
from agents.clarification.schemas import GeneratedTest
from agents.planning.content_schema import load_needs
from agents.state import AcceptanceTest, ClarifiedBrief


def form_features() -> set[str]:
    """Features where visitors submit something (need a negative test, e.g. required field empty): a component with an
    `onSubmit` input, the same rule the planner uses for form sections (assemble.form_sections)."""
    needs = load_needs()
    return {c.feature_id for c in load_catalogue().components.values()
            if any(n["name"] == "onSubmit" for n in (needs.get(c.component_id) or {}).get("needs", []))}



def template_tests(brief: ClarifiedBrief) -> list[GeneratedTest]:
    """Tests written by code from what the catalogue knows about each ready part (D-465): a happy path for every
    catalogued feature and a negative test for every form. No model call. Custom parts are left to the model."""
    cat, forms, out = load_catalogue(), form_features(), []
    for f in brief.features:
        feature = cat.features.get(f.id) if f.tier == "catalogued" else None
        if feature is None:
            continue
        page = (feature.main_page or "home").replace("-", " ")
        where = "the home page" if page == "home" else f"the {page} page"
        name = feature.name.lower()
        if f.id in forms:
            out.append(GeneratedTest(
                requirement_ref=f.id, kind="happy_path", check="form_submit",
                ears=f"WHEN a visitor fills in every required field of the {name} form and sends it THE SYSTEM SHALL "
                     "save it and show a confirmation",
                given=f"a visitor on {where}", when=f"they fill in the {name} form correctly and send it",
                then="a confirmation is shown and the owner can see the submission",
                description=f"A visitor can send the {name} form.", expected_result="The submission is saved and confirmed."))
            out.append(GeneratedTest(
                requirement_ref=f.id, kind="negative", check="form_submit",
                ears=f"WHEN a visitor sends the {name} form with a required field empty THE SYSTEM SHALL refuse it and "
                     "say which field is missing",
                given=f"a visitor on {where}", when="they leave a required field empty and send",
                then="the form is not sent and the missing field is named",
                description=f"The {name} form refuses a missing required field.", expected_result="Nothing is saved; the field is named."))
        else:
            out.append(GeneratedTest(
                requirement_ref=f.id, kind="happy_path", check="element_present",
                ears=f"WHEN a visitor opens {where} THE SYSTEM SHALL show the {name} section",
                given="the site is published", when=f"a visitor opens {where}",
                then=f"the {name} section is visible with the owner's content",
                description=f"The {name} section shows on {where}.", expected_result=f"The {name} section is visible."))
    return out


def validate_tests(drafts: list[GeneratedTest], brief: ClarifiedBrief) -> tuple[list[AcceptanceTest], list[str]]:
    """Return (tests, issues). Issues are sent back to the model for one regeneration."""
    issues: list[str] = []
    feature_ids = {f.id for f in brief.features}
    valid = []
    for d in drafts:
        if d.requirement_ref not in feature_ids:
            issues.append(f"test '{d.description}' refers to '{d.requirement_ref}', which is not a feature in the brief")
            continue
        if not d.ears.upper().startswith("WHEN") or "SHALL" not in d.ears.upper():
            issues.append(f"test '{d.description}' does not use the form 'WHEN ... THE SYSTEM SHALL ...'")
            continue
        valid.append(d)

    must = [f.id for f in brief.features if f.priority == "must"]
    for fid in must:
        if not any(d.requirement_ref == fid and d.kind == "happy_path" for d in valid):
            issues.append(f"no happy_path test for must-have feature '{fid}'")
    for fid in feature_ids & form_features():
        if not any(d.requirement_ref == fid and d.kind == "negative" for d in valid):
            issues.append(f"no negative test for form feature '{fid}'")

    # Coverage tests first: one happy path per must, one negative per form, then the rest.
    chosen: list[GeneratedTest] = []
    for fid in must:
        chosen += [d for d in valid if d.requirement_ref == fid and d.kind == "happy_path"][:1]
    for fid in sorted(feature_ids & form_features()):
        chosen += [d for d in valid if d.requirement_ref == fid and d.kind == "negative"][:1]
    chosen += [d for d in valid if d not in chosen]

    tests = [
        AcceptanceTest(test_id=f"T{n:02d}", **d.model_dump())
        for n, d in enumerate(chosen, start=1)
    ]
    return tests, issues
