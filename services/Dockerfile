# One image recipe for every Python service:  docker build -f services/Dockerfile --build-arg SERVICE=identity-service .
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN useradd --create-home --uid 10001 agn

COPY libs/agn_common /app/libs/agn_common
RUN pip install /app/libs/agn_common

ARG SERVICE
COPY services/${SERVICE}/pyproject.toml /app/service/pyproject.toml
COPY services/${SERVICE} /app/service
RUN pip install /app/service
COPY contracts /app/contracts

ENV AGN_CONTRACTS_DIR=/app/contracts/events SERVICE_DIR=/app/service
EXPOSE 8100-8115 9100-9115
USER agn
# Apply migrations (if any), then serve. PORT is set per service in Compose.
CMD ["sh", "-c", "if [ -d $SERVICE_DIR/migrations/versions ]; then python -m agn_common.migrate $SERVICE_DIR; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
