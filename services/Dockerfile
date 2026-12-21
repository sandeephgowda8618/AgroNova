# One image recipe for every Python service:  docker build -f services/Dockerfile --build-arg SERVICE=identity-service .
# Base pinned by digest; dependencies installed only from the service's hash-locked lock (AGN-DOC-20 §10).
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN useradd --create-home --uid 10001 agn
# System packages some services need: ffmpeg (speech-language-service audio intake and Opus encoding),
# tesseract-ocr with Indic language packs (knowledge-service OCR fallback).
ARG APT_PACKAGES=""
RUN if [ -n "$APT_PACKAGES" ]; then apt-get update && apt-get install -y --no-install-recommends $APT_PACKAGES \
    && rm -rf /var/lib/apt/lists/*; fi

ARG SERVICE
# Third-party packages first, every file checked against its SHA-256 (tools/lock_deps.py writes the locks). The
# no-deps lock holds packages whose metadata pins conflict with verified working versions (RC-019).
COPY services/${SERVICE}/requirements*.lock /app/locks/
RUN pip install --require-hashes --no-deps -r /app/locks/requirements.lock \
    && if [ -f /app/locks/requirements-nodeps.lock ]; then \
         pip install --require-hashes --no-deps -r /app/locks/requirements-nodeps.lock; fi \
    && pip check || (echo "lock is inconsistent: run tools/lock_deps.py" && false)

# Our own packages: built with the locked hatchling, nothing else fetched.
COPY libs/agn_common /app/libs/agn_common
RUN pip install --no-deps --no-build-isolation /app/libs/agn_common
COPY services/${SERVICE} /app/service
RUN pip install --no-deps --no-build-isolation /app/service
COPY contracts /app/contracts

# Models are installed at pinned revisions by tools/download_models.py; services never download (AGN-DOC-20 §10)
ENV AGN_CONTRACTS_DIR=/app/contracts/events SERVICE_DIR=/app/service HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8100-8115 9100-9115
USER agn
# Apply migrations (if any), then serve. PORT is set per service in Compose.
CMD ["sh", "-c", "if [ -d $SERVICE_DIR/migrations/versions ]; then python -m agn_common.migrate $SERVICE_DIR; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --timeout-graceful-shutdown 20"]
