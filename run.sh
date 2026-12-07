#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if command -v python3 >/dev/null 2>&1 && python3 -c "import sys" >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1 && python -c "import sys" >/dev/null 2>&1; then
    PYTHON_BIN="python"
else
    echo "ERRO: Interpretador Python 3 funcional nao encontrado no PATH." >&2
    exit 1
fi

exec "$PYTHON_BIN" "$SCRIPT_DIR/src/cli.py" "$@"
