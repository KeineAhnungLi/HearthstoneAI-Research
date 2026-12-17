#!/usr/bin/env bash
# Train on our 6 ppo-1216 decks inside HearthPilot's patched FasterStone (5-mana Arcane Seal + awakened dormant Taunt).
#
# Supports BOTH native RL paradigms in train_autostone.py:
#   ALGO=exit (default) : Expert Iteration (Gumbel Sequential Halving + EOT value + KL anchor + replay buffer)
#   ALGO=ppo            : Native clipped GRPO/PPO on-policy RL (`train_autostone.py ppo`, 0-search or low-search)
#
# Optional real-replay warm-start (from cursor/fasterstone-replay-import `games.jsonl`):
#   WARMSTART_REPLAY_DIR=/ceph/.../replays-jsonl ALGO=exit bash scripts/h20/05_train_6decks_fasterstone.sh
set -euo pipefail

CEPH_ROOT="${CEPH_ROOT:-/ceph/hearthstone-h20}"
HS_DIR="${HS_DIR:-${CEPH_ROOT}/repos/HearthstoneAI-Research}"
HP_DIR="${HP_DIR:-${CEPH_ROOT}/repos/HearthPilot}"
VENV_PY="${VENV_PY:-${CEPH_ROOT}/tools/venv/bin/python}"
export DOTNET_ROOT="${CEPH_ROOT}/tools/dotnet"
export PATH="${DOTNET_ROOT}:${PATH}"
export DOTNET_CLI_HOME="${CEPH_ROOT}/tools/dotnet-home"
export DOTNET_CLI_TELEMETRY_OPTOUT=1

ALGO="${ALGO:-exit}"                       # exit | ppo
RUN_DATE="${RUN_DATE:-$(date +%Y%m%d)}"
OUT_DIR="${OUT_DIR:-${CEPH_ROOT}/runs/${RUN_DATE}/fasterstone-6decks-${ALGO}}"
LOG_DIR="${CEPH_ROOT}/runs/${RUN_DATE}/logs"
mkdir -p "${OUT_DIR}" "${LOG_DIR}"

INIT_CKPT="${INIT_CKPT:-${CEPH_ROOT}/weights/hearthpilot-r12a-eotv3-mild-18k.pt}"
WARMSTART_REPLAY_DIR="${WARMSTART_REPLAY_DIR:-}"  # optional dir containing real-replay games.jsonl
WARMSTART_EPOCHS="${WARMSTART_EPOCHS:-2}"
WORKER_DLL="${HP_DIR}/exp/bin/Release/net10.0/Experiment.dll"
DOTNET_BIN="${DOTNET_ROOT}/dotnet"

# Tuned defaults for 1x H20 (96GB) + 32 vCPU
WORKERS="${WORKERS:-24}"
PROCS="${PROCS:-8}"
FIRST_SEED="${FIRST_SEED:-7300000}"

# ExIt parameters (when ALGO=exit)
ROUNDS="${ROUNDS:-2}"
ROLLOUT_SEEDS="${ROLLOUT_SEEDS:-500}"      # 500 paired seeds = 1,000 games/round (~35-40 min/round on H20)
ROLLOUT_K="${ROLLOUT_K:-16}"
GUMBEL_M="${GUMBEL_M:-8}"
LETHAL_K="${LETHAL_K:-64}"
EVAL_SEEDS="${EVAL_SEEDS:-100}"

# PPO/GRPO parameters (when ALGO=ppo)
PPO_ITERS="${PPO_ITERS:-6}"
PPO_ROLLOUT_SEEDS="${PPO_ROLLOUT_SEEDS:-256}"  # 256 seeds x group_k=4 -> fast 0-search on-policy batches
PPO_GROUP_K="${PPO_GROUP_K:-4}"
PPO_LR="${PPO_LR:-3e-5}"

for req in "${INIT_CKPT}" "${WORKER_DLL}" "${DOTNET_BIN}"; do
  if [[ ! -f "${req}" ]]; then
    echo "ERROR: Missing required file: ${req}. Run 00_setup_ceph.sh first." >&2
    exit 1
  fi
done

# Optional step: warm-start value + policy head from exported real replays (no opponent hand leakage).
ACTIVE_INIT="${INIT_CKPT}"
if [[ -n "${WARMSTART_REPLAY_DIR}" ]]; then
  if [[ ! -d "${WARMSTART_REPLAY_DIR}" ]]; then
    echo "ERROR: WARMSTART_REPLAY_DIR does not exist: ${WARMSTART_REPLAY_DIR}" >&2
    exit 1
  fi
  WS_OUT="${OUT_DIR}/warmstart-value-ft"
  mkdir -p "${WS_OUT}"
  echo "=== [Warm-start] value-ft on real replays (${WARMSTART_REPLAY_DIR}, epochs=${WARMSTART_EPOCHS}) ==="
  "${VENV_PY}" -u "${HP_DIR}/exp/train_autostone.py" value-ft \
    --init "${INIT_CKPT}" \
    --offline-dirs "${WARMSTART_REPLAY_DIR}" \
    --out "${WS_OUT}" \
    --epochs "${WARMSTART_EPOCHS}" \
    --policy-bc-weight 0.5 \
    --no-omniscient-critic \
    --mask-eot-dead-features --eot-mask-version 3 \
    --device cuda --bf16 \
    2>&1 | tee "${LOG_DIR}/fasterstone-6decks-warmstart.log"
  if [[ -f "${WS_OUT}/best.pt" ]]; then
    ACTIVE_INIT="${WS_OUT}/best.pt"
  elif [[ -f "${WS_OUT}/last.pt" ]]; then
    ACTIVE_INIT="${WS_OUT}/last.pt"
  else
    echo "ERROR: Warm-start did not produce best.pt or last.pt in ${WS_OUT}" >&2
    exit 1
  fi
  echo "Warm-start checkpoint ready -> ${ACTIVE_INIT}"
fi

# Mount our 6 ppo-1216 decks as FasterStone's active deck pool and restore cleanly on exit.
DECKS_ORIG="${HP_DIR}/exp/standard-decks-top50.json"
DECKS_BAK="${HP_DIR}/exp/standard-decks-top50.json.6decks.bak"
FOCUS_DECKS="${HS_DIR}/scripts/h20/ppo1216-6decks.json"

if [[ ! -f "${FOCUS_DECKS}" ]]; then
  echo "ERROR: Missing 6-deck pool JSON: ${FOCUS_DECKS}" >&2
  exit 1
fi

restore_decks() {
  if [[ -f "${DECKS_BAK}" ]]; then
    mv -f "${DECKS_BAK}" "${DECKS_ORIG}"
  fi
}
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTO_RECLAIM_ON_SIGNAL="${AUTO_RECLAIM_ON_SIGNAL:-1}"
on_reclaim_signal() {
  local sig="$1"
  echo "[05_train_6decks_fasterstone] Caught ${sig}; restoring decks and triggering clean reclaim..." >&2
  restore_decks
  if [[ "${AUTO_RECLAIM_ON_SIGNAL}" == "1" && -x "${SCRIPT_DIR}/99_auto_reclaim.sh" ]]; then
    bash "${SCRIPT_DIR}/99_auto_reclaim.sh" --now || true
  fi
  exit 143
}
if [[ ! -f "${DECKS_BAK}" ]]; then
  cp "${DECKS_ORIG}" "${DECKS_BAK}"
fi
cp "${FOCUS_DECKS}" "${DECKS_ORIG}"
trap restore_decks EXIT
trap 'on_reclaim_signal SIGTERM' TERM
trap 'on_reclaim_signal SIGINT' INT
trap 'on_reclaim_signal SIGHUP' HUP
echo "Mounted 6-deck ppo-1216 pool -> ${DECKS_ORIG}"

if [[ "${ALGO}" == "exit" ]]; then
  CMD=(
    "${VENV_PY}" -u "${HP_DIR}/exp/run_exit_campaign.py"
    --init "${ACTIVE_INIT}"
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
    --first-rollout-seed "${FIRST_SEED}"
    --v6fast-weight 0
    --self-weight 0.6
    --pool-weight 0.4
    --device cuda --bf16
    --dotnet "${DOTNET_BIN}"
    --worker "${WORKER_DLL}"
  )
  [[ "${RESUME:-0}" == "1" ]] && CMD+=(--resume)
elif [[ "${ALGO}" == "ppo" ]]; then
  # Note: in train_autostone.py:3292, `ppo` is a native alias for clipped `grpo`/PPO on-policy RL.
  CMD=(
    "${VENV_PY}" -u "${HP_DIR}/exp/train_autostone.py" ppo
    --init "${ACTIVE_INIT}"
    --anchor "${ACTIVE_INIT}"
    --out "${OUT_DIR}"
    --iterations "${PPO_ITERS}"
    --first "${FIRST_SEED}"
    --rollout-seeds "${PPO_ROLLOUT_SEEDS}"
    --group-k "${PPO_GROUP_K}"
    --workers "${WORKERS}"
    --rollout-procs "${PROCS}"
    --search-mode legacy
    --rollout-k 1
    --lethal-k 0
    --lr "${PPO_LR}"
    --clip 0.2
    --gae-weight 1.0
    --eot-vf-weight 1.0
    --self-weight 0.6
    --pool-weight 0.4
    --mask-eot-dead-features --eot-mask-version 3
    --device cuda --bf16
    --dotnet "${DOTNET_BIN}"
    --worker "${WORKER_DLL}"
  )
else
  echo "ERROR: Unsupported ALGO=${ALGO} (expected exit or ppo)" >&2
  exit 1
fi

echo "Launching FasterStone 6-deck RL (${ALGO}) -> ${OUT_DIR}"
echo "CMD: ${CMD[*]}"
"${CMD[@]}" 2>&1 | tee -a "${LOG_DIR}/fasterstone-6decks-${ALGO}.log"
sync
