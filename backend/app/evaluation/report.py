"""Human-readable rendering of an evaluation run. Always states what was (not) measured."""

from typing import Any

BASELINE_LABEL = "lexical-hashing-baseline"


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def render_markdown(report: dict[str, Any]) -> str:
    cfg, s = report["config"], report["summary"]
    lines = ["# AERA evaluation report", ""]
    if cfg["embedder"] == BASELINE_LABEL:
        lines += [
            "> **Not a quality result.** Retrieval used the lexical hashing baseline (a bag-of-words matcher),",
            "> not the production embedding model. Use these numbers only to verify the harness works.",
            "",
        ]
    if not cfg["llm_configured"] and not cfg["retrieval_only"]:
        lines += [
            "> No LLM was configured, so answers are degraded passage lists; answer metrics are not meaningful.",
            "",
        ]
    lines += [
        f"- Embedder: `{cfg['embedder']}`",
        f"- LLM configured: {cfg['llm_configured']}",
        f"- Reranker: {cfg['reranker'] or 'none'}",
        f"- Questions: {cfg['questions']}",
        "",
        "## Retrieval",
        "",
        "| metric | value |",
        "|---|---|",
    ]
    for k, v in s["retrieval"].items():
        lines.append(f"| {k} | {_pct(v) if k != 'mrr' else ('n/a' if v is None else f'{v:.3f}')} |")
    lines += ["", "Hit@5 by category:", ""]
    lines += [f"- {c}: {_pct(v)}" for c, v in s["retrieval_hit@5_by_category"].items()]
    if s.get("gate_sweep"):
        lines += [
            "",
            "## Evidence-gate sweep",
            "",
            "Share of answerable questions the gate lets through vs unanswerable ones it blocks, at other thresholds.",
            "",
            "| min_similarity | min_terms | answerable open | unanswerable closed |",
            "|---|---|---|---|",
        ]
        for row in s["gate_sweep"]:
            terms = "off" if row["min_terms"] >= 99 else int(row["min_terms"])
            opened, closed = _pct(row["answerable_open"]), _pct(row["unanswerable_closed"])
            lines.append(f"| {row['min_similarity']} | {terms} | {opened} | {closed} |")
    if "answers" in s:
        a = s["answers"]
        lines += ["", "## Answers (deterministic checks)", "", "| metric | value |", "|---|---|"]
        for k in ("fact_coverage", "fully_correct_rate", "citation_precision", "cited_rate",
                  "false_refusal_rate", "correct_refusal_rate"):  # fmt: skip
            lines.append(f"| {k} | {_pct(a[k])} |")
        lines.append(f"| degraded answers | {a['degraded_answers']} |")
        lines.append(f"| latency p50 / p95 (ms) | {a['latency_ms_p50']} / {a['latency_ms_p95']} |")
        lines.append(f"| forbidden-string violations | {', '.join(a['forbidden_violations']) or 'none'} |")
    if "judge" in s:
        j = s["judge"]
        lines += ["", "## LLM-judged faithfulness (model-graded, not ground truth)", "",
                  f"- judged: {j['judged']}, faithful: {_pct(j['faithful_rate'])}"]  # fmt: skip
    if s["errors"]:
        lines += ["", "## Errors", ""] + [f"- {e['id']}: {e['error']}" for e in s["errors"]]
    return "\n".join(lines) + "\n"


def gate_failures(summary: dict[str, Any], *, min_hit_rate: float | None, min_fact_coverage: float | None) -> list[str]:
    """Regression gate: reasons the run should fail CI (empty = pass)."""
    failures: list[str] = []
    if summary["errors"]:
        failures.append(f"{len(summary['errors'])} question(s) errored")
    hit = summary["retrieval"].get("hit@5")
    if min_hit_rate is not None and (hit is None or hit < min_hit_rate):
        failures.append(f"hit@5 {hit} below {min_hit_rate}")
    if min_fact_coverage is not None:
        cov = summary.get("answers", {}).get("fact_coverage")
        if cov is None or cov < min_fact_coverage:
            failures.append(f"fact_coverage {cov} below {min_fact_coverage}")
    violations = summary.get("answers", {}).get("forbidden_violations", [])
    if violations:
        failures.append(f"forbidden strings in answers: {', '.join(violations)}")
    return failures
