import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.analysis.extract import FieldSpec


class SummarizeRequest(BaseModel):
    document_id: uuid.UUID
    focus: str | None = Field(default=None, max_length=300)


class CompareRequest(BaseModel):
    document_ids: list[uuid.UUID] = Field(min_length=2, max_length=4)
    focus: str | None = Field(default=None, max_length=300)

    @field_validator("document_ids")
    @classmethod
    def _unique(cls, v: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(v)) != len(v):
            raise ValueError("Choose different documents")
        return v


class ExtractRequest(BaseModel):
    document_id: uuid.UUID
    fields: list[FieldSpec] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _unique_names(self) -> "ExtractRequest":
        names = [f.name for f in self.fields]
        if len(set(names)) != len(names):
            raise ValueError("Field names must be unique")
        return self


class ReportRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    analysis_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)

    @field_validator("analysis_ids")
    @classmethod
    def _unique(cls, v: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(v)) != len(v):
            raise ValueError("Each analysis can be included once")
        return v


class AnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    title: str
    input: dict
    output: dict
    citations: list[dict]
    meta: dict
    created_at: datetime


class AnalysisListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    title: str
    created_at: datetime
