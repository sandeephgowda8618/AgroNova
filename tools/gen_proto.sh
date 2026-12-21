#!/usr/bin/env bash
# Generate Python gRPC stubs from contracts/proto into libs/agn_common/src/agn_proto (AP-02: contracts first).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PY=${PYTHON:-$ROOT/.venv/bin/python}; [ -x "$PY" ] || PY=python
OUT=$ROOT/libs/agn_common/src/agn_proto
rm -rf "$OUT" && mkdir -p "$OUT"
cd "$ROOT/contracts/proto"
"$PY" -m grpc_tools.protoc -I . --python_out="$OUT" --grpc_python_out="$OUT" --pyi_out="$OUT" $(find agronova -name '*.proto' | sort)
# Make every generated folder a package and rewrite absolute imports to live under agn_proto.
find "$OUT" -type d -exec touch {}/__init__.py \;
find "$OUT" -name '*_pb2*.py' -exec sed -i.bak -E 's/^from agronova\./from agn_proto.agronova./' {} \; -exec rm -f {}.bak \;
echo "generated $(find "$OUT" -name '*_pb2.py' | wc -l | tr -d ' ') proto modules"
