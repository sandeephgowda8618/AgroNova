#!/usr/bin/env bash
# ADR-016: run llama.cpp's llama-server natively on the macOS host (Metal) for MDL-01.
# 2 parallel slots × 4,096-token context (AGN-DOC-13 §6) → total context 8,192.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
STORE=${AGN_MODEL_STORE:-$ROOT/ml/models}
MODEL=$STORE/qwen3-1.7b-q4km/current/Qwen3-1.7B-Q4_K_M.gguf
[ -f "$MODEL" ] || { echo "model missing: run .venv/bin/python tools/download_models.py qwen3-1.7b-q4km" >&2; exit 1; }
exec llama-server -m "$MODEL" --host "${AGN_LLAMA_HOST:-127.0.0.1}" --port "${AGN_LLAMA_PORT:-8081}" \
  -c 8192 -np 2 -ngl 99 --jinja --alias qwen3-1.7b-q4km --metrics "$@"
