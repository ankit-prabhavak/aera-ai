"""Pure metric functions. No I/O, so every number the harness reports is unit-tested.

Retrieval metrics are judged by evidence: a chunk is relevant only if it contains one of the
question's verbatim evidence quotes, which is stricter than "came from the right document".
Answer metrics are deterministic string checks (fact coverage, forbidden strings, citation
provenance, refusal). They approximate quality; the optional LLM judge (judge.py) is separate
and labelled as such in reports.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.evaluation.dataset import Question, fact_alternatives

KS = (1, 3, 5)

_WS = re.compile(r"\s+")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_REFUSAL = re.compile(
    r"couldn't find|could not find|can't find|cannot find|do(?:es)? not (?:contain|say|mention|specify|provide|include)"
    r"|don't (?:have|contain)|no information|not (?:mentioned|specified|covered|stated)|unable to (?:find|answer)"
    r"|isn't (?:mentioned|specified|covered)|no (?:relevant )?(?:passages|sources|documents) ",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Lower-case, collapse whitespace, drop thousands separators (4,200 == 4200)."""
    return _THOUSANDS.sub("", _WS.sub(" ", text.lower())).strip()


def evidence_matches(content: str, quotes: Sequence[str]) -> set[int]:
    norm = normalize(content)
    return {i for i, q in enumerate(quotes) if normalize(q) in norm}


@dataclass(frozen=True)
class RankedChunk:
    document: str  # corpus document stem
    content: str


def retrieval_metrics(q: Question, ranked: Sequence[RankedChunk], ks: Sequence[int] = KS) -> dict[str, float]:
    """hit@k, recall@k (share of evidence quotes found in the top-k), doc_hit@k, and reciprocal rank."""
    out: dict[str, float] = {}
    per_rank = [evidence_matches(c.content, q.evidence) for c in ranked]
    first = next((i for i, m in enumerate(per_rank) if m), None)
    out["rr"] = 1.0 / (first + 1) if first is not None else 0.0
    gold = set(q.gold_documents)
    for k in ks:
        found: set[int] = set().union(*per_rank[:k]) if per_rank[:k] else set()
        out[f"hit@{k}"] = 1.0 if found else 0.0
        out[f"recall@{k}"] = len(found) / len(q.evidence) if q.evidence else 0.0
        top_docs = {c.document for c in ranked[:k]}
        out[f"doc_hit@{k}"] = len(gold & top_docs) / len(gold) if gold else 0.0
    return out


def fact_coverage(answer: str, facts: Sequence[str]) -> tuple[int, int]:
    norm = normalize(answer)
    found = sum(any(normalize(alt) in norm for alt in fact_alternatives(f)) for f in facts)
    return found, len(facts)


def forbidden_hits(answer: str, forbidden: Sequence[str]) -> list[str]:
    norm = normalize(answer)
    return [f for f in forbidden if normalize(f) in norm]


def document_stem(name: str) -> str:
    return name.rsplit(".", 1)[0]


def citation_precision(cited_documents: Sequence[str], gold: Sequence[str]) -> float | None:
    """Share of citations that point at a gold document; None when nothing was cited."""
    if not cited_documents:
        return None
    gold_set = set(gold)
    return sum(document_stem(d) in gold_set for d in cited_documents) / len(cited_documents)


def is_refusal(answer: str, grounded: bool) -> bool:
    """The system declined: the evidence gate closed, or the answer says the sources lack it."""
    return (not grounded) or bool(_REFUSAL.search(answer))


def percentile(values: Sequence[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, math.ceil(p / 100 * len(ordered)) - 1)
    return float(ordered[idx])


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None
