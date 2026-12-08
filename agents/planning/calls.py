"""
Calls a site makes beyond the built-in ones (order tracking, cancel a booking, "look up my invoice"): the planner
proposes each from the owner's words, code adds a tracking call by default where a table has status and phone, and
every one is checked with the rules the site's engine uses on every request. A call that breaks them is not built and
is listed as not built, with the reason, instead of failing the plan. The owner can remove any call on the plan screen.
"""
from agents.planning.schemas import CallOut
from agents.state import BuildPlan, DataEntity, NotBuilt


def _status(e: DataEntity):
    return next((f for f in e.fields if f.name == "status" and f.type == "choice" and f.options), None)


def default_tracking(plan: BuildPlan) -> list[CallOut]:
    """Visitors who leave a phone number and get a status will want to check on it: offer 'find my record'."""
    out = []
    for e in plan.data_entities:
        phone = next((f for f in e.fields if f.type == "phone"), None)
        if e.role == "submission" and _status(e) and phone and not any(r.get("op") == "find" for r in e.recipes):
            out.append(CallOut(entity=e.name, name=f"track_{e.name}"[:40], label=f"Check on your {e.label or e.name}".lower(),
                               op="find", inputs=["code", phone.name], returns=["code", "status", "created_at"]))
    return out


def apply(plan: BuildPlan, proposed: list[CallOut]) -> None:
    from agents.database_generator.compile import UnsafeName, compile_schema     # compile imports this package
    by_name = {e.name: e for e in plan.data_entities}
    for call in [*proposed, *default_tracking(plan)]:
        e = by_name.get(call.entity)
        if not e:
            plan.not_built.append(NotBuilt(asked=call.label or call.name, reason="It needs a list the site does not keep."))
            continue
        if any(r["name"] == call.name for x in plan.data_entities for r in x.recipes):
            continue                                              # the owner's own wording beat the default
        recipe = call.to_recipe()
        e.recipes.append(recipe)
        try:
            compile_schema(plan.data_entities, "site_check")      # the one set of rules, run as the build will run it
        except UnsafeName as error:
            e.recipes.remove(recipe)
            plan.not_built.append(NotBuilt(asked=call.label or call.name, reason=str(error).split(": ", 1)[-1],
                                           alternative="A visitor can still use the form on your site."))
