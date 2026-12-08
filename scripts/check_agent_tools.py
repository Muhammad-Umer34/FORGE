# D:\FYP\FORGE-1\scripts\check_agent_tools.py
"""
One tiny paid check that the configured provider and model do tool calling the way the chat agent needs (forge-chatbot
Day 2): the model must call a "save_fact" tool with the owner's words, then end the turn with "ask_owner". About two
or three model steps, a fraction of a cent. Uses the provider and keys in FORGE-1/.env (LLM_PROVIDER).

    python scripts/check_agent_tools.py            # the chat agent's model (task clarification_chat)
    python scripts/check_agent_tools.py planning   # any other task name, to compare models
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pydantic import BaseModel, Field  # noqa: E402

from agents import gateway  # noqa: E402
from agents.gateway import AgentMessage, ToolResult, ToolSpec  # noqa: E402


class SaveFact(BaseModel):
    key: str = Field(description="What it is about, for example business_type.")
    value: str
    owner_words: str = Field(description="The exact words the owner wrote that show it.")


class AskOwner(BaseModel):
    message: str = Field(description="One short, friendly message to the owner.")


SYSTEM = ("You are FORGE, a friendly assistant that builds websites for small businesses. Save each fact the owner gives "
          "with save_fact, then end your turn by calling ask_owner with ONE short question about what is still unknown.")
OWNER = "I run a small bakery in Johar Town. We do custom cakes and take orders two days ahead."


def main() -> int:
    task = sys.argv[1] if len(sys.argv) > 1 else "clarification_chat"
    saved: list[tuple[str, str, str]] = []

    def run_tool(name: str, args: BaseModel) -> ToolResult:
        if name == "save_fact":
            saved.append((args.key, args.value, args.owner_words))
            return ToolResult("Saved.")
        print("  ask_owner:", args.message)
        return ToolResult("Sent to the owner.", ends_turn=True)

    tools = [ToolSpec("save_fact", "Save one fact the owner stated.", SaveFact),
             ToolSpec("ask_owner", "Send a message to the owner and wait for the reply. Ends your turn.", AskOwner)]
    print(f"provider {gateway.provider()}, model {gateway.model_for(task)}, task {task}")
    turn = gateway.run_agent_turn(task, SYSTEM, [AgentMessage(role="user", content=OWNER)], tools, run_tool, max_steps=5)
    for key, value, words in saved:
        print(f"  save_fact: {key} = {value!r} (words: {words!r}, found in the owner's text: {words.lower() in OWNER.lower()})")
    ok = turn.stopped_by == "tool" and turn.ender == "ask_owner" and bool(saved)
    print(f"stopped by {turn.stopped_by} ({turn.ender}), {turn.steps} steps, {turn.usage.calls} calls, "
          f"{turn.usage.prompt_tokens} in / {turn.usage.completion_tokens} out tokens, ${turn.usage.cost_usd:.4f}")
    print("PASS" if ok else "FAIL: the model did not save a fact and then ask the owner with the tools")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
