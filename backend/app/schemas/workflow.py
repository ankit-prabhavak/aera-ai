import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StartWorkflow(BaseModel):
    type: Literal["research_brief"] = "research_brief"
    goal: str = Field(min_length=5, max_length=1000)

    @field_validator("goal")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 5:
            raise ValueError("Goal is too short")
        return v


class Decision(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=1000)


class ExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    workflow_type: str
    status: str
    input: dict
    steps: list[dict]
    pending_approval: dict | None
    result: dict | None
    error_code: str | None
    error_message: str | None
    resume_count: int
    user_id: uuid.UUID | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime
    updated_at: datetime


class BriefingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    content: str
    citations: list[dict]
    execution_id: uuid.UUID | None
    created_by: uuid.UUID | None
    approved_by: uuid.UUID | None
    created_at: datetime
