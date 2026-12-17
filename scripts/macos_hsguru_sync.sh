#!/bin/bash
# One incremental cycle for a Mac launchd job.
# Discovers listings only when the local inbox has files; otherwise tries the
# public HSGuru URL once. Cloudflare 403 stops that cycle without a bypass.
# Newly downloaded XML is packed and uploaded to the replays-standard prerelease.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LISTING="${HSGURU_LISTING_DIR:-$ROOT/.work/hsguru-daemon/listings}"
OUT="${HSGURU_OUTPUT_DIR:-$ROOT/.work/hsguru-daemon/output}"
PY="${HSGURU_PYTHON:-python3}"

mkdir -p "$LISTING" "$OUT"
cd "$ROOT"

echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) repo=$ROOT ==="

shopt -s nullglob
listing_files=("$LISTING"/*.json "$LISTING"/*.html "$LISTING"/*.htm)
shopt -u nullglob

if ((${#listing_files[@]} > 0)); then
  echo "collecting from local inbox (${#listing_files[@]} files)"
  "$PY" -B scripts/collect_hsguru_replays.py \
    --listing-dir "$LISTING" \
    --output-dir "$OUT" \
    --patch 37.2.2 \
    --limit 20 \
    --delay 1.5 \
    --verify-import
else
  echo "no local listing files; probing HSGuru directly once"
  "$PY" -B scripts/collect_hsguru_replays.py \
    --output-dir "$OUT" \
    --patch 37.2.2 \
    --rank top_legend \
    --limit 10 \
    --delay 1.5 \
    --max-pages 1 \
    --verify-import
fi

"$PY" -B scripts/publish_replay_release.py \
  --output-dir "$OUT" \
  --tag replays-standard
