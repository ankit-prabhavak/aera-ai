# syntax=docker/dockerfile:1
# Build args:
#   INSTALL_ML=true   include Sentence Transformers (CPU PyTorch) and bake the embedding model into the image.
#                     Needs roughly 1.5 GB RAM at runtime. Set false for a small image that has no embedder
#                     (indexing then fails loudly; use only for API-only experiments).
FROM python:3.12-slim AS builder
ARG INSTALL_ML=true
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt requirements-ml.txt ./
RUN pip install -r requirements.txt
RUN if [ "$INSTALL_ML" = "true" ]; then \
      pip install torch --index-url https://download.pytorch.org/whl/cpu && \
      pip install -r requirements-ml.txt; \
    fi
# Bake model weights into the image so cold starts never depend on Hugging Face being reachable.
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
ENV HF_HOME=/opt/hf
# Create the directory even when no model is baked in, so the runtime stage's COPY never fails.
RUN mkdir -p /opt/hf
RUN if [ "$INSTALL_ML" = "true" ]; then \
      python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('${EMBEDDING_MODEL}')"; \
    fi

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/opt/venv/bin:$PATH" \
    HF_HOME=/opt/hf HF_HUB_OFFLINE=1
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /opt/hf /opt/hf
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
# Run as an unprivileged user.
RUN useradd --create-home --uid 1001 aera && chown -R aera:aera /app
USER aera
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health',timeout=4)"
# Migrations run on start (single instance). With several replicas, run `alembic upgrade head` as a
# separate release step instead and override CMD (see docs/deployment.md).
# uvicorn's own proxy-header rewriting is off: with a wildcard it trusts a client-supplied X-Forwarded-For.
# app.api.deps.client_ip reads the header instead, honouring only TRUSTED_PROXY_COUNT hops from the right.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-proxy-headers"]
