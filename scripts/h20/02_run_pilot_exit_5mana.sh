#!/usr/bin/env bash
# Run HearthPilot V6 5-mana Arcane Seal ExIt campaign on 1x H20 with all outputs on ceph.
set -euo pipefail

CEPH_ROOT="${CEPH_ROOT:-/ceph/hearthstone-h20}"
HS_DIR="${HS_DIR:-${CEPH_ROOT}/repos/HearthstoneAI-Research}"
HP_DIR="${HP_DIR:-${CEPH_ROOT}/repos/HearthPilot}"
VENV_PY="${VENV_PY:-${CEPH_ROOT}/tools/venv/bin/python}"
export DOTNET_ROOT="${CEPH_ROOT}/tools/dotnet"
export PATH="${DOTNET_ROOT}:${PATH}"
export DOTNET_CLI_HOME="${CEPH_ROOT}/tools/dotnet-home"
export DOTNET_CLI_TELEMETRY_OPTOUT=1

RUN_DATE="${RUN_DATE:-$(date +%Y%m%d)}"
OUT_DIR="${OUT_DIR:-${CEPH_ROOT}/runs/${RUN_DATE}/pilot-exit-5mana}"
LOG_DIR="${CEPH_ROOT}/runs/${RUN_DATE}/logs"
mkdir -p "${OUT_DIR}" "${LOG_DIR}"

INIT_CKPT="${INIT_CKPT:-${CEPH_ROOT}/weights/hearthpilot-r12a-eotv3-mild-18k.pt}"
WORKER_DLL="${HP_DIR}/exp/bin/Release/net10.0/Experiment.dll"
DOTNET_BIN="${DOTNET_ROOT}/dotnet"
DECK_MODE="${DECK_MODE:-focus6}"     # focus6 (6 ppo-1216 decks) | top50 (original deck pool)
ROUNDS="${ROUNDS:-2}"
ROLLOUT_SEEDS="${ROLLOUT_SEEDS:-400}" # ~800 games/round for 90-min H20 calibration; raise to 1000 next week
ROLLOUT_K="${ROLLOUT_K:-8}"
GUMBEL_M="${GUMBEL_M:-8}"
LETHAL_K="${LETHAL_K:-32}"
WORKERS="${WORKERS:-4}"
PROCS="${PROCS:-8}"
EVAL_SEEDS="${EVAL_SEEDS:-50}"
FIRST_ROLLOUT_SEED="${FIRST_ROLLOUT_SEED:-7200000}"

for req in "${INIT_CKPT}" "${WORKER_DLL}" "${DOTNET_BIN}"; do
  if [[ ! -f "${req}" ]]; then
    echo "ERROR: Missing required file: ${req}. Run 00_setup_ceph.sh first." >&2
    exit 1
  fi
done

DECKS_ORIG="${HP_DIR}/exp/standard-decks-top50.json"
DECKS_BAK="${HP_DIR}/exp/standard-decks-top50.json.orig"
FOCUS_DECKS="${HS_DIR}/scripts/h20/ppo1216-6decks.json"

restore_decks() {
  if [[ -f "${DECKS_BAK}" ]]; then
    mv -f "${DECKS_BAK}" "${DECKS_ORIG}"
  fi
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTO_RECLAIM_ON_SIGNAL="${AUTO_RECLAIM_ON_SIGNAL:-1}"
on_reclaim_signal() {
  local sig="$1"
  echo "[02_run_pilot_exit_5mana] Caught ${sig}; restoring decks and triggering clean reclaim..." >&2
  restore_decks
  if [[ "${AUTO_RECLAIM_ON_SIGNAL}" == "1" && -x "${SCRIPT_DIR}/99_auto_reclaim.sh" ]]; then
    bash "${SCRIPT_DIR}/99_auto_reclaim.sh" --now || true
  fi
  exit 143
}
trap 'on_reclaim_signal SIGTERM' TERM
trap 'on_reclaim_signal SIGINT' INT
trap 'on_reclaim_signal SIGHUP' HUP

if [[ "${DECK_MODE}" == "focus6" ]]; then
  if [[ ! -f "${FOCUS_DECKS}" ]]; then
    echo "ERROR: Missing 6-deck pool JSON: ${FOCUS_DECKS}" >&2
    exit 1
  fi
  if [[ ! -f "${DECKS_BAK}" ]]; then
    cp "${DECKS_ORIG}" "${DECKS_BAK}"
  fi
  cp "${FOCUS_DECKS}" "${DECKS_ORIG}"
  trap restore_decks EXIT
  echo "Using 6-deck ppo-1216 focus pool (${FOCUS_DECKS})."
else
  echo "Using default standard-decks-top50.json."
fi

CMD=(
  "${VENV_PY}" -u "${HP_DIR}/exp/run_exit_campaign.py"
  --init "${INIT_CKPT}"
  --out "${OUT_DIR}"
  --rounds "${ROUNDS}"
  --rollout-seeds "${ROLLOUT_SEEDS}"
  --rollout-k "${ROLLOUT_K}"
  --gumbel-m "${GUMBEL_M}"
  --lethal-k "${LETHAL_K}"
  --workers "${WORKERS}"
  --procs "${PROCS}"
  --eval-seeds "${EVAL_SEEDS}"
  --eval-rounds "${ROUNDS}"
  --eval-0search-rounds "${ROUNDS}"
  --first-rollout-seed "${FIRST_ROLLOUT_SEED}"
  --v6fast-weight 0
  --self-weight 0.6
  --pool-weight 0.4
  --device cuda
  --bf16
  --dotnet "${DOTNET_BIN}"
  --worker "${WORKER_DLL}"
)
if [[ "${RESUME:-0}" == "1" ]]; then
  CMD+=(--resume)
fi

echo "Running ExIt campaign -> ${OUT_DIR}"
echo "CMD: ${CMD[*]}"
"${CMD[@]}" 2>&1 | tee -a "${LOG_DIR}/pilot-exit-5mana.log"
sync
