#!/usr/bin/env bash
# Reproduce HearthPilot core conclusions on 1x H20 + 32 vCPU:
#   1) raw      : V6 (r12a) 0-search raw policy vs FasterStone v5 heuristic
#   2) gumbel   : V6 + Gumbel Sequential Halving + EOT neural value vs v5 (delta over raw)
#   3) eot      : V6 + Gumbel + static heuristic EOT (v63_static) vs v5 (proves neural EOT uplift)
#   4) headline : V6 (r12a) + Beam EV + bounded prior (lambda=0.002) vs frozen v6-3722-baseline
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
WORKERS="${WORKERS:-24}"         # 24 worker threads across 8 shard procs for 32 vCPU
PROCS="${PROCS:-8}"
FIRST_SEED="${FIRST_SEED:-6800000}"
DECK_MODE="${DECK_MODE:-top50}"  # top50 (original pool) | focus6 (our 6 ppo-1216 decks)
STEPS="${STEPS:-raw gumbel eot headline h2h}"
H2H_GAMES="${H2H_GAMES:-20}"     # games per ppo-1216 matchup on GPU
GPU_PORT="${GPU_PORT:-8766}"

for req in "${CKPT_V6}" "${WORKER_DLL}" "${DOTNET_BIN}"; do
  if [[ ! -f "${req}" ]]; then
    echo "ERROR: Missing required file: ${req}. Run 00_setup_ceph.sh first." >&2
    exit 1
  fi
done

DECKS_ORIG="${HP_DIR}/exp/standard-decks-top50.json"
DECKS_BAK="${HP_DIR}/exp/standard-decks-top50.json.repro.bak"
FOCUS_DECKS="${HS_DIR}/scripts/h20/ppo1216-6decks.json"
HEADLINE_DECKS="${HP_DIR}/exp/standard-decks-v3722.json"
SERVER_PID=""

cleanup() {
  if [[ -n "${SERVER_PID}" ]] && kill -0 "${SERVER_PID}" 2>/dev/null; then
    kill "${SERVER_PID}" 2>/dev/null || true
    wait "${SERVER_PID}" 2>/dev/null || true
  fi
  if [[ -f "${DECKS_BAK}" ]]; then
    mv -f "${DECKS_BAK}" "${DECKS_ORIG}"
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

if [[ "${DECK_MODE}" == "focus6" ]]; then
  cp "${DECKS_ORIG}" "${DECKS_BAK}"
  cp "${FOCUS_DECKS}" "${DECKS_ORIG}"
  HEADLINE_DECKS="${FOCUS_DECKS}"
  echo "Repro deck pool: focus6 (${FOCUS_DECKS})"
else
  echo "Repro deck pool: default (${DECKS_ORIG} / ${HEADLINE_DECKS})"
fi

has_step() {
  [[ " ${STEPS} " == *" $1 "* ]]
}

if has_step raw; then
  echo "=== [1/5] Raw 0-search policy vs v5 (${SEEDS} seeds = $((SEEDS * 2)) games) ==="
  "${VENV_PY}" -u "${HP_DIR}/exp/eval_autostone.py" \
    --ckpt "${CKPT_V6}" \
    --out "${OUT_DIR}/01-raw-0search.jsonl" \
    --first "${FIRST_SEED}" --seeds "${SEEDS}" \
    --workers "${WORKERS}" --procs "${PROCS}" \
    --search-mode legacy --rollout-k 1 --lethal-k 0 --lethal-ms 0 \
    --device cuda --bf16 --dotnet "${DOTNET_BIN}" --worker "${WORKER_DLL}" \
    2>&1 | tee "${LOG_DIR}/repro-01-raw.log"
fi

if has_step gumbel; then
  echo "=== [2/5] Gumbel Sequential Halving + Neural EOT vs v5 (${SEEDS} seeds) ==="
  BASE_ARG=()
  [[ -f "${OUT_DIR}/01-raw-0search.jsonl" ]] && BASE_ARG=(--baseline "${OUT_DIR}/01-raw-0search.jsonl")
  "${VENV_PY}" -u "${HP_DIR}/exp/eval_autostone.py" \
    --ckpt "${CKPT_V6}" \
    --out "${OUT_DIR}/02-gumbel-neural-eot.jsonl" \
    --first "${FIRST_SEED}" --seeds "${SEEDS}" \
    --workers "${WORKERS}" --procs "${PROCS}" \
    --search-mode gumbel --rollout-k 16 --gumbel-m 8 --lethal-k 64 --eot-eval neural \
    "${BASE_ARG[@]}" \
    --device cuda --bf16 --dotnet "${DOTNET_BIN}" --worker "${WORKER_DLL}" \
    2>&1 | tee "${LOG_DIR}/repro-02-gumbel.log"
fi

if has_step eot; then
  echo "=== [3/5] Gumbel + Heuristic Static EOT (v63_static) vs v5 (ablation vs neural EOT) ==="
  BASE_ARG=()
  [[ -f "${OUT_DIR}/02-gumbel-neural-eot.jsonl" ]] && BASE_ARG=(--baseline "${OUT_DIR}/02-gumbel-neural-eot.jsonl")
  "${VENV_PY}" -u "${HP_DIR}/exp/eval_autostone.py" \
    --ckpt "${CKPT_V6}" \
    --out "${OUT_DIR}/03-gumbel-static-eot.jsonl" \
    --first "${FIRST_SEED}" --seeds "${SEEDS}" \
    --workers "${WORKERS}" --procs "${PROCS}" \
    --search-mode gumbel --rollout-k 16 --gumbel-m 8 --lethal-k 64 --eot-eval v63_static \
    "${BASE_ARG[@]}" \
    --device cuda --bf16 --dotnet "${DOTNET_BIN}" --worker "${WORKER_DLL}" \
    2>&1 | tee "${LOG_DIR}/repro-03-eot-static.log"
fi

if has_step headline; then
  echo "=== [4/5] README Headline: r12a + Beam EV + prior(0.002) vs frozen v6-3722-baseline ==="
  if [[ ! -s "${CKPT_BASE}" ]]; then
    echo "Downloading frozen baseline checkpoint -> ${CKPT_BASE}..."
    curl -fL --retry 3 -o "${CKPT_BASE}.tmp" "${CKPT_BASE_URL}"
    mv "${CKPT_BASE}.tmp" "${CKPT_BASE}"
  fi
  "${VENV_PY}" -u "${HP_DIR}/exp/autostone_gpu_server.py" \
    --port "${GPU_PORT}" --device cuda --bf16 --fast-sampling \
    --ckpt0 "${CKPT_V6}" --ckpt1 "${CKPT_BASE}" \
    > "${LOG_DIR}/repro-gpu-server.log" 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 1 60); do
    if "${VENV_PY}" -c "import socket; s=socket.create_connection(('127.0.0.1', ${GPU_PORT}), 0.5); s.close()" 2>/dev/null; then
      break
    fi
    sleep 1
  done
  (
    cd "${HP_DIR}"
    "${DOTNET_BIN}" "${WORKER_DLL}" autostone-duel \
      "model=gpu:127.0.0.1:${GPU_PORT}/0" \
      "opp_model=gpu:127.0.0.1:${GPU_PORT}/1" \
      "decks=${HEADLINE_DECKS}" \
      "first=${FIRST_SEED}" "seeds=${SEEDS}" "workers=${WORKERS}" \
      "search_mode=beam_ev" "ev_rerank_top=4" "gumbel_scale=0" "eot_eval=neural" \
      "ev_prior_lambda=0.002" "opp_ev_prior_lambda=0" "lethal_ms=0" \
      "out=${OUT_DIR}/04-headline-r12a-vs-v6base.jsonl"
  ) 2>&1 | tee "${LOG_DIR}/repro-04-headline.log"
  "${VENV_PY}" -u "${HP_DIR}/exp/eval_autostone.py" \
    --analyze-only "${OUT_DIR}/04-headline-r12a-vs-v6base.jsonl" \
    2>&1 | tee -a "${LOG_DIR}/repro-04-headline.log"
  kill "${SERVER_PID}" 2>/dev/null || true
  wait "${SERVER_PID}" 2>/dev/null || true
  SERVER_PID=""
fi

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
