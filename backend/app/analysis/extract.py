"""Structured extraction from one document against a user-defined field list.

Each extracted value must come with a verbatim quote that really appears in the cited source passage;
otherwise the value is withheld and the field is marked `unverified`. This is what keeps extraction
from inventing contract dates or amounts."""

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.analysis.common import (
    SYSTEM_RULES,
    AnalysisOutcome,
    Coverage,
    citations_for,
    injection_warnings,
    llm_failure,
)
from app.llm.base import ChatMessage, LLMBadResponse, LLMError
from app.llm.router import LLMRouter, Recorder
from app.rag.context import ContextSource, format_source
from app.security.output import defang

FieldType = Literal["string", "number", "date", "boolean", "list"]
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


class FieldSpec(BaseModel):
    name: str
    description: str = Field(default="", max_length=200)
    type: FieldType = "string"

    @field_validator("name")
    @classmethod
    def _valid_name(cls, v: str) -> str:
        if not _NAME.match(v):
            raise ValueError("Field names must be lowercase letters, digits and underscores, starting with a letter")
        return v


class FieldAnswer(BaseModel):
    value: Any = None
    quote: str = Field(default="", max_length=1000)
    source: int | None = None


class ExtractModel(BaseModel):
    fields: dict[str, FieldAnswer | None] = Field(default_factory=dict)


_SYSTEM = (
    "You extract structured data from a document. Respond with ONE JSON object only:\n"
    '{"fields": {"<field name>": {"value": ..., "quote": "<exact words copied from the source>", "source": <number>}'
    " or null}}\n"
    "Rules: copy the quote verbatim from the cited source (do not paraphrase); if the document does not state a "
    "field, use null - never guess. Value types: string, number (JSON number), date (ISO YYYY-MM-DD), boolean, list "
    "(JSON array of strings). " + SYSTEM_RULES
)


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _coerce(value: Any, ftype: FieldType) -> tuple[bool, Any]:
    try:
        if ftype == "string":
            return (isinstance(value, str | int | float) and str(value).strip() != ""), str(value).strip()
        if ftype == "number":
            if isinstance(value, bool):
                return False, None
            if isinstance(value, int | float):
                return True, value
            return True, float(str(value).replace(",", "").replace("$", "").strip())
        if ftype == "date":
            return True, date.fromisoformat(str(value)).isoformat()
        if ftype == "boolean":
            if isinstance(value, bool):
                return True, value
            low = str(value).strip().lower()
            if low in {"true", "yes"}:
                return True, True
            if low in {"false", "no"}:
                return True, False
            return False, None
        if ftype == "list":
            if isinstance(value, list) and value:
                return True, [str(v) for v in value][:50]
            return False, None
    except (ValueError, TypeError):
        return False, None
    return False, None


async def extract(
    llm: LLMRouter,
    fields: list[FieldSpec],
    sources: list[ContextSource],
    coverage: Coverage,
    *,
    max_tokens: int,
    recorder: Recorder | None,
) -> AnalysisOutcome:
    by_number = {s.number: s for s in sources}
    spec = "\n".join(f"- {f.name} ({f.type}): {f.description or f.name.replace('_', ' ')}" for f in fields)
    user = f"Fields to extract:\n{spec}\n\nSources:\n" + "\n\n".join(format_source(s) for s in sources)
    try:
        parsed = await llm.complete_json(
            [ChatMessage("system", _SYSTEM), ChatMessage("user", user)], ExtractModel,
            operation="analysis_extract", tier="strong", max_tokens=max_tokens, recorder=recorder,
        )  # fmt: skip
    except LLMError as exc:
        raise llm_failure(exc) from exc
    except ValueError as exc:
        raise llm_failure(LLMBadResponse()) from exc

    results = []
    used: list[int] = []
    unverified = 0
    for f in fields:
        ans = parsed.fields.get(f.name)
        row: dict[str, Any] = {
            "name": f.name,
            "type": f.type,
            "status": "not_found",
            "value": None,
            "quote": None,
            "source": None,
        }
        if ans is not None and ans.value not in (None, "", []):
            src = by_number.get(ans.source) if ans.source is not None else None
            quote_ok = bool(src) and len(ans.quote.strip()) >= 3 and _norm(ans.quote) in _norm(src.chunk.content)  # type: ignore[union-attr]
            typed_ok, typed = _coerce(ans.value, f.type)
            if not quote_ok:
                row["status"] = "unverified"
                unverified += 1
            elif not typed_ok:
                row["status"] = "invalid_type"
            else:
                row.update(status="found", value=typed, quote=defang(ans.quote.strip()), source=ans.source)
                used.append(ans.source)  # type: ignore[arg-type]
        results.append(row)

    warnings = injection_warnings(sources)
    if unverified:
        warnings.append("unverified_values_withheld")
    if not coverage.complete:
        warnings.append("document_sampled")
    return AnalysisOutcome(
        output={"document": coverage.document, "fields": results},
        citations=citations_for(sorted(set(used)), sources),
        warnings=warnings,
        coverage=[coverage],
    )  # fmt: skip
