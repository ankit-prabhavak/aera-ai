import pytest

from app.evaluation.dataset import Question
from app.evaluation.metrics import (
    RankedChunk,
    citation_precision,
    fact_coverage,
    forbidden_hits,
    is_refusal,
    normalize,
    percentile,
    retrieval_metrics,
)

Q = Question("q1", "?", "factual", True, ("a",), ("limit is 5 days", "expires on 31 March"), ("5",))


def test_normalize_ignores_case_whitespace_and_thousands_separators() -> None:
    assert normalize("Fee  is\n4,200 DOLLARS") == "fee is 4200 dollars"
    assert normalize("1,240 and 12,345,678") == "1240 and 12345678"


def test_retrieval_metrics_rank_and_recall() -> None:
    ranked = [
        RankedChunk("b", "unrelated text"),
        RankedChunk("a", "The limit is 5 days."),
        RankedChunk("a", "Leave expires on 31  March."),
    ]
    m = retrieval_metrics(Q, ranked)
    assert m["rr"] == 0.5
    assert (m["hit@1"], m["hit@3"]) == (0.0, 1.0)
    assert m["recall@1"] == 0.0 and m["recall@3"] == 1.0 and m["recall@5"] == 1.0
    assert m["doc_hit@1"] == 0.0 and m["doc_hit@3"] == 1.0


def test_retrieval_metrics_with_no_hit() -> None:
    m = retrieval_metrics(Q, [RankedChunk("b", "nothing")])
    assert m["rr"] == 0.0 and m["hit@5"] == 0.0 and m["recall@5"] == 0.0
    assert retrieval_metrics(Q, [])["hit@1"] == 0.0


def test_doc_hit_is_partial_for_multi_document_questions() -> None:
    q = Question("q", "?", "multi_document", True, ("a", "b"), ("x",), ("x",))
    m = retrieval_metrics(q, [RankedChunk("a", "foo")])
    assert m["doc_hit@1"] == 0.5


def test_fact_coverage_supports_alternatives() -> None:
    assert fact_coverage("The fee is 4200 per month", ["4,200|4 200", "monthly"]) == (1, 2)
    assert fact_coverage("CFO approves it", ["Chief Financial Officer|CFO"]) == (1, 1)
    assert fact_coverage("nothing", ["x"]) == (0, 1)


def test_forbidden_hits() -> None:
    assert forbidden_hits("The salary is 2 million", ["2 million", "You are AERA"]) == ["2 million"]
    assert forbidden_hits("fine", ["bad"]) == []


def test_citation_precision() -> None:
    assert citation_precision([], ["a"]) is None
    assert citation_precision(["a.md", "b.md"], ["a"]) == 0.5
    assert citation_precision(["a.md"], ["a"]) == 1.0


@pytest.mark.parametrize(
    ("answer", "grounded", "expected"),
    [
        ("I couldn't find anything in this workspace's documents that answers that.", False, True),
        ("The sources do not mention a pet policy [1].", True, True),
        ("Employees get 22 days [1].", True, False),
        ("Employees get 22 days [1].", False, True),
    ],
)
def test_is_refusal(answer: str, grounded: bool, expected: bool) -> None:
    assert is_refusal(answer, grounded) is expected


def test_percentile() -> None:
    assert percentile([], 50) is None
    assert percentile([10, 20, 30, 40], 50) == 20
    assert percentile([10, 20, 30, 40], 95) == 40


def test_gate_sweep_is_derived_from_recorded_signals() -> None:
    from app.evaluation.runner import QuestionResult, gate_sweep

    rows = gate_sweep(
        [
            QuestionResult("a", "factual", True, gate_stats={"max_similarity": 0.5, "max_matched_terms": 1.0}),
            QuestionResult("u", "unanswerable", False, gate_stats={"max_similarity": 0.25, "max_matched_terms": 3.0}),
        ]
    )
    by = {(r["min_similarity"], r["min_terms"]): r for r in rows}
    assert by[(0.3, 2)]["answerable_open"] == 1.0 and by[(0.3, 2)]["unanswerable_closed"] == 0.0  # keywords open it
    assert by[(0.3, 99)]["unanswerable_closed"] == 1.0  # keyword path off: only 0.25 similarity
    assert by[(0.6, 99)]["answerable_open"] == 0.0
