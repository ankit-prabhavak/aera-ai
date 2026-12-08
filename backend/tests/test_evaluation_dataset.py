from collections import Counter

from app.core.config import Settings
from app.evaluation.dataset import (
    CATEGORIES,
    DEFAULT_CORPUS,
    DEFAULT_DATASET,
    Question,
    load_corpus,
    load_dataset,
    validate,
)
from app.ingestion.chunking import chunk_segments
from app.ingestion.extractors import extract


def test_dataset_is_large_enough_and_covers_every_category() -> None:
    questions = load_dataset(DEFAULT_DATASET)
    assert len(questions) >= 50
    assert {q.category for q in questions} == CATEGORIES
    assert sum(not q.answerable for q in questions) >= 10


def test_dataset_is_consistent_with_corpus() -> None:
    assert validate(load_dataset(DEFAULT_DATASET), load_corpus(DEFAULT_CORPUS)) == []


def test_every_evidence_quote_sits_inside_one_real_chunk() -> None:
    """Retrieval hits are judged by evidence-in-chunk, so a quote split across chunks could never hit."""
    settings = Settings()
    chunks: dict[str, list[str]] = {}
    for stem in load_corpus(DEFAULT_CORPUS):
        data = (DEFAULT_CORPUS / f"{stem}.md").read_bytes()
        segments, _ = extract("md", data, settings)
        drafts = chunk_segments(segments, chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap)
        chunks[stem] = [d.content for d in drafts]
    for q in load_dataset(DEFAULT_DATASET):
        for quote in q.evidence:
            assert any(quote in c for d in q.gold_documents for c in chunks[d]), (q.id, quote)


def test_ids_are_unique() -> None:
    ids = [q.id for q in load_dataset(DEFAULT_DATASET)]
    assert not [i for i, n in Counter(ids).items() if n > 1]


def test_validator_flags_problems() -> None:
    corpus = {"doc": "The limit is 5 days."}
    bad = [
        Question("a", "q?", "factual", True, ("doc",), ("The limit is 9 days.",), ("9",)),
        Question("a", "q?", "nonsense", True, ("missing",), (), ()),
        Question("c", "q?", "unanswerable", False, (), ("x",), ()),
    ]
    problems = validate(bad, corpus)
    text = "\n".join(problems)
    for expected in (
        "duplicate id a",
        "evidence not found",
        "required fact not in gold",
        "unknown category",
        "unknown gold document",
        "must not list evidence",
    ):
        assert expected in text
