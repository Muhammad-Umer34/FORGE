"""One shape for every progress event the studio shows (D-400, contract 6.3).

Every stage (clarify, plan, build, update) sends the same dict through the request's SSE endpoint
(GET .../requests/{id}/events), written with LangGraph's stream writer:

    {"type": "progress", "stage": "plan", "step": "design_site", "label": "Designing your pages", "done": 2, "total": 5}

`step` is a machine id, `label` is plain words for the owner, `done`/`total` count the steps of that stage.
Older events (plain {"message": ...} lines from the build) still flow until each stage moves to this shape."""
from typing import Literal

from pydantic import BaseModel, Field

Stage = Literal["clarify", "plan", "build", "update"]


class ProgressEvent(BaseModel):
    type: Literal["progress"] = "progress"
    stage: Stage
    step: str = Field(min_length=1)
    label: str
    done: int = Field(ge=0)
    total: int = Field(ge=0)


def progress_event(stage: Stage, step: str, label: str, done: int, total: int) -> dict:
    """The dict to hand to the stream writer; checked so a wrong stage or count fails in tests, not in the studio."""
    return ProgressEvent(stage=stage, step=step, label=label, done=min(done, total), total=total).model_dump()
