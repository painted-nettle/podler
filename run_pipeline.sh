#!/usr/bin/env bash
set -Eeuo pipefail

REPO="/home/g_subplot343/podler"
LOG_DIR="/home/g_subplot343/podler-logs"

mkdir -p "$LOG_DIR"
exec >> "$LOG_DIR/pipeline.log" 2>&1

echo
echo "===== Pipeline started: $(date -Is) ====="

cd "$REPO"

if [[ -n "$(git status --porcelain)" ]]; then
    echo "ERROR: Git working tree is not clean. Not updating or running."
    git status --short
    exit 1
fi

git pull --ff-only origin main
git log -1 --oneline

./venv/bin/python downloader.py
./venv/bin/python transcripter.py
./venv/bin/python card_builder.py

git add pods/ pod_states.csv
if ! git diff --cached --quiet; then
    git commit -m "Update podcast data"
    git push origin main
else
    echo "No podcast data changes to commit."
fi

echo "===== Pipeline finished: $(date -Is) ====="
