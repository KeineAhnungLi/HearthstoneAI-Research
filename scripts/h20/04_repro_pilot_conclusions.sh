#!/usr/bin/env bash
# Reproduce HearthPilot core conclusions on 1x H20 + 32 vCPU using ONLY publicly released V6 checkpoints
# (NO dependency on unpublished v5 meta-s0.json or v63-unistone-g4):
#   1) raw      : r12a vs frozen v6-3722-baseline, 0-search raw policy (rollout_k=1, lethal_ms=0)
#   2) gumbel   : r12a vs frozen v6-3722-baseline, Gumbel Sequential Halving + Neural EOT (rollout_k=16, gumbel_m=8)
#   3) eot      : r12a vs frozen v6-3722-baseline, Gumbel + neural_h heuristic blend (eot_h_lambda=0.5, compares vs pure Neural EOT)
#   4) headline : HearthPilot README headline: r12a + Beam EV + bounded prior (lambda=0.002) vs frozen v6-3722-baseline
#   5) h2h      : Cross-ecosystem Bridge.dll 5-mana hotfix duels vs ppo-1216 (cook, cook:search, dh, minion)
#
# Usage:
#   bash scripts/h20/04_repro_pilot_conclusions.sh
#   SEEDS=200 DECK_MODE=top50 STEPS="raw gumbel headline" bash scripts/h20/04_repro_pilot_conclusions.sh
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
OUT_DIR="${OUT_DIR:-${CEPH_ROOT}/runs/${RUN_DATE}/repro-pilot}"
LOG_DIR="${CEPH_ROOT}/runs/${RUN_DATE}/logs"
mkdir -p "${OUT_DIR}" "${LOG_DIR}"

CKPT_V6="${CKPT_V6:-${CEPH_ROOT}/weights/hearthpilot-r12a-eotv3-mild-18k.pt}"
CKPT_BASE="${CKPT_BASE:-${CEPH_ROOT}/weights/hearthpilot-v6-3722-baseline.pt}"
CKPT_BASE_URL="${CKPT_BASE_URL:-https://github.com/AmazingAmbudance/HearthPilot/releases/download/V6/hearthpilot-v6-3722-baseline.pt}"
WORKER_DLL="${HP_DIR}/exp/bin/Release/net10.0/Experiment.dll"
DOTNET_BIN="${DOTNET_ROOT}/dotnet"

SEEDS="${SEEDS:-100}"            # 100 paired seeds = 200 games (~4-5 min/stage on H20); 200 = exact 400g README repro
WORKERS="${WORKERS:-24}"         # 24 worker threads for 32 vCPU
FIRST_SEED="${FIRST_SEED:-6800000}"
DECK_MODE="${DECK_MODE:-top50}"  # top50 (standard-decks-v3722.json) | focus6 (our 6 ppo-1216 decks)
STEPS="${STEPS:-raw gumbel eot headline h2h}"
H2H_GAMES="${H2H_GAMES:-20}"     # games per ppo-1216 matchup on GPU
GPU_PORT="${GPU_PORT:-8766}"

for req in "${CKPT_V6}" "${WORKER_DLL}" "${DOTNET_BIN}"; do
  if [[ ! -f "${req}" ]]; then
    echo "ERROR: Missing required file: ${req}. Run 00_setup_ceph.sh first." >&2
    exit 1
  fi
done

FOCUS_DECKS="${HS_DIR}/scripts/h20/ppo1216-6decks.json"
if [[ "${DECK_MODE}" == "focus6" ]]; then
  DUEL_DECKS="${FOCUS_DECKS}"
  echo "Repro deck pool: focus6 (${DUEL_DECKS})"
else
  DUEL_DECKS="${HP_DIR}/exp/standard-decks-v3722.json"
  echo "Repro deck pool: v3722 (${DUEL_DECKS})"
fi

SERVER_PID=""
cleanup() {
  if [[ -n "${SERVER_PID}" ]] && kill -0 "${SERVER_PID}" 2>/dev/null; then
    kill "${SERVER_PID}" 2>/dev/null || true
    wait "${SERVER_PID}" 2>/dev/null || true
  fi
}
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTO_RECLAIM_ON_SIGNAL="${AUTO_RECLAIM_ON_SIGNAL:-1}"
on_reclaim_signal() {
  local sig="$1"
  echo "[04_repro_pilot_conclusions] Caught ${sig}; cleaning up and triggering reclaim..." >&2
  cleanup
  if [[ "${AUTO_RECLAIM_ON_SIGNAL}" == "1" && -x "${SCRIPT_DIR}/99_auto_reclaim.sh" ]]; then
    bash "${SCRIPT_DIR}/99_auto_reclaim.sh" --now || true
  fi
  exit 143
}
trap cleanup EXIT
trap 'on_reclaim_signal SIGTERM' TERM
trap 'on_reclaim_signal SIGINT' INT
trap 'on_reclaim_signal SIGHUP' HUP

has_step() {
  [[ " ${STEPS} " == *" $1 "* ]]
}

ensure_gpu_server() {
  if [[ -n "${SERVER_PID}" ]] && kill -0 "${SERVER_PID}" 2>/dev/null; then
    return 0
  fi
  if [[ ! -s "${CKPT_BASE}" ]]; then
    echo "Downloading published frozen baseline -> ${CKPT_BASE}..."
    mkdir -p "$(dirname "${CKPT_BASE}")"
    curl -fL --retry 3 -o "${CKPT_BASE}.tmp" "${CKPT_BASE_URL}"
    mv "${CKPT_BASE}.tmp" "${CKPT_BASE}"
  fi
  echo "Starting shared GPU inference server (ckpt0=r12a, ckpt1=v6-3722-baseline) on port ${GPU_PORT}..."
  "${VENV_PY}" -u "${HP_DIR}/exp/autostone_gpu_server.py" \
    --port "${GPU_PORT}" --device cuda --bf16 --fast-sampling \
    --ckpt0 "${CKPT_V6}" --ckpt1 "${CKPT_BASE}" \
    > "${LOG_DIR}/repro-gpu-server.log" 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 1 90); do
    if "${VENV_PY}" -c "import socket; s=socket.create_connection(('127.0.0.1', ${GPU_PORT}), 0.5); s.close()" 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  echo "ERROR: GPU inference server failed to listen on port ${GPU_PORT}. See ${LOG_DIR}/repro-gpu-server.log" >&2
  exit 1
}

run_paired_duel() {
  local name="$1"
  local out_jsonl="$2"
  local log_file="$3"
  local baseline_jsonl="$4"
  shift 4

  ensure_gpu_server
  (
    cd "${HP_DIR}"
    "${DOTNET_BIN}" "${WORKER_DLL}" autostone-duel \
      "model=gpu:127.0.0.1:${GPU_PORT}/0" \
      "opp_model=gpu:127.0.0.1:${GPU_PORT}/1" \
      "decks=${DUEL_DECKS}" \
      "first=${FIRST_SEED}" "seeds=${SEEDS}" "workers=${WORKERS}" \
      "$@" \
      "out=${out_jsonl}"
  ) 2>&1 | tee "${log_file}"

  local base_arg=()
  [[ -n "${baseline_jsonl}" && -f "${baseline_jsonl}" ]] && base_arg=(--baseline "${baseline_jsonl}")
  "${VENV_PY}" -u "${HP_DIR}/exp/eval_autostone.py" \
    --analyze-only "${out_jsonl}" "${base_arg[@]}" \
    2>&1 | tee -a "${log_file}"
}

if has_step raw; then
  echo "=== [1/5] Raw 0-search policy: r12a vs frozen v6-3722-baseline (${SEEDS} seeds = $((SEEDS * 2)) games) ==="
  run_paired_duel "raw" \
    "${OUT_DIR}/01-raw-0search.jsonl" \
    "${LOG_DIR}/repro-01-raw.log" \
    "" \
    "search_mode=legacy" "rollout_k=1" "lethal_k=0" "lethal_ms=0"
fi

if has_step gumbel; then
  echo "=== [2/5] Gumbel Sequential Halving + Neural EOT: r12a vs frozen v6-3722-baseline (${SEEDS} seeds) ==="
  run_paired_duel "gumbel" \
    "${OUT_DIR}/02-gumbel-neural-eot.jsonl" \
    "${LOG_DIR}/repro-02-gumbel.log" \
    "${OUT_DIR}/01-raw-0search.jsonl" \
    "search_mode=gumbel" "rollout_k=16" "gumbel_m=8" "lethal_k=64" "eot_eval=neural"
fi

if has_step eot; then
  echo "=== [3/5] Gumbel + Heuristic-blended EOT (neural_h, lambda=0.5) vs pure Neural EOT ==="
  run_paired_duel "eot" \
    "${OUT_DIR}/03-gumbel-neural-h.jsonl" \
    "${LOG_DIR}/repro-03-eot-neural-h.log" \
    "${OUT_DIR}/02-gumbel-neural-eot.jsonl" \
    "search_mode=gumbel" "rollout_k=16" "gumbel_m=8" "lethal_k=64" "eot_eval=neural_h" "eot_h_lambda=0.5"
fi

if has_step headline; then
  echo "=== [4/5] README Headline: r12a + Beam EV + prior(0.002) vs frozen v6-3722-baseline ==="
  run_paired_duel "headline" \
    "${OUT_DIR}/04-headline-r12a-vs-v6base.jsonl" \
    "${LOG_DIR}/repro-04-headline.log" \
    "" \
    "search_mode=beam_ev" "ev_rerank_top=4" "gumbel_scale=0" "eot_eval=neural" \
    "ev_prior_lambda=0.002" "opp_ev_prior_lambda=0" "lethal_ms=0"
fi

# Stop shared GPU server before h2h (hearthpilot-duel launches its own Advisor GPU server)
cleanup
SERVER_PID=""

if has_step h2h; then
  echo "=== [5/5] Cross-Ecosystem GPU Head-to-Head (5-mana hotfix Bridge.dll, ${H2H_GAMES}g/deck) ==="
  cd "${HS_DIR}"
  for spec in "cook:auto:20260621" "cook:search:20260621" "dh:auto:20260601" "minion:auto:20260641"; do
    IFS=":" read -r deck adapter seed <<< "${spec}"
    echo "--- H2H: ${deck} (adapter=${adapter}, games=${H2H_GAMES}, seed=${seed}) ---"
    "${VENV_PY}" -B cli.py hearthpilot-duel \
      --suite ppo1216 --rules hotfix \
      --opponent "${deck}" --hp-deck "${deck}" \
      --opponent-adapter "${adapter}" \
      --games "${H2H_GAMES}" --seed "${seed}" \
      --hp-root "${HP_DIR}" --hp-ckpt "${CKPT_V6}" \
      --hp-device cuda --hp-bf16 \
      --hp-rollout-k 16 --hp-gumbel-m 8 --hp-lethal-k 64 \
      2>&1 | tee "${LOG_DIR}/repro-05-h2h-${deck}-${adapter}.log"
  done
fi

sync
echo "REPRO SUITE COMPLETE -> ${OUT_DIR}"
