#!/usr/bin/env bash
# Pre-expiry flush, checksum, backup-out & cleanup watchdog for 1x H20 GPU reservations.
#
# Designed to pair with scripts/h20/pull_from_h20.sh on your Mac before AnyDev wipes the pod at 15:00 UTC+8:
#   1) At DEADLINE_UTC8 (default 14:45:00, 15m before expiry) or on SIGTERM/SIGINT/SIGHUP:
#      - Gracefully stops active training/eval/GPU processes (SIGTERM -> GRACE_SECONDS -> SIGKILL)
#      - Verifies GPU VRAM released
#      - Cleans stale .lock files & runs 03_sync_and_verify.sh (SHA256SUMS.txt + delivery-check.txt)
#      - Optionally pushes artifacts out via BACKUP_REMOTE_DEST (rsync / rclone) and/or BACKUP_GIT_PUSH=1 (metrics/logs only)
#      - Atomically writes ${RUN_DIR}/READY_FOR_PULL.flag so Mac-side pull_from_h20.sh immediately pulls & verifies SHA-256
#      - Cleans ephemeral /tmp scratch ONLY while strictly preserving ${CEPH_ROOT}
#
# Example (arm right after 00_setup_ceph.sh):
#   DEADLINE_UTC8="2026-12-17 14:45:00" nohup bash scripts/h20/99_auto_reclaim.sh --watch >/dev/null 2>&1 &
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CEPH_ROOT="${CEPH_ROOT:-/ceph/hearthstone-h20}"
HS_DIR="${HS_DIR:-${CEPH_ROOT}/repos/HearthstoneAI-Research}"
RUN_DATE="${RUN_DATE:-$(date +%Y%m%d)}"
RUN_DIR="${CEPH_ROOT}/runs/${RUN_DATE}"
LOG_DIR="${RUN_DIR}/logs"
GRACE_SECONDS="${GRACE_SECONDS:-20}"
POLL_SECONDS="${POLL_SECONDS:-5}"
SYNC_SCRIPT="${SYNC_SCRIPT:-${SCRIPT_DIR}/03_sync_and_verify.sh}"

# Optional outbound backup targets from H20:
#   BACKUP_REMOTE_DEST="rclone:oss:my-bucket/h20-20261217"  OR  "user@host:/backup/h20-20261217"
#   BACKUP_GIT_PUSH=1  (pushes lightweight *.json/*.jsonl/*.log/SHA256SUMS.txt ONLY — never .pt or secrets — to backup/h20-YYYYMMDD)
BACKUP_REMOTE_DEST="${BACKUP_REMOTE_DEST:-}"
BACKUP_GIT_PUSH="${BACKUP_GIT_PUSH:-0}"
BACKUP_GIT_BRANCH="${BACKUP_GIT_BRANCH:-backup/h20-${RUN_DATE}}"

MODE=""
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: 99_auto_reclaim.sh (--watch | --now) [--dry-run]
Environment overrides:
  CEPH_ROOT           Persistent ceph root (default: /ceph/hearthstone-h20; NEVER deleted)
  DEADLINE_UTC8       Asia/Shanghai pre-expiry flush time (default: "<today> 14:45:00")
  MAX_DURATION_MIN    Alternative relative deadline in minutes from launch
  DEADLINE_EPOCH      Explicit UTC epoch seconds deadline
  GRACE_SECONDS       Wait time between SIGTERM and SIGKILL (default: 20)
  BACKUP_REMOTE_DEST  Optional push destination: "rclone:<remote:path>" or rsync "<user@host:/path>"
  BACKUP_GIT_PUSH     Set to 1 to push lightweight metrics/logs/SHA256SUMS.txt to backup/h20-YYYYMMDD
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
    log "[1/6] No active training/eval/GPU-server processes found."
    return 0
  fi

  local pid_list
  pid_list="$(echo "${pids}" | tr '\n' ' ')"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[1/6] [DRY-RUN] Would send SIGTERM (grace=${GRACE_SECONDS}s) then SIGKILL to PIDs: ${pid_list}"
    ps -o pid=,ppid=,stat=,args= -p "$(echo "${pids}" | tr '\n' ',' | sed 's/,$//')" || true
    return 0
  fi

  log "[1/6] Sending SIGTERM to PIDs: ${pid_list}"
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
      log "[1/6] All processes exited cleanly within ${waited}s."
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
    log "[1/6] Grace period (${GRACE_SECONDS}s) elapsed; sending SIGKILL to stragglers:${stragglers}"
    # shellcheck disable=SC2086
    kill -KILL ${stragglers} 2>/dev/null || true
    sleep 1
  fi
}

verify_gpu_released() {
  if ! command -v nvidia-smi >/dev/null 2>&1; then
    log "[2/6] nvidia-smi not available in this environment; skipping GPU VRAM check."
    return 0
  fi
  local apps
  apps="$(nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader 2>/dev/null || true)"
  if [[ -z "${apps// /}" ]]; then
    log "[2/6] GPU VRAM verified clean (0 active compute processes)."
  else
    log "[2/6] Remaining GPU compute processes:"
    echo "${apps}" | while IFS= read -r row; do log "  ${row}"; done
  fi
}

flush_and_verify_ceph() {
  if [[ ! -d "${RUN_DIR}" ]]; then
    log "[3/6] Run dir ${RUN_DIR} does not exist; skipping lock cleanup & 03_sync_and_verify.sh."
    return 0
  fi

  local locks
  locks="$(find "${RUN_DIR}" -type f \( -name "writer.lock" -o -name ".campaign.lock" \) 2>/dev/null || true)"
  if [[ -n "${locks}" ]]; then
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[3/6] [DRY-RUN] Would remove stale lock files under ${RUN_DIR}:"
      echo "${locks}"
    else
      log "[3/6] Removing stale lock files under ${RUN_DIR}..."
      echo "${locks}" | xargs -r rm -f
    fi
  fi

  if [[ -f "${SYNC_SCRIPT}" ]]; then
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[3/6] [DRY-RUN] Would execute: CEPH_ROOT=${CEPH_ROOT} RUN_DATE=${RUN_DATE} bash ${SYNC_SCRIPT}"
    else
      log "[3/6] Flushing ceph and generating SHA256SUMS via ${SYNC_SCRIPT}..."
      CEPH_ROOT="${CEPH_ROOT}" RUN_DATE="${RUN_DATE}" bash "${SYNC_SCRIPT}" || log "WARN: 03_sync_and_verify.sh exited non-zero."
    fi
  else
    [[ "${DRY_RUN}" -eq 0 ]] && sync
  fi
}

push_outbound_backups() {
  if [[ -n "${BACKUP_REMOTE_DEST}" ]]; then
    if [[ "${BACKUP_REMOTE_DEST}" == rclone:* ]]; then
      local rclone_target="${BACKUP_REMOTE_DEST#rclone:}"
      if [[ "${DRY_RUN}" -eq 1 ]]; then
        log "[4/6] [DRY-RUN] Would run: rclone copy ${RUN_DIR} ${rclone_target} --transfers 4"
      elif command -v rclone >/dev/null 2>&1 && [[ -d "${RUN_DIR}" ]]; then
        log "[4/6] Uploading ${RUN_DIR} -> ${rclone_target} via rclone..."
        rclone copy "${RUN_DIR}" "${rclone_target}" --transfers 4 || log "WARN: rclone backup failed."
      else
        log "WARN: rclone or ${RUN_DIR} unavailable; skipping rclone push."
      fi
    else
      if [[ "${DRY_RUN}" -eq 1 ]]; then
        log "[4/6] [DRY-RUN] Would run: rsync -az --partial ${RUN_DIR}/ ${BACKUP_REMOTE_DEST}/"
      elif command -v rsync >/dev/null 2>&1 && [[ -d "${RUN_DIR}" ]]; then
        log "[4/6] Pushing ${RUN_DIR} -> ${BACKUP_REMOTE_DEST} via rsync..."
        rsync -az --partial "${RUN_DIR}/" "${BACKUP_REMOTE_DEST}/" || log "WARN: rsync push failed."
      else
        log "WARN: rsync or ${RUN_DIR} unavailable; skipping rsync push."
      fi
    fi
  else
    log "[4/6] BACKUP_REMOTE_DEST unset (relying on Mac-side scripts/h20/pull_from_h20.sh via READY_FOR_PULL.flag)."
  fi

  if [[ "${BACKUP_GIT_PUSH}" == "1" ]]; then
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[4/6] [DRY-RUN] Would commit lightweight summaries/receipts/SHA256SUMS.txt (no .pt, no secrets) to git branch ${BACKUP_GIT_BRANCH} and push."
    elif [[ -d "${HS_DIR}/.git" && -d "${RUN_DIR}" ]]; then
      log "[4/6] Archiving lightweight summaries/receipts/SHA256SUMS.txt to git branch ${BACKUP_GIT_BRANCH}..."
      (
        cd "${HS_DIR}"
        local dest_rel="artifacts/h20-backup-${RUN_DATE}"
        git checkout -B "${BACKUP_GIT_BRANCH}"
        mkdir -p "${dest_rel}"
        find "${RUN_DIR}" -maxdepth 4 -type f \( -name "SHA256SUMS.txt" -o -name "delivery-check.txt" -o -name "*summary*.json" -o -name "receipt.json" -o -name "progress.json" -o -name "run.json" -o -name "report.md" -o -name "*.log" \) -size -5M -print0 \
          | xargs -0 -I{} cp --parents -f "{}" "${dest_rel}/" 2>/dev/null || true
        git add "${dest_rel}"
        if ! git diff --cached --quiet; then
          git commit -m "Backup H20 lightweight metrics & manifests (${RUN_DATE})"
          git push -u origin "${BACKUP_GIT_BRANCH}" || log "WARN: git push to ${BACKUP_GIT_BRANCH} failed."
        fi
      ) || log "WARN: Lightweight git backup step encountered an error."
    fi
  fi
}

write_ready_flag() {
  local reason="$1"
  local flag_path="${RUN_DIR}/READY_FOR_PULL.flag"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[5/6] [DRY-RUN] Would write ${flag_path} so Mac-side pull_from_h20.sh runs final pull + SHA-256 verification."
    return 0
  fi
  if [[ -d "${RUN_DIR}" ]]; then
    local entries="0"
    [[ -f "${RUN_DIR}/SHA256SUMS.txt" ]] && entries="$(wc -l < "${RUN_DIR}/SHA256SUMS.txt")"
    {
      echo "ready_at_utc=$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
      echo "ready_at_utc8=$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S UTC+8')"
      echo "trigger=${reason}"
      echo "run_dir=${RUN_DIR}"
      echo "sha256_entries=${entries}"
    } > "${flag_path}.tmp"
    mv -f "${flag_path}.tmp" "${flag_path}"
    sync
    log "[5/6] Wrote ${flag_path} (sha256_entries=${entries}) — Mac puller can now complete final pull & verification."
  else
    log "[5/6] Run dir ${RUN_DIR} missing; skipped READY_FOR_PULL.flag."
  fi
}

clean_local_scratch() {
  # Strictly ephemeral /tmp scratch paths only. Never touch CEPH_ROOT!
  local ceph_real
  ceph_real="$(readlink -f "${CEPH_ROOT}" 2>/dev/null || echo "${CEPH_ROOT}")"
  local to_clean=()
  shopt -s nullglob
  local candidates=(
    /tmp/hs-boot
    /tmp/hearthpilot*
    /tmp/autostone*
    /tmp/fasterstone*
    /tmp/*.pid
    /tmp/autostone*.sock
  )
  shopt -u nullglob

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

  if [[ "${#to_clean[@]}" -eq 0 ]]; then
    log "[6/6] No ephemeral /tmp scratch files to remove. CEPH_ROOT (${CEPH_ROOT}) preserved intact."
    return 0
  fi

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[6/6] [DRY-RUN] Would remove ephemeral /tmp scratch (preserving ${CEPH_ROOT}): ${to_clean[*]}"
  else
    log "[6/6] Removing ephemeral /tmp scratch (preserving ${CEPH_ROOT}): ${to_clean[*]}"
    rm -rf -- "${to_clean[@]}"
  fi
}

do_reclaim() {
  local reason="${1:-unknown}"
  if [[ "${DRY_RUN}" -eq 0 ]]; then
    if ! mkdir "${GUARD_DIR}" 2>/dev/null; then
      log "Idempotency guard active (${GUARD_DIR}); flush/backup already running or completed. Skipping (${reason})."
      return 0
    fi
    echo "${reason} $(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${GUARD_DIR}/trigger.txt" 2>/dev/null || true
  fi

  log "=== PRE-EXPIRY FLUSH & BACKUP TRIGGERED (${reason}, dry_run=${DRY_RUN}) ==="
  stop_training_processes
  verify_gpu_released
  flush_and_verify_ceph
  push_outbound_backups
  write_ready_flag "${reason}"
  clean_local_scratch
  if [[ "${DRY_RUN}" -eq 0 ]]; then
    sync
    rm -f "${PID_FILE}" 2>/dev/null || true
  fi
  log "=== PRE-EXPIRY FLUSH & BACKUP COMPLETE (CEPH_ROOT=${CEPH_ROOT} intact) ==="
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
  default_utc8="$(TZ=Asia/Shanghai date '+%Y-%m-%d') 14:45:00"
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
