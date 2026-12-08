"""Optional LLM faithfulness check. Model-graded, so reports label it as such and it never feeds
the regression gate. The judge sees only the synthetic corpus's gold evidence, the question and
the answer, never a real tenant's data."""

from typing import Any

from pydantic import BaseModel

from app.evaluation.dataset import load_dataset
from app.llm.base import ChatMessage, LLMError
from app.llm.router import LLMRouter

_SYSTEM = (
    "You grade answers for faithfulness. Given the reference evidence, decide whether EVERY factual claim "
    "in the answer is supported by that evidence. Ignore citation markers like [1] and wording. "
    'Reply with JSON only: {"faithful": true|false}.'
)


class Verdict(BaseModel):
    faithful: bool


async def judge_one(llm: LLMRouter, question: str, evidence: list[str], answer: str) -> bool | None:
    prompt = (
        f"Question: {question}\n\nReference evidence:\n"
        + "\n".join(f"- {e}" for e in evidence)
        + f"\n\nAnswer to grade:\n{answer[:2000]}"
    )
    try:
        verdict = await llm.complete_json(
            [ChatMessage("system", _SYSTEM), ChatMessage("user", prompt)], Verdict, operation="eval_judge", tier="fast"
        )
    except (LLMError, ValueError):
        return None
    return verdict.faithful


async def add_judgement(report: dict[str, Any], llm: LLMRouter, cfg: Any) -> None:
    """Grades each answerable, non-refused answer; mutates `report` and drops the transient texts."""
    answers: dict[str, str] = report.pop("_answers", {})
    by_id = {q.id: q for q in load_dataset(cfg.dataset)}
    verdicts: list[bool] = []
    for qid, text in answers.items():
        q = by_id[qid]
        if not q.answerable:
            continue
        v = await judge_one(llm, q.question, list(q.evidence), text)
        if v is not None:
            verdicts.append(v)
    report["summary"]["judge"] = {
        "judged": len(verdicts),
        "faithful_rate": (sum(verdicts) / len(verdicts)) if verdicts else None,
    }
