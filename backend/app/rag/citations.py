"""Turn the model's [n] markers into verified citations. A citation is only emitted if the number
refers to a source that was actually in the context; anything else is dropped, never invented."""

import re
from dataclasses import asdict, dataclass

from app.rag.context import ContextSource
from app.security.output import defang

_MARKER = re.compile(r"\[(\d{1,2})\]")


@dataclass
class Citation:
    number: int
    document_id: str
    document_name: str
    chunk_id: str
    page_number: int | None
    section_name: str | None
    excerpt: str
    score: float | None

    def to_dict(self) -> dict:
        return asdict(self)


def _excerpt(text: str, limit: int = 300) -> str:
    flat = defang(" ".join(text.split()))
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _score(c) -> float:  # type: ignore[no-untyped-def]
    if c.rerank_score is not None:
        return c.rerank_score
    return c.similarity if c.similarity is not None else c.fused_score


def extract_citations(answer: str, sources: list[ContextSource]) -> tuple[list[Citation], list[int]]:
    """Returns (citations in order of first use, invalid numbers the model cited)."""
    by_number = {s.number: s for s in sources}
    order: list[int] = []
    invalid: list[int] = []
    for match in _MARKER.finditer(answer):
        n = int(match.group(1))
        if n in by_number:
            if n not in order:
                order.append(n)
        elif n not in invalid:
            invalid.append(n)
    citations = []
    for n in order:
        c = by_number[n].chunk
        citations.append(
            Citation(
                number=n,
                document_id=str(c.document_id),
                document_name=c.document_name,
                chunk_id=str(c.chunk_id),
                page_number=c.page_number,
                section_name=c.section_name,
                excerpt=_excerpt(c.content),
                score=_score(c),
            )
        )
    return citations, invalid


def strip_invalid_markers(answer: str, invalid: list[int]) -> str:
    if not invalid:
        return answer
    bad = {str(n) for n in invalid}
    return _MARKER.sub(lambda m: "" if m.group(1) in bad else m.group(0), answer)
