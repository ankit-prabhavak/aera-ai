from datetime import date, datetime

from pydantic import BaseModel


class DailyPoint(BaseModel):
    date: date
    queries: int


class QualityStats(BaseModel):
    answers: int
    grounded: int
    degraded: int
    no_evidence: int
    grounded_rate: float | None  # None when there were no answers in the window
    degraded_rate: float | None
    no_evidence_rate: float | None


class LatencyStats(BaseModel):
    samples: int
    p50_ms: float | None
    p95_ms: float | None


class FeedbackStats(BaseModel):
    up: int
    down: int


class UsageRow(BaseModel):
    operation: str
    model: str
    calls: int
    failures: int
    prompt_tokens: int
    completion_tokens: int
    avg_latency_ms: float | None


class UsageTotals(BaseModel):
    calls: int
    failures: int
    prompt_tokens: int
    completion_tokens: int
    # Only set when both per-1k prices are configured; otherwise null. Never guessed.
    estimated_cost: float | None


class DocumentStats(BaseModel):
    by_status: dict[str, int]
    total: int
    total_size_bytes: int


class AnalyticsOut(BaseModel):
    window_days: int
    since: datetime
    daily: list[DailyPoint]
    quality: QualityStats
    latency: LatencyStats
    feedback: FeedbackStats
    usage: list[UsageRow]
    usage_totals: UsageTotals
    documents: DocumentStats
    workflows: dict[str, int]
    categories: dict[str, int]
