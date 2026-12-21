# One image recipe for every Python service:  docker build -f services/Dockerfile --build-arg SERVICE=identity-service .
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN useradd --create-home --uid 10001 agn
# System packages some services need: ffmpeg (speech-language-service audio intake and Opus encoding),
# tesseract-ocr with Indic language packs (knowledge-service OCR fallback).
ARG APT_PACKAGES=""
RUN if [ -n "$APT_PACKAGES" ]; then apt-get update && apt-get install -y --no-install-recommends $APT_PACKAGES \
    && rm -rf /var/lib/apt/lists/*; fi

COPY libs/agn_common /app/libs/agn_common
RUN pip install /app/libs/agn_common

ARG SERVICE
COPY services/${SERVICE}/pyproject.toml /app/service/pyproject.toml
COPY services/${SERVICE} /app/service
RUN pip install /app/service
# Optional pinned model runtime (speech-language-service, RC-019): a normal requirements file plus one installed
# without dependencies, for packages whose metadata pins conflict with verified working versions.
RUN if [ -f /app/service/requirements-models.txt ]; then pip install -r /app/service/requirements-models.txt; fi \
    && if [ -f /app/service/requirements-models-nodeps.txt ]; then \
         pip install --no-deps -r /app/service/requirements-models-nodeps.txt; fi
COPY contracts /app/contracts

# Models are installed at pinned revisions by tools/download_models.py; services never download (AGN-DOC-20 §10)
ENV AGN_CONTRACTS_DIR=/app/contracts/events SERVICE_DIR=/app/service HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8100-8115 9100-9115
USER agn
# Apply migrations (if any), then serve. PORT is set per service in Compose.
CMD ["sh", "-c", "if [ -d $SERVICE_DIR/migrations/versions ]; then python -m agn_common.migrate $SERVICE_DIR; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --timeout-graceful-shutdown 20"]
