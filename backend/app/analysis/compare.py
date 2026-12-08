"""Compare 2-4 documents on a focus. Evidence is retrieved per document (so every document is
represented), the model returns structured JSON, and every claim must cite at least one real source
or it is dropped and reported."""

from typing import Any

from pydantic import BaseModel, Field

from app.analysis.common import (
    SYSTEM_RULES,
    AnalysisOutcome,
    Coverage,
    citations_for,
    clean_numbers,
    guard,
    injection_warnings,
    llm_failure,
)
from app.llm.base import ChatMessage, LLMBadResponse, LLMError
from app.llm.router import LLMRouter, Recorder
from app.rag.context import ContextSource, format_source


class Position(BaseModel):
    document: str = Field(max_length=300)
    position: str = Field(max_length=1500)
    sources: list[int] = Field(default_factory=list, max_length=10)


class Difference(BaseModel):
    aspect: str = Field(max_length=300)
    positions: list[Position] = Field(default_factory=list, max_length=6)


class Similarity(BaseModel):
    text: str = Field(max_length=1500)
    sources: list[int] = Field(default_factory=list, max_length=10)


class CompareModel(BaseModel):
    summary: str = Field(default="", max_length=3000)
    summary_sources: list[int] = Field(default_factory=list, max_length=15)
    similarities: list[Similarity] = Field(default_factory=list, max_length=12)
    differences: list[Difference] = Field(default_factory=list, max_length=12)


_SYSTEM = (
    "You compare documents for an enterprise reader. Respond with ONE JSON object only:\n"
    '{"summary": short overall comparison, "summary_sources": [numbers],\n'
    ' "similarities": [{"text": ..., "sources": [numbers]}],\n'
    ' "differences": [{"aspect": ..., "positions": [{"document": exact file name, "position": what it says, '
    '"sources": [numbers]}]}]}\n'
    "Every similarity and position MUST list the source numbers that support it; omit anything you cannot support. "
    "If a document is silent on an aspect, include that aspect with only the documents that address it. " + SYSTEM_RULES
)


async def compare(
    llm: LLMRouter,
    per_document: list[tuple[str, list[ContextSource], Coverage]],
    *,
    focus: str,
    max_tokens: int,
    recorder: Recorder | None,
) -> AnalysisOutcome:
    all_sources = [s for _, srcs, _ in per_document for s in srcs]
    valid = {s.number for s in all_sources}
    blocks = []
    for name, srcs, _ in per_document:
        blocks.append(f'<document name="{name}">\n' + "\n\n".join(format_source(s) for s in srcs) + "\n</document>")
    user = f"Compare these documents with respect to: {focus[:300]}\n\n" + "\n\n".join(blocks)
    try:
        parsed = await llm.complete_json(
            [ChatMessage("system", _SYSTEM), ChatMessage("user", user)], CompareModel,
            operation="analysis_compare", tier="strong", max_tokens=max_tokens, recorder=recorder,
        )  # fmt: skip
    except LLMError as exc:
        raise llm_failure(exc) from exc
    except ValueError as exc:
        raise llm_failure(LLMBadResponse()) from exc

    names = {n for n, _, _ in per_document}
    warnings: list[str] = injection_warnings(all_sources)
    dropped_claims = 0
    dropped_numbers = 0
    similarities: list[dict[str, Any]] = []
    for sim in parsed.similarities:
        kept, d = clean_numbers(sim.sources, valid)
        dropped_numbers += d
        if kept and sim.text.strip():
            similarities.append({"text": guard(sim.text.strip(), all_sources, warnings), "sources": kept})
        else:
            dropped_claims += 1
    differences: list[dict[str, Any]] = []
    for diff in parsed.differences:
        positions: list[dict[str, Any]] = []
        for pos in diff.positions:
            kept, d = clean_numbers(pos.sources, valid)
            dropped_numbers += d
            if kept and pos.document in names and pos.position.strip():
                text = guard(pos.position.strip(), all_sources, warnings)
                positions.append({"document": pos.document, "position": text, "sources": kept})
            else:
                dropped_claims += 1
        if positions:
            differences.append({"aspect": guard(diff.aspect.strip(), all_sources, warnings), "positions": positions})
    summary_sources, d = clean_numbers(parsed.summary_sources, valid)
    dropped_numbers += d
    summary = guard(parsed.summary.strip(), all_sources, warnings) if summary_sources else ""

    if dropped_claims:
        warnings.append("unsupported_claims_removed")
    if dropped_numbers:
        warnings.append("invalid_citations_removed")
    if parsed.summary.strip() and not summary:
        warnings.append("summary_removed_no_sources")
    if not similarities and not differences:
        warnings.append("no_verifiable_comparison")

    used = sorted(
        {n for s in similarities for n in s["sources"]}
        | {n for d_ in differences for p in d_["positions"] for n in p["sources"]}
        | set(summary_sources)
    )
    return AnalysisOutcome(
        output={"summary": summary, "summary_sources": summary_sources, "similarities": similarities,
                "differences": differences, "documents": sorted(names), "focus": focus},
        citations=citations_for(used, all_sources),
        warnings=warnings,
        coverage=[c for _, _, c in per_document],
    )  # fmt: skip
