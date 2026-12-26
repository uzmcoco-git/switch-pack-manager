#!/bin/sh
set -eu
umask 077
case "$(uname -s)" in
    Linux|Darwin) ;;
    *) echo "Switch Pack Manager supports Linux and macOS only." >&2; exit 1 ;;
esac
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
cd "$ROOT"
PYTHON_BIN=${PYTHON:-python3}
"$PYTHON_BIN" -c 'import sys, tkinter; assert sys.version_info >= (3, 11), "Python 3.11+ required"' || {
    echo "Install Python 3.11+, venv and Tk support first; see README." >&2
    exit 1
}
DATA=$("$PYTHON_BIN" -c 'from src.runtime import app_data_dir; print(app_data_dir())')
mkdir -p "$DATA"
VENV="$DATA/venv"
if [ ! -x "$VENV/bin/python" ]; then
    "$PYTHON_BIN" -m venv "$VENV"
fi
if ! cmp -s requirements.txt "$VENV/requirements-installed.txt"; then
    echo "Installing Switch Pack Manager dependencies into a private virtual environment..."
    "$VENV/bin/python" -m pip install -r requirements.txt
    cp requirements.txt "$VENV/requirements-installed.txt"
fi
exec "$VENV/bin/python" "$ROOT/switch_pack_manager.py" "$@"
