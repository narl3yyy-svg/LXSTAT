#!/usr/bin/env bash
# LXSTAT launcher — ./run.sh [FOLDER]
set -e
DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
    echo "LXSTAT needs python3 (it ships with Ubuntu)." >&2
    exit 1
fi
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
    echo "LXSTAT needs Python's built-in Tk module. On Ubuntu: sudo apt install python3-tk" >&2
    exit 1
fi

exec python3 "$DIR/lxstat.py" "$@"
