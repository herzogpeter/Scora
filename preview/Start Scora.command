#!/bin/bash
cd "$(dirname "$0")" || exit 1
if command -v uv >/dev/null; then
    uv run --no-project --python 3.11 start_scora.py "$@" && exit 0
elif command -v python3 >/dev/null; then
    python3 start_scora.py "$@" && exit 0
else
    echo "Install Python 3.11 from python.org, then try again."
fi
read -r -p "See START HERE.txt for help. Press Return to close."
exit 1
