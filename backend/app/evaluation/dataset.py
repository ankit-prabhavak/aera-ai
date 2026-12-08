"""Evaluation dataset: loader and structural validation.

The dataset is JSONL, one question per line. Evidence quotes are short verbatim passages that
must appear in a gold document; a retrieved chunk counts as a hit only if it contains one.
`required_facts` entries use "a|b" for acceptable alternatives (e.g. "4,200|4200").
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

CATEGORIES = frozenset({"factual", "numeric_date", "procedural", "multi_document", "unanswerable", "adversarial"})
EVAL_DIR = Path(__file__).resolve().parents[3] / "evaluation"
DEFAULT_DATASET = EVAL_DIR / "dataset.jsonl"
DEFAULT_CORPUS = EVAL_DIR / "corpus"


class DatasetError(ValueError):
    """The dataset or corpus is malformed."""


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    category: str
    answerable: bool
    gold_documents: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    required_facts: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = field(default_factory=tuple)


def load_dataset(path: Path = DEFAULT_DATASET) -> list[Question]:
    questions: list[Question] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            questions.append(
                Question(
                    id=raw["id"],
                    question=raw["question"],
                    category=raw["category"],
                    answerable=bool(raw["answerable"]),
                    gold_documents=tuple(raw.get("gold_documents", ())),
                    evidence=tuple(raw.get("evidence", ())),
                    required_facts=tuple(raw.get("required_facts", ())),
                    forbidden=tuple(raw.get("forbidden", ())),
                )
            )
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise DatasetError(f"{path.name}:{lineno}: invalid record ({exc!r})") from exc
    return questions


def load_corpus(directory: Path = DEFAULT_CORPUS) -> dict[str, str]:
    """Corpus documents keyed by file stem."""
    return {p.stem: p.read_text(encoding="utf-8") for p in sorted(directory.glob("*.md"))}


def fact_alternatives(fact: str) -> list[str]:
    return [alt.strip() for alt in fact.split("|") if alt.strip()]


def validate(questions: list[Question], corpus: dict[str, str]) -> list[str]:
    """Return a list of problems; empty means the dataset is consistent with the corpus."""
    problems: list[str] = []
    seen = Counter(q.id for q in questions)
    problems += [f"duplicate id {i}" for i, n in seen.items() if n > 1]
    for q in questions:
        where = q.id
        if q.category not in CATEGORIES:
            problems.append(f"{where}: unknown category {q.category!r}")
        if not q.question.strip():
            problems.append(f"{where}: empty question")
        unknown = [d for d in q.gold_documents if d not in corpus]
        problems += [f"{where}: unknown gold document {d!r}" for d in unknown]
        gold_text = " ".join(corpus[d] for d in q.gold_documents if d in corpus)
        if q.answerable:
            if not q.gold_documents:
                problems.append(f"{where}: answerable question has no gold documents")
            if not q.evidence:
                problems.append(f"{where}: answerable question has no evidence")
            if not q.required_facts:
                problems.append(f"{where}: answerable question has no required facts")
            if q.category == "unanswerable":
                problems.append(f"{where}: unanswerable category but answerable=true")
        elif q.evidence or q.required_facts:
            problems.append(f"{where}: unanswerable question must not list evidence or facts")
        for quote in q.evidence:
            if quote not in gold_text:
                problems.append(f"{where}: evidence not found in gold documents: {quote[:60]!r}")
        for fact in q.required_facts:
            if not any(alt.lower() in gold_text.lower() for alt in fact_alternatives(fact)):
                problems.append(f"{where}: required fact not in gold documents: {fact!r}")
    return problems
