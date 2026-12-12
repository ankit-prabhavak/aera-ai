"""Application settings, loaded from environment variables (and .env in development)."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False, env_ignore_empty=True)

    environment: Literal["development", "test", "production"] = "development"
    api_prefix: str = "/api/v1"

    # Database. Must use the asyncpg driver: postgresql+asyncpg://user:pw@host/db
    database_url: str

    # Auth
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=120)
    refresh_token_ttl_days: int = Field(default=7, ge=1, le=90)

    # HTTP
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    # Object storage (S3-compatible: Cloudflare R2, AWS S3, MinIO). "local" is for dev/tests only:
    # it writes to ephemeral disk and must not be used in production.
    storage_backend: Literal["s3", "local"] = "local"
    object_storage_endpoint: str | None = None
    object_storage_access_key: SecretStr | None = None
    object_storage_secret_key: SecretStr | None = None
    object_storage_bucket: str = "aera-documents"
    object_storage_region: str = "auto"
    # True on AWS (EKS): credentials come from the pod's IAM role (IRSA), so no keys are configured.
    object_storage_use_iam_role: bool = False
    local_storage_path: str = "./.local-storage"

    # Uploads
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    max_pdf_pages: int = Field(default=500, ge=1)
    max_docx_uncompressed_bytes: int = Field(default=100 * 1024 * 1024, ge=1024)

    # Chunking
    chunk_size: int = Field(default=1000, ge=100, le=8000)
    chunk_overlap: int = Field(default=150, ge=0)

    # Embeddings. embedding_dim must match the vector(N) column (migration 0002 uses 384).
    # Changing the model to a different dimension requires a new migration and a re-index.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    embedding_batch_size: int = Field(default=32, ge=1, le=256)

    # Ingestion worker
    run_ingestion_worker: bool = False  # set true to run the worker inside the API process
    ingestion_poll_seconds: float = Field(default=2.0, gt=0)
    ingestion_max_attempts: int = Field(default=3, ge=1, le=10)
    ingestion_backoff_seconds: int = Field(default=30, ge=1)
    ingestion_lock_timeout_seconds: int = Field(default=600, ge=30)

    # LLM gateway. No model is hardcoded: free tiers change, so models come from configuration.
    # With no model/key configured the assistant degrades to retrieval-only answers.
    llm_provider: Literal["openrouter", "groq", "gemini", "custom"] = "openrouter"
    llm_base_url: str | None = None  # required for "custom"; overrides the preset otherwise
    openrouter_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    custom_llm_api_key: SecretStr | None = None
    # Strong model for generation/analysis (OPENROUTER_MODEL is accepted as the spec'd alias).
    llm_model: str | None = Field(default=None, validation_alias=AliasChoices("llm_model", "openrouter_model"))
    llm_fast_model: str | None = None  # small model for query analysis; falls back to llm_model
    llm_fallback_models: Annotated[list[str], NoDecode] = []  # tried in order if a model is unavailable
    llm_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_max_retries: int = Field(default=3, ge=0, le=8)
    llm_backoff_base_seconds: float = Field(default=1.0, ge=0)
    # Optional flat prices (currency per 1,000 tokens) so analytics can show a cost estimate. Left unset,
    # no cost is shown: AERA never invents prices, and model pricing varies by provider and over time.
    llm_cost_per_1k_prompt_tokens: float | None = Field(default=None, ge=0)
    llm_cost_per_1k_completion_tokens: float | None = Field(default=None, ge=0)

    # Email (see app/email/sender.py). Resend is the production backend; "disabled" sends nothing.
    email_backend: Literal["disabled", "resend", "log"] = "disabled"
    resend_api_key: SecretStr | None = None
    email_from: str | None = None  # e.g. "AERA <no-reply@your-verified-domain.com>"
    # Public frontend origin used to build links in emails (password reset, invitations).
    app_base_url: str = "http://localhost:3000"
    # Number of reverse proxies in front of the API that append to X-Forwarded-For (0 = trust none).
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)
    # Shared with the Next.js BFF so it can vouch for the real client IP of login/register/refresh calls.
    bff_shared_secret: SecretStr | None = Field(default=None, min_length=32)
    # Fernet key (urlsafe base64, 32 bytes) for TOTP secrets. If unset it is derived from JWT_SECRET_KEY, which
    # means rotating the JWT secret would invalidate every enrolled authenticator: set this explicitly in production.
    mfa_encryption_key: SecretStr | None = None
    mfa_issuer: str = "AERA"
    email_verification_hours: int = Field(default=48, ge=1, le=336)
    password_reset_minutes: int = Field(default=30, ge=5, le=240)
    invitation_days: int = Field(default=7, ge=1, le=30)

    # LangSmith tracing is opt-in and records metadata only (see app/observability/tracing.py).
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "aera"
    langsmith_endpoint: str | None = None

    llm_max_output_tokens: int = Field(default=1024, ge=64, le=8192)

    # Retrieval
    retrieval_candidates: int = Field(default=30, ge=1, le=200)  # per retriever, before fusion
    retrieval_top_k: int = Field(default=6, ge=1, le=30)  # chunks sent to the model
    rrf_k: int = Field(default=60, ge=1)
    min_similarity: float = Field(default=0.30, ge=0, le=1)  # below this (and no keyword hit) = no evidence
    context_token_budget: int = Field(default=3000, ge=500)
    max_chunks_per_document: int = Field(default=3, ge=1)
    reranker_model: str | None = None  # e.g. a cross-encoder; unset disables reranking
    history_messages: int = Field(default=6, ge=0, le=20)

    # Agent workflows
    workflow_max_draft_attempts: int = Field(default=2, ge=1, le=5)  # draft -> verify loop bound
    workflow_max_search_calls: int = Field(default=4, ge=1, le=8)
    workflow_recursion_limit: int = Field(default=25, ge=5, le=100)  # hard LangGraph step cap
    workflow_stale_seconds: int = Field(default=120, ge=10)  # a 'running' execution idle this long is resumed
    workflow_recover_on_start: bool = True

    # Analysis tools (summarize / compare / extract)
    analysis_max_chunks: int = Field(default=60, ge=4, le=300)  # chunks read per document; more are sampled evenly
    analysis_batch_tokens: int = Field(default=3000, ge=500)  # context per map call
    analysis_concurrency: int = Field(default=3, ge=1, le=8)

    # Per-user limits and quotas (0 disables a quota). Rate limits are per user, per minute, in-process.
    user_rate_limit_chat: int = Field(default=20, ge=1)
    user_rate_limit_search: int = Field(default=60, ge=1)
    user_rate_limit_analysis: int = Field(default=10, ge=1)
    user_rate_limit_workflow: int = Field(default=10, ge=1)
    user_rate_limit_upload: int = Field(default=20, ge=1)
    llm_daily_tokens_per_user: int = Field(default=500_000, ge=0)
    llm_daily_tokens_per_org: int = Field(default=0, ge=0)
    workspace_storage_limit_bytes: int = Field(default=1024**3, ge=0)

    # Rate limiting. `auth_rate_limit` ("N/second|minute|hour") applies per client IP to unauthenticated auth routes.
    rate_limit_enabled: bool = True
    # "postgres" is shared by all API instances; "memory" is per process (single instance, tests).
    rate_limit_backend: Literal["postgres", "memory"] = "postgres"
    auth_rate_limit: str = "10/minute"
    # Account lockout: this many consecutive failures locks the account for the given minutes.
    login_max_failures: int = Field(default=5, ge=3, le=50)
    login_lockout_minutes: int = Field(default=15, ge=1, le=1440)

    @model_validator(mode="after")
    def _chunk_overlap_smaller_than_size(self) -> "Settings":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        return self

    @model_validator(mode="after")
    def _production_requirements(self) -> "Settings":
        """Fail at startup, not at the first upload or login, when production is misconfigured."""
        if self.environment != "production":
            return self
        problems: list[str] = []
        if self.storage_backend != "s3":
            problems.append("STORAGE_BACKEND must be s3 (local disk is ephemeral on most hosts)")
        elif self.object_storage_use_iam_role:
            if self.object_storage_access_key or self.object_storage_secret_key:
                problems.append(
                    "OBJECT_STORAGE_ACCESS_KEY and OBJECT_STORAGE_SECRET_KEY must not be set "
                    "when OBJECT_STORAGE_USE_IAM_ROLE=true (the IAM role supplies credentials)"
                )
        elif not (self.object_storage_access_key and self.object_storage_secret_key):
            problems.append("OBJECT_STORAGE_ACCESS_KEY and OBJECT_STORAGE_SECRET_KEY are required")
        if any(o.startswith(("http://localhost", "http://127.0.0.1")) for o in self.cors_origins):
            problems.append("CORS_ORIGINS must list the deployed frontend origin, not localhost")
        if any(o.startswith("http://") for o in self.cors_origins):
            problems.append("CORS_ORIGINS must use https in production")
        if not self.rate_limit_enabled:
            problems.append("RATE_LIMIT_ENABLED must stay true in production")
        if self.email_backend == "log":
            problems.append("EMAIL_BACKEND=log writes reset links to logs and is not allowed in production")
        if self.email_backend == "resend" and not (self.resend_api_key and self.email_from):
            problems.append("EMAIL_BACKEND=resend requires RESEND_API_KEY and EMAIL_FROM")
        if not self.app_base_url.startswith("https://"):
            problems.append("APP_BASE_URL must be the https frontend origin (it is used in email links)")
        if self.mfa_encryption_key is None:
            problems.append(
                "MFA_ENCRYPTION_KEY is required (without it TOTP secrets are keyed to JWT_SECRET_KEY, and "
                "rotating that would lock out every user with MFA)"
            )
        if problems:
            raise ValueError("Invalid production configuration: " + "; ".join(problems))
        return self

    @model_validator(mode="after")
    def _mfa_key_is_a_valid_fernet_key(self) -> "Settings":
        """A malformed key would otherwise only fail when someone first enrols, far from the cause."""
        if self.mfa_encryption_key is not None:
            from cryptography.fernet import Fernet

            try:
                Fernet(self.mfa_encryption_key.get_secret_value().encode())
            except ValueError as exc:
                raise ValueError("MFA_ENCRYPTION_KEY must be a Fernet key (32 url-safe base64-encoded bytes)") from exc
        return self

    @field_validator("llm_fallback_models", mode="before")
    @classmethod
    def _split_models(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must start with postgresql+asyncpg://")
        return value

    @field_validator("cors_origins")
    @classmethod
    def _no_wildcard_origin(cls, value: list[str]) -> list[str]:
        if "*" in value:
            raise ValueError("Wildcard CORS origin is not allowed; list explicit origins")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
