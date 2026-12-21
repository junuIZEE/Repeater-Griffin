#!/usr/bin/env sh
# Open the web dashboard (ranks the recorded CSV; no live measurement needed).
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" scripts/web_dashboard.py "$@"
