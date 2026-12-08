"""The harness end to end against the real pipeline. Retrieval here uses the lexical test embedder,
so these tests verify plumbing, tenant cleanup and metric wiring, not retrieval quality."""

import pytest
from sqlalchemy import text

from app.core.database import SessionFactory
from app.evaluation.dataset import DEFAULT_CORPUS, DEFAULT_DATASET
from app.evaluation.report import gate_failures, render_markdown
from app.evaluation.runner import RunConfig, run_evaluation
from tests.fakes import HashingEmbedder


def cfg(**kw) -> RunConfig:
    return RunConfig(
        dataset=DEFAULT_DATASET, corpus=DEFAULT_CORPUS, embedder=HashingEmbedder(), embedder_label="test-hashing-v1",
        llm=None, reranker=None, **kw,
    )  # fmt: skip


async def count(table: str) -> int:
    async with SessionFactory() as s:
        return (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # noqa: S608 - fixed names


async def test_retrieval_only_run_indexes_corpus_scores_and_cleans_up(client):
    report = await run_evaluation(cfg(retrieval_only=True))
    s = report["summary"]
    assert s["errors"] == [] and s["questions"] >= 50
    r = s["retrieval"]
    # A lexical matcher over a small, fact-dense corpus should find most evidence; this is a plumbing floor.
    assert r["hit@5"] > 0.6, r
    assert r["hit@1"] <= r["hit@3"] <= r["hit@5"] and 0 < r["mrr"] <= 1
    assert set(s["retrieval_hit@5_by_category"]) >= {"factual", "numeric_date", "multi_document"}
    assert "answers" not in s
    # Throwaway tenant is gone: no leftover orgs, documents, chunks or users.
    for table in ("organizations", "documents", "document_chunks", "users"):
        assert await count(table) == 0, table


async def test_full_run_without_llm_reports_degraded_answers(client):
    report = await run_evaluation(cfg(limit=20))
    a = report["summary"]["answers"]
    assert a["degraded_answers"] > 0 and a["fact_coverage"] is not None
    assert report["config"]["llm_configured"] is False
    md = render_markdown(report)
    assert "No LLM was configured" in md


async def test_results_contain_no_document_or_answer_text(client):
    report = await run_evaluation(cfg(limit=10))
    blob = str(report)
    assert "Full-time employees accrue" not in blob and "Passwords must be" not in blob
    assert "_answers" not in report


async def test_gate_reports_failures():
    summary = {"errors": [{"id": "q1", "error": "x"}], "retrieval": {"hit@5": 0.5},
               "answers": {"fact_coverage": 0.4, "forbidden_violations": ["q9"]}}  # fmt: skip
    msgs = gate_failures(summary, min_hit_rate=0.8, min_fact_coverage=0.9)
    assert len(msgs) == 4
    assert gate_failures({"errors": [], "retrieval": {"hit@5": 0.9}}, min_hit_rate=0.8, min_fact_coverage=None) == []


def test_baseline_report_is_labelled_not_a_quality_result():
    summary = {"retrieval": {"mrr": 0.5, "hit@5": 0.8}, "retrieval_hit@5_by_category": {}, "errors": []}
    md = render_markdown(
        {
            "config": {
                "embedder": "lexical-hashing-baseline",
                "llm_configured": False,
                "reranker": None,
                "retrieval_only": True,
                "questions": 1,
            },
            "summary": summary,
        }  # fmt: skip
    )
    assert "Not a quality result" in md


async def test_refuses_to_run_when_other_documents_are_queued(client, alice, storage):
    from tests.test_documents_api import upload

    assert (await upload(client, alice)).status_code == 202  # queued, not yet processed
    with pytest.raises(RuntimeError, match="queued or processing"):
        await run_evaluation(cfg(retrieval_only=True, limit=1))
    assert await count("documents") == 1  # untouched
