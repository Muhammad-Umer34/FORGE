"""The calls visitors may make with their own record (D-326), as the route list needs them: name -> recipe.
One function, so the database step (the contract) and the backend step (the site's lib/routes.json) read the same list."""
from agents.state import BuildPlan


def calls_for(plan: BuildPlan) -> dict[str, dict]:
    return {c.call_id: c.recipe for c in plan.visitor_calls}
