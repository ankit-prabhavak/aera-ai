"""Summarize one document. Short documents take one call; long ones are map-reduced: each batch of
passages is summarized (with citations), then the partial summaries are merged. Coverage is reported
honestly when a very long document had to be sampled."""

import asyncio

from app.analysis.common import (
    SYSTEM_RULES,
    AnalysisOutcome,
    Coverage,
    batch_sources,
    cite_text,
    guard,
    injection_warnings,
    llm_failure,
    number_sources,
)  # fmt: skip
from app.llm.base import ChatMessage, LLMError
from app.llm.router import LLMRouter, Recorder
from app.rag.context import ContextSource, format_source
from app.rag.retrieval import RetrievedChunk

_MAP = (
    "You are summarizing part {i} of {k} of a document for an enterprise reader. Write concise bullet points of the "
    "important facts, decisions, obligations, figures and dates in these passages. Every bullet must end with the "
    "source number(s) it came from. " + SYSTEM_RULES
)
_FINAL = (
    "Write a structured summary of the document in markdown: a one-paragraph overview, then '## ' sections with "
    "bullets for the key points. Every statement must end with its source number(s). Do not add anything not in "
    "the material. " + SYSTEM_RULES
)
_REDUCE = (
    "You are merging partial summaries of one document into a single structured markdown summary: a one-paragraph "
    "overview, then '## ' sections. Keep the [n] citations attached to each statement, merge duplicates, and add "
    "no new facts. " + SYSTEM_RULES
)


def _focus(focus: str | None) -> str:
    return f"\n\nFocus especially on: {focus[:300]}" if focus else ""


async def summarize(
    llm: LLMRouter,
    chunks: list[RetrievedChunk],
    coverage: Coverage,
    *,
    focus: str | None,
    batch_tokens: int,
    max_tokens: int,
    concurrency: int,
    recorder: Recorder | None,
) -> AnalysisOutcome:
    sources: list[ContextSource] = number_sources(chunks)
    batches = batch_sources(sources, batch_tokens)
    warnings: list[str] = []

    async def ask(system: str, user: str, op: str) -> str:
        try:
            res = await llm.complete(
                [ChatMessage("system", system), ChatMessage("user", user)],
                operation=op, tier="strong", max_tokens=max_tokens, recorder=recorder,
            )  # fmt: skip
        except LLMError as exc:
            raise llm_failure(exc) from exc
        return res.text.strip()

    if len(batches) == 1:
        body = "\n\n".join(format_source(s) for s in batches[0])
        text = await ask(_FINAL, f"Sources:\n{body}{_focus(focus)}", "analysis_summarize")
    else:
        sem = asyncio.Semaphore(concurrency)

        async def map_one(i: int, batch: list[ContextSource]) -> str:
            async with sem:
                body = "\n\n".join(format_source(s) for s in batch)
                return await ask(_MAP.format(i=i, k=len(batches)), f"Sources:\n{body}{_focus(focus)}", "analysis_map")

        partials = await asyncio.gather(*(map_one(i, b) for i, b in enumerate(batches, start=1)))
        merged = "\n\n".join(f"Part {i}:\n{p}" for i, p in enumerate(partials, start=1))
        text = await ask(_REDUCE, f"Partial summaries:\n{merged}{_focus(focus)}", "analysis_reduce")

    warnings += injection_warnings(sources)
    clean, cites, invalid = cite_text(guard(text, sources, warnings), sources)
    if invalid:
        warnings.append("invalid_citations_removed")
    if not cites:
        warnings.append("no_citations")
    if not coverage.complete:
        warnings.append("document_sampled")
    return AnalysisOutcome(
        output={"summary": clean, "batches": len(batches)}, citations=cites, warnings=warnings, coverage=[coverage]
    )
