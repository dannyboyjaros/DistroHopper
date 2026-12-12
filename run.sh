#!/usr/bin/env bash
# Portable launcher. Creates a local virtualenv on first run.
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PYTHON="${PYTHON:-python3}"
VENV="${DISTROHOPPER_VENV:-$HERE/.venv}"

if [ ! -x "$VENV/bin/python" ]; then
    echo "DistroHopper: creating virtual environment in $VENV"
    "$PYTHON" -m venv "$VENV"
    "$VENV/bin/python" -m pip install --upgrade pip
    "$VENV/bin/python" -m pip install -r "$HERE/requirements.txt"
fi

exec "$VENV/bin/python" -m distrohopper "$@"
