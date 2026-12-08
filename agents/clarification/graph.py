# D:\FYP\FORGE-1\agents\clarification\graph.py
"""
Clarification Agent subgraph (v6 Section 7 and 17). It runs on the shared GraphState and is added
as one node of the Orchestrator graph, so it uses the Orchestrator's checkpointer for pauses.

N0 load_resources -> N1 sanitise_input -> N2 intake (N3 request scope is decided inside intake)
-> N4 ground_items -> N6 select_question -> N7 ask_user (interrupt) -> N8 interpret_answer -> back to N4
-> N9 draft_brief -> N10 check_brief (-> N11 repair) -> N12 build_confirmation
-> N13 await_confirmation (interrupt) -> N14 apply_confirmation (edit -> back to N4)
-> N15/N16 generate_tests -> N17 freeze

With Limits.chat_agent on (forge-chatbot, D-315) the run is a chat instead of N2 to N8 and N14's edit call:
sanitise_input -> agent_turn -> await_owner (interrupt) -> agent_turn ... -> build_confirmation (the summary)
-> await_confirmation -> apply_confirmation (a change is another chat message: back to agent_turn).
"""
from langgraph.graph import END, START, StateGraph

from agents.clarification import nodes
from agents.state import GraphState

_ENDED = ("failed", "out_of_scope", "cancelled", "replied")


def _ended(state: GraphState) -> bool:
    return state["clarification"].status in _ENDED


def _next_or_end(next_node: str):
    def route(state: GraphState) -> str:
        return END if _ended(state) else next_node
    return route


def _after_select(state: GraphState) -> str:
    if _ended(state):
        return END
    return "ask_user" if state["clarification"].status == "awaiting_answer" else "draft_brief"


def _after_check(state: GraphState) -> str:
    if _ended(state):
        return END
    return "build_confirmation" if state["clarification"].check.passed else "repair"


def _after_confirmation(state: GraphState) -> str:
    c = state["clarification"]
    if _ended(state):
        return END
    if c.status == "generating_tests":
        return "generate_tests"
    if c.status == "analysing":           # an edit was applied
        return "agent_turn" if state["run_config"].limits.chat_agent else "ground_items"
    if c.status == "drafting":            # a theme source was added: redraw the brief and the screen
        return "draft_brief"
    return "build_confirmation"           # edit not possible: show the screen again


def _after_sanitise(state: GraphState) -> str:
    return "agent_turn" if state["run_config"].limits.chat_agent else "intake"      # D-315: the switch


def _after_agent_turn(state: GraphState) -> str:
    if _ended(state):
        return END
    return "await_owner" if state["clarification"].status == "awaiting_answer" else "build_confirmation"


def _after_await_owner(state: GraphState) -> str:
    c = state["clarification"]
    if _ended(state):
        return END
    return "agent_turn" if c.status == "analysing" else "await_owner"      # an empty message waits again


def build_clarification_graph():
    g = StateGraph(GraphState)
    for name in (
        "load_resources", "sanitise_input", "intake", "read_reference", "ground_items", "select_question", "ask_user",
        "interpret_answer", "draft_brief", "check_brief", "repair", "build_confirmation",
        "await_confirmation", "apply_confirmation", "generate_tests", "freeze", "agent_turn", "await_owner",
    ):
        g.add_node(name, getattr(nodes, name))

    g.add_edge(START, "load_resources")
    g.add_conditional_edges("load_resources", _next_or_end("sanitise_input"))
    g.add_conditional_edges("sanitise_input", _after_sanitise)
    g.add_conditional_edges("agent_turn", _after_agent_turn)
    g.add_conditional_edges("await_owner", _after_await_owner)
    g.add_conditional_edges("intake", _next_or_end("read_reference"))
    g.add_edge("read_reference", "ground_items")
    g.add_edge("ground_items", "select_question")
    g.add_conditional_edges("select_question", _after_select)
    g.add_edge("ask_user", "interpret_answer")
    g.add_conditional_edges("interpret_answer", _next_or_end("ground_items"))
    g.add_edge("draft_brief", "check_brief")
    g.add_conditional_edges("check_brief", _after_check)
    g.add_edge("repair", "check_brief")
    g.add_edge("build_confirmation", "await_confirmation")
    g.add_edge("await_confirmation", "apply_confirmation")
    g.add_conditional_edges("apply_confirmation", _after_confirmation)
    g.add_conditional_edges("generate_tests", _next_or_end("freeze"))
    g.add_edge("freeze", END)
    return g.compile()   # no checkpointer here: it inherits the Orchestrator's
