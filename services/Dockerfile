# syntax=docker/dockerfile:1
# One image recipe for every Python service:  docker build -f services/Dockerfile --build-arg SERVICE=identity-service .
# Base pinned by digest; dependencies installed only from the service's hash-locked lock (AGN-DOC-20 §10).

# Stage 1: install the locked third-party packages. A compiler is present here only, for the few packages published
# as source alone (IndicTransToolkit's Cython extension); the runtime image never carries one.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS deps
# Downloads are cached across builds in a BuildKit cache mount (never part of an image); hashes are checked every time
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
ARG SERVICE
# Every file checked against its SHA-256 (tools/lock_deps.py writes the locks). The build tools come first, from
# their own lock, and nothing is built in isolation: pip would fetch build backends without checking any hash. The
# no-deps lock holds packages whose metadata pins conflict with verified working versions (RC-019).
COPY services/${SERVICE}/requirements*.lock /app/locks/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --require-hashes --no-deps -r /app/locks/requirements-build.lock \
    && pip install --require-hashes --no-deps --no-build-isolation -r /app/locks/requirements.lock \
    && (pip check || (echo "lock is inconsistent: run tools/lock_deps.py" && false)) \
    && if [ -f /app/locks/requirements-nodeps.lock ]; then \
         pip install --require-hashes --no-deps --no-build-isolation -r /app/locks/requirements-nodeps.lock; fi
# (the no-deps packages are checked after the lock, not with pip check: their metadata pins are what RC-019 overrides)

# Stage 2: the runtime image.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN useradd --create-home --uid 10001 agn
# System packages some services need: ffmpeg (speech-language-service audio intake and Opus encoding),
# tesseract-ocr with Indic language packs (knowledge-service OCR fallback).
ARG APT_PACKAGES=""
RUN if [ -n "$APT_PACKAGES" ]; then apt-get update && apt-get install -y --no-install-recommends $APT_PACKAGES \
    && rm -rf /var/lib/apt/lists/*; fi
COPY --from=deps /usr/local /usr/local

ARG SERVICE
# Our own packages: built with the locked hatchling, nothing else fetched.
COPY libs/agn_common /app/libs/agn_common
RUN pip install --no-deps --no-build-isolation /app/libs/agn_common
COPY services/${SERVICE} /app/service
RUN pip install --no-deps --no-build-isolation /app/service
COPY contracts /app/contracts

# Models are installed at pinned revisions by tools/download_models.py; services never download (AGN-DOC-20 §10)
ENV AGN_CONTRACTS_DIR=/app/contracts/events SERVICE_DIR=/app/service HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
# The OpenMP runtime sizes its pool to every CPU the container sees (14 under Docker Desktop on the M4 Pro) whatever
# torch.set_num_threads says, and the extra threads fight the 2 compute threads each model service is budgeted
# (AGN-DOC-13 §8). Measured on the stack: one IndicTrans2 sentence took 9.4 s unset and 3.4 s at 2. Raise it together
# with AGN_THREADS.
ENV OMP_NUM_THREADS=2
EXPOSE 8100-8115 9100-9115
USER agn
# Apply migrations (if any), then serve. PORT is set per service in Compose.
CMD ["sh", "-c", "if [ -d $SERVICE_DIR/migrations/versions ]; then python -m agn_common.migrate $SERVICE_DIR; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --timeout-graceful-shutdown 20"]
