#!/usr/bin/env bash
# Auto-reclaim & immediate cleanup watchdog for 1x H20 GPU reservations.
#
# Modes:
#   --watch    Sleep until deadline (or SIGTERM/SIGINT/SIGHUP from platform reclaim), then clean up.
#   --now      Run immediate cleanup right now.
#   --dry-run  Print all cleanup actions without killing processes or deleting files (works with --now or --watch).
#
# Deadline config (priority: DEADLINE_EPOCH > MAX_DURATION_MIN > DEADLINE_UTC8):
#   DEADLINE_UTC8="2026-12-17 14:50:00"   (default: today 14:50:00 Asia/Shanghai, 10m before 15:00 expiry)
#   MAX_DURATION_MIN=230                  (optional relative minutes from start)
#   DEADLINE_EPOCH=1797490200             (optional explicit unix timestamp)
#
# Example (arm right after 00_setup_ceph.sh):
#   DEADLINE_UTC8="2026-12-17 14:50:00" nohup bash scripts/h20/99_auto_reclaim.sh --watch >/dev/null 2>&1 &
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CEPH_ROOT="${CEPH_ROOT:-/ceph/hearthstone-h20}"
RUN_DATE="${RUN_DATE:-$(date +%Y%m%d)}"
RUN_DIR="${CEPH_ROOT}/runs/${RUN_DATE}"
LOG_DIR="${RUN_DIR}/logs"
GRACE_SECONDS="${GRACE_SECONDS:-20}"
POLL_SECONDS="${POLL_SECONDS:-5}"
SYNC_SCRIPT="${SYNC_SCRIPT:-${SCRIPT_DIR}/03_sync_and_verify.sh}"

MODE=""
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: 99_auto_reclaim.sh (--watch | --now) [--dry-run]
Environment overrides:
  CEPH_ROOT         Persistent ceph root (default: /ceph/hearthstone-h20; NEVER deleted)
  DEADLINE_UTC8     Asia/Shanghai deadline (default: "<today> 14:50:00")
  MAX_DURATION_MIN  Alternative relative deadline in minutes from launch
  DEADLINE_EPOCH    Explicit UTC epoch seconds deadline
  GRACE_SECONDS     Wait time between SIGTERM and SIGKILL (default: 20)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --watch) MODE="watch"; shift ;;
    --now) MODE="now"; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "${MODE}" ]]; then
  echo "ERROR: Must specify --watch or --now." >&2
  usage >&2
  exit 2
fi

LOG_FILE="/tmp/h20-auto-reclaim-${RUN_DATE}.log"
PID_FILE="/tmp/h20-auto-reclaim-${RUN_DATE}.pid"
GUARD_DIR="/tmp/h20-auto-reclaim-${RUN_DATE}.lock"
if [[ "${DRY_RUN}" -eq 0 && -d "${CEPH_ROOT}" ]]; then
  mkdir -p "${LOG_DIR}" 2>/dev/null || true
  if [[ -d "${LOG_DIR}" && -w "${LOG_DIR}" ]]; then
    LOG_FILE="${LOG_DIR}/auto-reclaim.log"
    PID_FILE="${LOG_DIR}/auto-reclaim.pid"
  fi
fi

log() {
  local ts
  ts="$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S UTC+8')"
  local line="[auto-reclaim ${ts}] $*"
  echo "${line}"
  if [[ "${DRY_RUN}" -eq 0 ]]; then
    echo "${line}" >> "${LOG_FILE}" 2>/dev/null || true
  fi
}

PROC_PATTERN='train_autostone\.py|run_exit_campaign\.py|autostone_gpu_server\.py|Experiment\.dll|train_portable\.py|cli\.py hearthpilot-duel|Bridge\.dll'

collect_target_pids() {
  local self_pid="$$"
  local parent_pid="${PPID:-0}"
  ps -eo pid=,args= | awk -v pat="${PROC_PATTERN}" -v self="${self_pid}" -v par="${parent_pid}" '
    $1 != self && $1 != par && $0 ~ pat && $0 !~ /99_auto_reclaim\.sh/ && $0 !~ /awk -v pat=/ {
      print $1
    }
  ' || true
}

stop_training_processes() {
  local pids
  pids="$(collect_target_pids)"
  if [[ -z "${pids}" ]]; then
    log "[1/5] No active training/eval/GPU-server processes found."
    return 0
  fi

  local pid_list
  pid_list="$(echo "${pids}" | tr '\n' ' ')"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[1/5] [DRY-RUN] Would send SIGTERM (grace=${GRACE_SECONDS}s) then SIGKILL to PIDs: ${pid_list}"
    ps -o pid=,ppid=,stat=,args= -p "$(echo "${pids}" | tr '\n' ',' | sed 's/,$//')" || true
    return 0
  fi

  log "[1/5] Sending SIGTERM to PIDs: ${pid_list}"
  # shellcheck disable=SC2086
  kill -TERM ${pid_list} 2>/dev/null || true

  local waited=0
  while (( waited < GRACE_SECONDS )); do
    local alive=""
    local p
    for p in ${pid_list}; do
      if kill -0 "${p}" 2>/dev/null; then
        alive="${alive} ${p}"
      fi
    done
    if [[ -z "${alive// /}" ]]; then
      log "[1/5] All processes exited cleanly within ${waited}s."
      return 0
    fi
    sleep 1
    waited=$((waited + 1))
  done

  local stragglers=""
  local p
  for p in ${pid_list}; do
    if kill -0 "${p}" 2>/dev/null; then
      stragglers="${stragglers} ${p}"
    fi
  done
  if [[ -n "${stragglers// /}" ]]; then
    log "[1/5] Grace period (${GRACE_SECONDS}s) elapsed; sending SIGKILL to stragglers:${stragglers}"
    # shellcheck disable=SC2086
    kill -KILL ${stragglers} 2>/dev/null || true
    sleep 1
  fi
}

verify_gpu_released() {
  if ! command -v nvidia-smi >/dev/null 2>&1; then
    log "[2/5] nvidia-smi not available in this environment; skipping GPU VRAM check."
    return 0
  fi
  local apps
  apps="$(nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader 2>/dev/null || true)"
  if [[ -z "${apps// /}" ]]; then
    log "[2/5] GPU VRAM verified clean (0 active compute processes)."
  else
    log "[2/5] Remaining GPU compute processes:"
    echo "${apps}" | while IFS= read -r row; do log "  ${row}"; done
  fi
}

flush_and_verify_ceph() {
  if [[ ! -d "${RUN_DIR}" ]]; then
    log "[3/5] Run dir ${RUN_DIR} does not exist; skipping lock cleanup & 03_sync_and_verify.sh."
    return 0
  fi

  local locks
  locks="$(find "${RUN_DIR}" -type f \( -name "writer.lock" -o -name ".campaign.lock" \) 2>/dev/null || true)"
  if [[ -n "${locks}" ]]; then
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[3/5] [DRY-RUN] Would remove stale lock files under ${RUN_DIR}:"
      echo "${locks}"
    else
      log "[3/5] Removing stale lock files under ${RUN_DIR}..."
      echo "${locks}" | xargs -r rm -f
    fi
  fi

  if [[ -f "${SYNC_SCRIPT}" ]]; then
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[3/5] [DRY-RUN] Would execute: CEPH_ROOT=${CEPH_ROOT} RUN_DATE=${RUN_DATE} bash ${SYNC_SCRIPT}"
    else
      log "[3/5] Flushing ceph and generating SHA256SUMS via ${SYNC_SCRIPT}..."
      CEPH_ROOT="${CEPH_ROOT}" RUN_DATE="${RUN_DATE}" bash "${SYNC_SCRIPT}" || log "WARN: 03_sync_and_verify.sh exited non-zero."
    fi
  else
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[3/5] [DRY-RUN] Sync script missing (${SYNC_SCRIPT}); would run sync."
    else
      sync
    fi
  fi
}

clean_local_scratch() {
  # Strictly ephemeral /tmp scratch paths only. Never touch CEPH_ROOT!
  local ceph_real
  ceph_real="$(readlink -f "${CEPH_ROOT}" 2>/dev/null || echo "${CEPH_ROOT}")"
  local candidates=(
    /tmp/hs-boot
    /tmp/hearthpilot*
    /tmp/autostone*
    /tmp/fasterstone*
    /tmp/*.pid
    /tmp/autostone*.sock
  )

  shopt -s nullglob
  local to_clean=()
  local item item_real
  for item in "${candidates[@]}"; do
    [[ "${item}" == "${PID_FILE}" || "${item}" == "${LOG_FILE}" || "${item}" == "${GUARD_DIR}" ]] && continue
    item_real="$(readlink -f "${item}" 2>/dev/null || echo "${item}")"
    if [[ "${item_real}" == "${ceph_real}"* ]]; then
      log "SKIP (inside CEPH_ROOT): ${item}"
      continue
    fi
    to_clean+=("${item}")
  done
  shopt -u nullglob

  if [[ "${#to_clean[@]}" -eq 0 ]]; then
    log "[4/5] No ephemeral /tmp scratch files to remove. CEPH_ROOT (${CEPH_ROOT}) preserved intact."
    return 0
  fi

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[4/5] [DRY-RUN] Would remove ephemeral /tmp scratch (preserving ${CEPH_ROOT}): ${to_clean[*]}"
  else
    log "[4/5] Removing ephemeral /tmp scratch (preserving ${CEPH_ROOT}): ${to_clean[*]}"
    rm -rf -- "${to_clean[@]}"
  fi
}

do_reclaim() {
  local reason="${1:-unknown}"
  if [[ "${DRY_RUN}" -eq 0 ]]; then
    if ! mkdir "${GUARD_DIR}" 2>/dev/null; then
      log "Idempotency guard active (${GUARD_DIR}); cleanup already running or completed. Skipping duplicate trigger (${reason})."
      return 0
    fi
    echo "${reason} $(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${GUARD_DIR}/trigger.txt" 2>/dev/null || true
  fi

  log "=== AUTO-RECLAIM TRIGGERED (${reason}, dry_run=${DRY_RUN}) ==="
  stop_training_processes
  verify_gpu_released
  flush_and_verify_ceph
  clean_local_scratch
  if [[ "${DRY_RUN}" -eq 0 ]]; then
    sync
    rm -f "${PID_FILE}" 2>/dev/null || true
  fi
  log "[5/5] AUTO-RECLAIM COMPLETE (CEPH_ROOT=${CEPH_ROOT} intact)."
}

compute_deadline_epoch() {
  if [[ -n "${DEADLINE_EPOCH:-}" ]]; then
    echo "${DEADLINE_EPOCH}"
    return 0
  fi
  if [[ -n "${MAX_DURATION_MIN:-}" ]]; then
    echo $(( $(date +%s) + MAX_DURATION_MIN * 60 ))
    return 0
  fi
  local default_utc8
  default_utc8="$(TZ=Asia/Shanghai date '+%Y-%m-%d') 14:50:00"
  local target_utc8="${DEADLINE_UTC8:-${default_utc8}}"
  TZ=Asia/Shanghai date -d "${target_utc8}" +%s
}

if [[ "${MODE}" == "now" ]]; then
  do_reclaim "manual:--now"
  exit 0
fi

# --watch mode
TARGET_EPOCH="$(compute_deadline_epoch)"
NOW_EPOCH="$(date +%s)"
TARGET_HUMAN="$(TZ=Asia/Shanghai date -d "@${TARGET_EPOCH}" '+%Y-%m-%d %H:%M:%S UTC+8')"

if [[ "${DRY_RUN}" -eq 1 ]]; then
  REM=$(( TARGET_EPOCH - NOW_EPOCH ))
  log "[DRY-RUN] Watchdog armed: target=${TARGET_HUMAN} (epoch=${TARGET_EPOCH}, remaining=${REM}s, poll=${POLL_SECONDS}s, grace=${GRACE_SECONDS}s)."
  do_reclaim "dry-run:deadline-preview"
  exit 0
fi

echo "$$" > "${PID_FILE}" 2>/dev/null || true
log "Watchdog armed (PID=$$): target=${TARGET_HUMAN} (epoch=${TARGET_EPOCH}), CEPH_ROOT=${CEPH_ROOT}, log=${LOG_FILE}"

SIGNAL_CAUGHT=""
on_signal() {
  SIGNAL_CAUGHT="$1"
}
trap 'on_signal SIGTERM' TERM
trap 'on_signal SIGINT' INT
trap 'on_signal SIGHUP' HUP

while true; do
  if [[ -n "${SIGNAL_CAUGHT}" ]]; then
    do_reclaim "signal:${SIGNAL_CAUGHT}"
    exit 0
  fi
  NOW_EPOCH="$(date +%s)"
  if (( NOW_EPOCH >= TARGET_EPOCH )); then
    do_reclaim "deadline:${TARGET_HUMAN}"
    exit 0
  fi
  sleep "${POLL_SECONDS}" &
  wait $! 2>/dev/null || true
done
