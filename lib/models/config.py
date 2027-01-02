"""
One config per run (plan: "every agent's on/off switch and model choice lives in one config file per run"). The same
code serves the studio and the evaluation: each evaluation arm is a different file under eval/configs/.

`models` pins a model per role for the whole run; with `fallbacks` off (every evaluation config) the gateway never
swaps in another model, so the arms stay comparable.
"""
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

# The roles that call a model. lib/models/models.json holds each role's default model.
TASKS = {role: role for role in ("router", "planner", "builder", "judge", "reviewer", "reader")}


class Agents(BaseModel):
    router: bool = True
    planner: bool = True
    questions: bool = False        # the Planner's clarifying questions; off for unattended runs
    qa: bool = True
    judge: bool = True             # the vision judge inside QA (needs a model that reads images)
    axe: bool = True
    reviewer: bool = True
    browser: bool = True           # the Builder sees errors that only show in a real browser (component 8)
    photos: bool = True            # the Builder may add stock photos (needs PIXABAY_API_KEY); off in the evaluation
    links: bool = True             # a new site may follow the look of a website the owner links to; off in the evaluation


class Limits(BaseModel):
    builder_steps: int = 25        # plan: the order of VibeSDK's maxSteps
    fix_steps: int = 12            # a fix turn after QA or review
    check_failures: int = 3        # circuit breaker: failed checks in a row
    qa_rounds: int = 3
    review_rounds: int = 1
    max_cost_usd: float = 1.00     # the whole run; the gateway refuses calls beyond it
    history_chars: int = 120_000   # the Builder's conversation cap (component 12)


class AgenticConfig(BaseModel):
    name: str = "full"
    agents: Agents = Field(default_factory=Agents)
    limits: Limits = Field(default_factory=Limits)
    models: dict[str, str] = Field(default_factory=dict)     # role -> model id; empty: the gateway's defaults
    provider: str = ""             # an evaluation config names the provider it was written for; the runner checks it
    fallbacks: bool = True
    sandbox: Literal["local", "docker"] = "local"
    backend: bool = False          # Phase 2
    backend_split: bool = True     # Phase 2: the Builder works in two stints, database first, then pages
    content: bool = True           # a new site with data starts with rows (supabase/content) and gets FORGE's admin panel (plans/data-plan.md). False: as before
    approve: Literal["auto", "ask"] = "auto"                 # plan approval: "ask" pauses the run for the owner

    def pinned(self) -> dict[str, str]:
        """task -> model, for gateway.pinned_models."""
        unknown = set(self.models) - set(TASKS)
        if unknown:
            raise ValueError(f"unknown role in models: {', '.join(sorted(unknown))}")
        return {TASKS[role]: model for role, model in self.models.items()}


def single_agent() -> AgenticConfig:
    """The step 1.2 baseline: the Builder and the Gate only."""
    return AgenticConfig(name="single-agent", agents=Agents(router=False, planner=False, qa=False, judge=False,
                                                           axe=False, reviewer=False, photos=False, links=False))


def load_config(path: str | Path) -> AgenticConfig:
    return AgenticConfig.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
