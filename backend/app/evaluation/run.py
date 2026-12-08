"""CLI: python -m app.evaluation.run [options]

Uses the configured embedder, reranker and LLM (see .env). Writes JSON + Markdown reports and exits
non-zero if a regression gate fails. Runs against the database in DATABASE_URL: point it at a
dev/scratch database (it creates and removes its own throwaway organization).
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

# Evaluation fires many questions from one throwaway user; lift quotas/limits before settings load.
os.environ.setdefault("LLM_DAILY_TOKENS_PER_USER", "0")
os.environ.setdefault("LLM_DAILY_TOKENS_PER_ORG", "0")
os.environ["RATE_LIMIT_ENABLED"] = "false"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    from app.evaluation.dataset import DEFAULT_CORPUS, DEFAULT_DATASET

    p = argparse.ArgumentParser(prog="app.evaluation.run", description=__doc__)
    p.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    p.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p.add_argument("--out", type=Path, default=Path("evaluation/results"), help="directory for report files")
    p.add_argument("--limit", type=int, help="only the first N questions")
    p.add_argument("--retrieval-only", action="store_true", help="skip answer generation (no LLM needed)")
    p.add_argument("--baseline-embedder", action="store_true",
                   help="use the lexical hashing baseline instead of the real model (plumbing check only)")  # fmt: skip
    p.add_argument("--judge", action="store_true", help="add an LLM faithfulness check (labelled as model-graded)")
    p.add_argument("--keep", action="store_true", help="keep the throwaway organization afterwards")
    p.add_argument("--min-hit-rate", type=float, help="fail if retrieval hit@5 is below this (0-1)")
    p.add_argument("--min-fact-coverage", type=float, help="fail if answer fact coverage is below this (0-1)")
    return p.parse_args(argv)


async def amain(args: argparse.Namespace) -> int:
    from app.core.config import get_settings
    from app.evaluation.baseline import HashingBaselineEmbedder
    from app.evaluation.report import gate_failures, render_markdown
    from app.evaluation.runner import RunConfig, run_evaluation
    from app.llm.factory import get_llm
    from app.rag.embeddings import get_embedder
    from app.rag.rerank import build_reranker

    settings = get_settings()
    llm = None if args.retrieval_only else get_llm()
    if not args.retrieval_only and llm is None:
        print("No LLM configured (set OPENROUTER_API_KEY etc.); use --retrieval-only to skip answers.", file=sys.stderr)
        return 2
    embedder = HashingBaselineEmbedder() if args.baseline_embedder else get_embedder()
    cfg = RunConfig(
        dataset=args.dataset, corpus=args.corpus, embedder=embedder, embedder_label=embedder.model_name,
        llm=llm, reranker=build_reranker(settings.reranker_model), retrieval_only=args.retrieval_only,
        limit=args.limit, keep=args.keep,
    )  # fmt: skip
    report = await run_evaluation(cfg, keep_answers=args.judge and llm is not None)
    if args.judge and llm is not None:
        from app.evaluation.judge import add_judgement

        await add_judgement(report, llm, cfg)
    report.pop("_answers", None)  # answer text is never written to disk
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    markdown = render_markdown(report)
    (args.out / "report.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    failures = gate_failures(
        report["summary"], min_hit_rate=args.min_hit_rate, min_fact_coverage=args.min_fact_coverage
    )
    for f in failures:
        print(f"GATE FAILED: {f}", file=sys.stderr)
    return 1 if failures else 0


def main() -> None:
    sys.exit(asyncio.run(amain(parse_args())))


if __name__ == "__main__":
    main()
