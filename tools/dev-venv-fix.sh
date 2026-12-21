#!/usr/bin/env bash
# macOS may flag new files in .venv as hidden; Python 3.12 then skips editable-install .pth files.
# This adds a sitecustomize.py (a normal module, unaffected) that puts libs/agn_common/src on sys.path.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SP=$("$ROOT/.venv/bin/python" -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
cat > "$SP/sitecustomize.py" <<PY
import sys
_SRC = "$ROOT/libs/agn_common/src"
if _SRC not in sys.path:
    sys.path.append(_SRC)
PY
echo "sitecustomize installed in $SP"
