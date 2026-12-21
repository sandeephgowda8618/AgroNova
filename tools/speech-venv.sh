#!/usr/bin/env bash
# Build .venv-speech: speech-language-service with its pinned model runtime (RC-019), separate from .venv.
#   tools/speech-venv.sh && cd services/speech-language-service && ../../.venv-speech/bin/uvicorn app.main:app
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SVC=$ROOT/services/speech-language-service
PY=${PYTHON:-python3.12}
[ -d "$ROOT/.venv-speech" ] || "$PY" -m venv "$ROOT/.venv-speech"
PIP="$ROOT/.venv-speech/bin/pip"
"$PIP" install -q -e "$ROOT/libs/agn_common" -e "$SVC"
"$PIP" install -q -r "$SVC/requirements-models.txt"
"$PIP" install -q --no-deps -r "$SVC/requirements-models-nodeps.txt"
"$ROOT/.venv-speech/bin/python" -c "import parler_tts, transformers, torch; print('speech runtime ready:', 'transformers', transformers.__version__, 'torch', torch.__version__)"
