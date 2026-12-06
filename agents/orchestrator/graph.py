import json

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from agents.clarification import build_clarification_graph
from agents.planning import build_planning_graph
from agents.retrieval.ranker import rank_and_retrieve_components
from agents.frontend_generator import agent as frontend_agent
from agents.backend_generator import agent as backend_agent
from agents.database_generator import agent as database_agent
from agents.integration import agent as integration_agent
from agents.state import AgentArtifacts, GraphState, Stage, budget_left

# Clarification status -> Orchestrator stage. The Orchestrator is the only writer of `control`.
_STAGE_AFTER_CLARIFICATION = {
    "done": Stage.RETRIEVING,
    "failed": Stage.FAILED,
    "out_of_scope": Stage.OUT_OF_SCOPE,
    "cancelled": Stage.CANCELLED,
    "replied": Stage.REPLIED,
}
_STAGE_AFTER_PLANNING = {"done": Stage.GENERATING, "cancelled": Stage.CANCELLED}


def _set_stage(state: GraphState, stage: Stage, failure: str) -> dict:
    control = state["control"].model_copy(deep=True)
    control.stage = stage
    if stage == Stage.FAILED:
        control.failed = True
        control.failure_reason = failure
    return {"control": control}


def after_clarification(state: GraphState) -> dict:
    """Join node: turn the Clarification Agent's end status into the run's stage."""
    c = state["clarification"]
    return _set_stage(state, _STAGE_AFTER_CLARIFICATION.get(c.status, Stage.FAILED),
                      c.failure.message if c.failure else "The request could not be clarified.")


def retrieval(state: GraphState) -> dict:
    """Context Retrieval (D-203): code only, so it is a plain node."""
    usage = state.get("usage")
    spent = usage.estimated_cost_usd if usage else 0.0
    return {"retrieval": rank_and_retrieve_components(state["brief"]),
            "planning": state["planning"].model_copy(update={"spent_before_usd": spent}),   # for the budget (D-216)
            **_set_stage(state, Stage.PLANNING, "")}


def after_planning(state: GraphState) -> dict:
    p = state["planning"]
    return _set_stage(state, _STAGE_AFTER_PLANNING.get(p.status, Stage.FAILED),
                      p.failure.message if p.failure else "The site could not be planned.")


# The build (D-253, FR-05): the data branch (database, then backend: its gate needs the storage) and the frontend run
# side by side; the Integration Agent joins them when both are done. A restart resumes whichever node was cut off.
BUILD_NODES = {"prepare_build", "data_step", "frontend_step", "integrate"}


def prepare_build(state: GraphState) -> dict:
    """Make the preview key before the agents start, so the frontend's preview and the database registry share it.
    Kept only in memory (KI-40), never in the run's saved state."""
    if state["run_config"].database:
        from agents import preview
        from agents.database_generator.provision import new_key
        preview.set_site_key(state["request"].request_id, new_key()[0])
    return {}


def data_step(state: GraphState) -> dict:
    """The Database Agent makes the site's storage (D-242 - D-245); the Backend Agent writes the form specs and proves
    them on it (D-247). A failure here does not stop the frontend: the Integration Agent reports it."""
    request = state["request"]
    stored: dict = {}
    try:
        database = database_agent.run(state["plan"], request.request_id, request.project_id, state["run_config"],
                                      get_stream_writer(), report=stored)
    except database_agent.DatabaseBuildError:
        return {"artifacts": {"database": AgentArtifacts(agent="database", status="failed")}}
    storage = None
    if stored.get("db_schema") and stored.get("db_role"):
        from backend.services.site_data import Storage
        storage = Storage(request.project_id, stored["db_schema"], stored["db_role"], stored["db_contract"])
    try:
        backend = backend_agent.run(state["plan"], request.request_id, request.project_id, state["run_config"],
                                    get_stream_writer(), storage)
    except backend_agent.BackendBuildError:
        backend = AgentArtifacts(agent="backend", status="failed")
    return {"artifacts": {"database": database, "backend": backend}}


def _stated_details(plan) -> dict:
    """Opening hours and the business name the owner gave in the request, in the shape of the details form, so the
    first build shows them and not sample values. Empty when they gave none."""
    from agents.database_generator.owner_rows import stated_hours
    facts = [f.model_dump() for f in plan.profile]
    out = {}
    if hours := stated_hours({"profile": facts}):
        out["hours"] = hours
    if name := next((f["value"] for f in facts if f["key"] == "business_name" and f["sure"]), None):
        out["business_name"] = name
    return out


def frontend_step(state: GraphState) -> dict:
    """The Frontend Agent writes the site (D-240), with a live preview and the build gate when the run turns them on.
    Repeat-safe: an unchanged file is not written again (P13)."""
    brief = state.get("brief")
    from agents.file_store import active_store
    try:
        logo = getattr(active_store(), "logo_url", lambda _: None)(state["request"].project_id)   # the owner's own logo
    except Exception:                      # a missing logo must never stop a build
        logo = None
    said = _stated_details(state["plan"])                  # what the owner typed in the request (D-299)
    if logo:
        said["logo"] = logo
    artifacts, usage = frontend_agent.run(state["plan"], brief.business_type if brief else None,
                                          state["request"].request_id, state["run_config"], get_stream_writer(),
                                          budget_left(state),   # custom parts spend only what the run has left
                                          details=said or None)
    return {"artifacts": {"frontend": artifacts}, "usage": usage}


def integrate(state: GraphState) -> dict:
    """The Integration Agent (D-252): one site from the three parts, and code checks that they fit."""
    result = integration_agent.run(state["plan"], state["request"].request_id, state.get("artifacts") or {},
                                   get_stream_writer())
    _drop_samples(state)
    _add_owner_rows(state)
    return {"artifacts": {"integration": result}}


def _drop_samples(state: GraphState) -> None:
    """A new site starts with empty lists (D-282): the sample rows only served the build's own checks."""
    database = (state.get("artifacts") or {}).get("database")
    if not (state["run_config"].database and database and database.status == "done"):
        return
    try:
        from agents.file_store import active_store
        from backend.services import site_data
        contract = json.loads(active_store().read(state["request"].request_id)["db/schema.json"])
        site_data.clear_samples(site_data.Storage(state["request"].project_id, contract["schema"], "", contract))
    except Exception:                      # the owner can still clear them on the Site data page
        pass


def _add_owner_rows(state: GraphState) -> None:
    """What the owner typed in the request (services, prices, staff, opening hours) goes into Site data as real rows
    (D-299). Never stops a build: the owner can still add them by hand."""
    database = (state.get("artifacts") or {}).get("database")
    if not (state["run_config"].database and database and database.status == "done"):
        return
    try:
        from agents.database_generator import owner_rows
        from agents.file_store import active_store
        from backend.services import site_data
        contract = json.loads(active_store().read(state["request"].request_id)["db/schema.json"])
        from agents.database_generator.provision import role_for
        owner_rows.add_rows(site_data.Storage(state["request"].project_id, contract["schema"], role_for(contract["schema"]),
                                              contract), state["plan"])
    except Exception:
        pass


def _route_after_planning(state: GraphState) -> str:
    return "prepare_build" if state["control"].stage == Stage.GENERATING else END


def _route_after_clarification(state: GraphState) -> str:
    return "retrieval" if state["control"].stage == Stage.RETRIEVING else END


def build_forge_graph():
    """
    Constructs the master LangGraph workflow for the FORGE autonomous builder.
    Clarification -> Context Retrieval -> Planning -> build step. The build step stays at GENERATING until the
    builder agents exist (Phase 3 Group 3). Compile it with a checkpointer (pauses need one).
    """
    builder = StateGraph(GraphState)
    builder.add_node("clarification", build_clarification_graph())
    builder.add_node("after_clarification", after_clarification)
    builder.add_node("retrieval", retrieval)
    builder.add_node("planning", build_planning_graph())
    builder.add_node("after_planning", after_planning)
    builder.add_node("prepare_build", prepare_build)
    builder.add_node("data_step", data_step)
    builder.add_node("frontend_step", frontend_step)
    builder.add_node("integrate", integrate)
    builder.add_edge(START, "clarification")
    builder.add_edge("clarification", "after_clarification")
    builder.add_conditional_edges("after_clarification", _route_after_clarification)
    builder.add_edge("retrieval", "planning")
    builder.add_edge("planning", "after_planning")
    builder.add_conditional_edges("after_planning", _route_after_planning)
    builder.add_edge("prepare_build", "data_step")
    builder.add_edge("prepare_build", "frontend_step")
    builder.add_edge(["data_step", "frontend_step"], "integrate")      # waits for both branches
    builder.add_edge("integrate", END)
    return builder
