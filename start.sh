#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || python3.13 -m venv .venv
if [ ! -f .venv/installed.ok ]; then
  if [ "$(uname)" = Linux ]; then INDEX="--index-url https://download.pytorch.org/whl/cpu"; fi
  .venv/bin/pip install torch==2.15.0 torchvision==0.29.2 $INDEX
  .venv/bin/pip install -r requirements.txt
  touch .venv/installed.ok
fi
[ -f models/clip_b32_datacomp.ts ] || .venv/bin/python -m server.ambulance || true
read -r -s -p "Choose a dashboard password for this session: " APP_PASSWORD; echo
export APP_PASSWORD
echo "Open http://127.0.0.1:8000  (username: officer)"
exec .venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
