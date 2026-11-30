#!/bin/sh

set -eu
cd "$(dirname "$0")"

if [ "$#" -eq 0 ]; then
    set -- --port 0 --open
fi

if [ -x ../../.venv/bin/python ]; then
    exec ../../.venv/bin/python serve.py "$@"
fi

exec python3 serve.py "$@"
