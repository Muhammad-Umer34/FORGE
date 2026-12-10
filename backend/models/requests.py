# D:\FYP\FORGE-1\backend\models\requests.py
"""Request bodies and the single response envelope of the website-request API (v6 Sections 4 and 18)."""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agents.clarification.prompts import MAX_PROMPT_CHARS

# The answer bodies are the same models the graph validates on resume.
from agents.clarification.schemas import ChatAnswer, ConfirmationDecision, UserAnswer
from agents.planning.schemas import PlanDecision

RequestStatus = Literal[
    "needs_clarification", "awaiting_confirmation", "complete", "out_of_scope", "failed", "cancelled",
    "reply",   # not a website request: data = {kind, message}; no run to resume (D-150)
    "processing",   # a step is running right now: data = {message}
    "paused",       # stopped mid-way (crash, model outage); POST .../resume continues it: data = {message}
    "awaiting_plan_approval",   # the plan summary; POST .../plan approves, changes or cancels it (D-204)
    "planned",      # the plan is approved and frozen; the builder agents come next: data = the plan summary
    "planning",     # the plan is being made in the background; progress comes through .../events (D-400)
    "built",        # the site is finished (built, or the build failed): data = the plan summary with `build` (D-400)
]


class CreateRequest(BaseModel):
    """The project comes from the URL (/api/projects/{project_id}/requests), D-179."""
    prompt: str = Field(..., min_length=1, max_length=MAX_PROMPT_CHARS, description="The user's website request, in plain words")

    @field_validator("prompt")
    @classmethod
    def _no_private_numbers(cls, value: str) -> str:
        from agents.clarification.policy import mask_private
        if not value.strip():                          # the studio blocks it; the API must too (examiner test R4)
            raise ValueError("Please describe the website you need.")
        return mask_private(value)                     # before it is stored or sent anywhere (D-255)


class RequestEnvelope(BaseModel):
    request_id: str
    status: RequestStatus
    data: dict[str, Any] = Field(default_factory=dict)


class RequestSummary(BaseModel):
    """One line in a project's list of requests. 'processing' while the agent is still running."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    prompt: str
    status: RequestStatus
    created_at: datetime
    updated_at: datetime


__all__ = ["ChatAnswer", "CreateRequest", "RequestEnvelope", "RequestStatus", "RequestSummary", "UserAnswer", "ConfirmationDecision",
           "PlanDecision"]
