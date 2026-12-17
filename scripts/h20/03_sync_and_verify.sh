#!/usr/bin/env bash
# Pre-teardown flush and integrity check for ceph artifacts (run by 14:45 UTC+8).
set -euo pipefail

CEPH_ROOT="${CEPH_ROOT:-/ceph/hearthstone-h20}"
RUN_DATE="${RUN_DATE:-$(date +%Y%m%d)}"
RUN_DIR="${CEPH_ROOT}/runs/${RUN_DATE}"
MANIFEST="${RUN_DIR}/SHA256SUMS.txt"
REPORT="${RUN_DIR}/delivery-check.txt"

if [[ ! -d "${RUN_DIR}" ]]; then
  echo "ERROR: Run directory does not exist: ${RUN_DIR}" >&2
  exit 1
fi

echo "[1/4] Checking for active training or lock-holding processes..."
pgrep -af "train_portable|run_exit_campaign|autostone_gpu_server|Experiment\.dll|Bridge\.dll" || echo "No active training processes detected."

echo "[2/4] Checking for leftover lock files..."
find "${RUN_DIR}" -name "writer.lock" -o -name ".campaign.lock" || true

echo "[3/4] Syncing filesystems and computing SHA-256 manifest..."
sync
(
  cd "${RUN_DIR}"
  find . -type f \( -name "*.pt" -o -name "receipt.json" -o -name "progress.json" -o -name "run.json" -o -name "*summary*.json" -o -name "*-evaluation.json" -o -name "*.jsonl" -o -name "report.md" \) \
    | sort \
    | xargs -r sha256sum
) > "${MANIFEST}.tmp"
mv "${MANIFEST}.tmp" "${MANIFEST}"

echo "[4/4] Writing delivery summary -> ${REPORT}"
{
  echo "Verified at (UTC): $(date -u '+%Y-%m-%d %H:%M:%S UTC')"
  echo "Run directory: ${RUN_DIR}"
  echo "Disk usage: $(du -sh "${RUN_DIR}" | awk '{print $1}')"
  echo "Manifest entries: $(wc -l < "${MANIFEST}")"
  echo "--- Checkpoints & Receipts ---"
  cat "${MANIFEST}"
} > "${REPORT}"

cat "${REPORT}"
sync
echo "CEPH SYNC & VERIFY COMPLETE."
