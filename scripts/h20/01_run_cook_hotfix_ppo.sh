#!/usr/bin/env bash
# Run 03_models/ppo-1216 cook hotfix continuation on 1x H20 (--device cuda).
# All rollouts, last.pt checkpoints, progress.json, and receipt.json write directly to ceph.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTO_RECLAIM_ON_SIGNAL="${AUTO_RECLAIM_ON_SIGNAL:-1}"
on_reclaim_signal() {
  local sig="$1"
  echo "[01_run_cook_hotfix_ppo] Caught ${sig}; triggering clean reclaim..." >&2
  if [[ "${AUTO_RECLAIM_ON_SIGNAL}" == "1" && -x "${SCRIPT_DIR}/99_auto_reclaim.sh" ]]; then
    bash "${SCRIPT_DIR}/99_auto_reclaim.sh" --now || true
  fi
  exit 143
}
trap 'on_reclaim_signal SIGTERM' TERM
trap 'on_reclaim_signal SIGINT' INT
trap 'on_reclaim_signal SIGHUP' HUP

CEPH_ROOT="${CEPH_ROOT:-/ceph/hearthstone-h20}"
HS_DIR="${HS_DIR:-${CEPH_ROOT}/repos/HearthstoneAI-Research}"
VENV_PY="${VENV_PY:-${CEPH_ROOT}/tools/venv/bin/python}"
export DOTNET_ROOT="${CEPH_ROOT}/tools/dotnet"
export PATH="${DOTNET_ROOT}:${PATH}"
export DOTNET_EXE="${DOTNET_ROOT}/dotnet"
export DOTNET_CLI_HOME="${CEPH_ROOT}/tools/dotnet-home"
export DOTNET_CLI_TELEMETRY_OPTOUT=1

RUN_DATE="${RUN_DATE:-$(date +%Y%m%d)}"
WORK_ROOT="${CEPH_ROOT}/runs/${RUN_DATE}/ppo-work"
LOG_DIR="${CEPH_ROOT}/runs/${RUN_DATE}/logs"
mkdir -p "${WORK_ROOT}" "${LOG_DIR}"

# Bind repository .work directly to ceph so train_portable.py writes all artifacts on persistent storage.
if [[ -L "${HS_DIR}/.work" ]]; then
  ln -sfn "${WORK_ROOT}" "${HS_DIR}/.work"
elif [[ -d "${HS_DIR}/.work" ]]; then
  echo "WARN: ${HS_DIR}/.work is a real directory; moving aside to ${HS_DIR}/.work.bak.${RUN_DATE}"
  mv "${HS_DIR}/.work" "${HS_DIR}/.work.bak.${RUN_DATE}"
  ln -s "${WORK_ROOT}" "${HS_DIR}/.work"
else
  ln -s "${WORK_ROOT}" "${HS_DIR}/.work"
fi

MODE="${MODE:-full}"          # smoke | bench | full
WORKERS="${WORKERS:-16}"      # tune via MODE=bench first (e.g. 8, 16, 24)
DECK_KEY="${DECK_KEY:-cook}"  # cook | minion | cthun | spell | face | warm
PAUSE_AFTER="${PAUSE_AFTER:-0}"
RESUME_DIR="${RESUME_DIR:-}"

cd "${HS_DIR}"

echo "=== Preflight: fixed-seed verification & 4-game CUDA acceptance ==="
"${VENV_PY}" -I -B 03_models/ppo-1216/run.py duel cook minion --seed 261216106 --verify

if [[ "${MODE}" == "smoke" ]]; then
  "${VENV_PY}" -I -B 03_models/ppo-1216/run.py train "${DECK_KEY}" \
    --start published --rules hotfix --games 4 --eval-pairs 1 \
    --workers 2 --device cuda 2>&1 | tee -a "${LOG_DIR}/ppo-${DECK_KEY}-smoke.log"
  exit 0
fi

if [[ "${MODE}" == "bench" ]]; then
  for w in 8 16 24; do
    echo "--- Benchmarking ${DECK_KEY} with workers=${w} (128 games, 2 batches) ---"
    t0=$(date +%s)
    "${VENV_PY}" -I -B 03_models/ppo-1216/run.py train "${DECK_KEY}" \
      --start published --rules hotfix --games 128 --eval-pairs 1 \
      --workers "${w}" --device cuda --confirm-long 2>&1 | tee "${LOG_DIR}/bench-${DECK_KEY}-w${w}.log"
    t1=$(date +%s)
    echo "BENCH workers=${w} elapsed_s=$((t1 - t0))" | tee -a "${LOG_DIR}/bench-summary.txt"
  done
  exit 0
fi

CMD=(
  "${VENV_PY}" -I -B 03_models/ppo-1216/run.py train "${DECK_KEY}"
  --start published --rules hotfix --device cuda --workers "${WORKERS}"
  --full --confirm-long
)
if [[ "${PAUSE_AFTER}" -gt 0 ]]; then
  CMD+=(--pause-after "${PAUSE_AFTER}")
fi
if [[ -n "${RESUME_DIR}" ]]; then
  CMD+=(--resume "${RESUME_DIR}")
fi

echo "Running: ${CMD[*]}"
"${CMD[@]}" 2>&1 | tee -a "${LOG_DIR}/ppo-${DECK_KEY}-full.log"
sync
