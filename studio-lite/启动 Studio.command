#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ -x "../.venv/bin/python" ]; then
  exec "../.venv/bin/python" -B app.py --launch
fi
exec python3 -B app.py --launch
