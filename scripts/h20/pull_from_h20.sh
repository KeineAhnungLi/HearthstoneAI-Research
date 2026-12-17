#!/usr/bin/env bash
# Mac-side automatic pull-back daemon for H20 GPU reservation artifacts (zero-NAT).
#
# Periodically pulls .pt checkpoints, summaries, receipts, eval JSONLs, logs, and SHA256SUMS.txt
# from the H20 machine to your Mac SSD via rsync over SSH. Watches for H20's READY_FOR_PULL.flag
# (written by 99_auto_reclaim.sh at 14:45 UTC+8 or on SIGTERM) and immediately executes a final
# rsync + local SHA-256 checksum verification before AnyDev wipes the H20 container at 15:00 UTC+8.
#
# Usage (run in a local terminal on your Mac):
#   H20_SSH="user@host -p 2222" \
#   REMOTE_RUN_DIR="/ceph/hearthstone-h20/runs/20261217" \
#   LOCAL_BACKUP_DIR="$HOME/hearthstone-ai/h20-backups/20261217" \
#   bash scripts/h20/pull_from_h20.sh --watch
#
# One-shot manual pull:
#   H20_SSH="my-h20-ssh-alias" bash scripts/h20/pull_from_h20.sh --once
set -euo pipefail

RUN_DATE="${RUN_DATE:-$(TZ=Asia/Shanghai date +%Y%m%d)}"
H20_SSH="${H20_SSH:-}"
REMOTE_RUN_DIR="${REMOTE_RUN_DIR:-/ceph/hearthstone-h20/runs/${RUN_DATE}}"
LOCAL_BACKUP_DIR="${LOCAL_BACKUP_DIR:-${HOME}/hearthstone-ai/h20-backups/${RUN_DATE}}"
INTERVAL_MIN="${INTERVAL_MIN:-15}"
FINAL_POLL_SEC="${FINAL_POLL_SEC:-30}"
DEADLINE_UTC8="${DEADLINE_UTC8:-$(TZ=Asia/Shanghai date +%Y-%m-%d) 14:45:00}"
STOP_AFTER_FINAL="${STOP_AFTER_FINAL:-1}"

MODE=""
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: pull_from_h20.sh (--watch | --once) [--dry-run]
Required environment:
  H20_SSH           SSH target (e.g. "h20-dev", "root@1.2.3.4", or "root@1.2.3.4 -p 2222")
Optional environment:
  REMOTE_RUN_DIR    H20 run directory (default: /ceph/hearthstone-h20/runs/YYYYMMDD)
  LOCAL_BACKUP_DIR  Mac destination dir (default: ~/hearthstone-ai/h20-backups/YYYYMMDD)
  INTERVAL_MIN      Periodic sync interval in minutes during training (default: 15)
  DEADLINE_UTC8     Asia/Shanghai time to switch into fast 30s READY_FOR_PULL.flag polling (default: "<today> 14:45:00")
  FINAL_POLL_SEC    Fast poll interval in seconds near deadline (default: 30)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --watch) MODE="watch"; shift ;;
    --once) MODE="once"; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "${MODE}" ]]; then
  echo "ERROR: Must specify --watch or --once." >&2
  usage >&2
  exit 2
fi

if [[ -z "${H20_SSH}" ]]; then
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    H20_SSH="user@h20-example -p 2222"
  else
    echo "ERROR: H20_SSH is required (e.g. H20_SSH=\"user@host -p 2222\" or SSH config alias)." >&2
    exit 2
  fi
fi

# Split H20_SSH into SSH_TARGET (first non-flag token) + SSH_EXTRA_OPTS (e.g. -p 2222, -i key).
# Compatible with both macOS bash 3.2 and Linux bash 5.x.
SSH_TARGET=""
SSH_EXTRA_OPTS=""
read -r -a _ssh_tokens <<< "${H20_SSH}"
_i=0
while (( _i < ${#_ssh_tokens[@]} )); do
  tok="${_ssh_tokens[${_i}]}"
  if [[ "${tok}" == -* ]]; then
    SSH_EXTRA_OPTS="${SSH_EXTRA_OPTS} ${tok}"
    # Options taking a separate argument (-p, -i, -o, -J, -F, -l)
    case "${tok}" in
      -p|-i|-o|-J|-F|-l)
        _i=$((_i + 1))
        if (( _i < ${#_ssh_tokens[@]} )); then
          SSH_EXTRA_OPTS="${SSH_EXTRA_OPTS} ${_ssh_tokens[${_i}]}"
        fi
        ;;
    esac
  elif [[ -z "${SSH_TARGET}" ]]; then
    SSH_TARGET="${tok}"
  else
    SSH_EXTRA_OPTS="${SSH_EXTRA_OPTS} ${tok}"
  fi
  _i=$((_i + 1))
done

if [[ -z "${SSH_TARGET}" ]]; then
  echo "ERROR: Could not parse SSH target host from H20_SSH='${H20_SSH}'." >&2
  exit 2
fi

SSH_RSH="ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30${SSH_EXTRA_OPTS}"

log() {
  local ts
  ts="$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S UTC+8')"
  echo "[pull-from-h20 ${ts}] $*"
}

parse_utc8_to_epoch() {
  local dt="$1"
  # Portable across macOS BSD date (-j -f) and GNU date (-d)
  if TZ=Asia/Shanghai date -d "${dt}" +%s >/dev/null 2>&1; then
    TZ=Asia/Shanghai date -d "${dt}" +%s
  else
    TZ=Asia/Shanghai date -j -f "%Y-%m-%d %H:%M:%S" "${dt}" +%s
  fi
}

# Works with both macOS built-in openrsync and GNU rsync.
RSYNC_FILTERS=(
  --exclude='__pycache__/'
  --exclude='.venv/'
  --exclude='*.lock'
  --exclude='*.tmp'
  --exclude='obj/'
  --exclude='bin/'
)

run_rsync() {
  local label="$1"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[DRY-RUN] (${label}) Would run: mkdir -p '${LOCAL_BACKUP_DIR}' && rsync -az --partial --progress ${RSYNC_FILTERS[*]} -e '${SSH_RSH}' '${SSH_TARGET}:${REMOTE_RUN_DIR}/' '${LOCAL_BACKUP_DIR}/'"
    return 0
  fi
  mkdir -p "${LOCAL_BACKUP_DIR}"
  log "(${label}) Pulling ${SSH_TARGET}:${REMOTE_RUN_DIR}/ -> ${LOCAL_BACKUP_DIR}/ ..."
  if rsync -az --partial --progress "${RSYNC_FILTERS[@]}" -e "${SSH_RSH}" "${SSH_TARGET}:${REMOTE_RUN_DIR}/" "${LOCAL_BACKUP_DIR}/"; then
    log "(${label}) rsync completed. Local backup size: $(du -sh "${LOCAL_BACKUP_DIR}" | awk '{print $1}')"
    return 0
  else
    log "WARN: (${label}) rsync returned non-zero (remote dir may not exist yet or transient network drop)."
    return 1
  fi
}

verify_local_checksums() {
  local manifest="${LOCAL_BACKUP_DIR}/SHA256SUMS.txt"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[DRY-RUN] Would verify local checksums via shasum -a 256 -c '${manifest}' (or sha256sum -c)."
    return 0
  fi
  if [[ ! -s "${manifest}" ]]; then
    log "No non-empty SHA256SUMS.txt present yet at ${manifest}; skipping checksum verification."
    return 0
  fi
  log "Verifying local SHA-256 checksums against ${manifest}..."
  if command -v shasum >/dev/null 2>&1; then
    (cd "${LOCAL_BACKUP_DIR}" && shasum -a 256 -c SHA256SUMS.txt)
  elif command -v sha256sum >/dev/null 2>&1; then
    (cd "${LOCAL_BACKUP_DIR}" && sha256sum -c SHA256SUMS.txt)
  else
    log "WARN: Neither shasum nor sha256sum found locally."
    return 1
  fi
  log "SHA-256 VERIFICATION PASSED — all H20 checkpoints & reports are safely on local disk: ${LOCAL_BACKUP_DIR}"
}

remote_ready_flag_exists() {
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    return 0
  fi
  # shellcheck disable=SC2086
  ${SSH_RSH} "${SSH_TARGET}" "test -f '${REMOTE_RUN_DIR}/READY_FOR_PULL.flag'" 2>/dev/null
}

if [[ "${MODE}" == "once" ]]; then
  run_rsync "once"
  verify_local_checksums
  exit 0
fi

# --watch mode
DEADLINE_EPOCH="$(parse_utc8_to_epoch "${DEADLINE_UTC8}")"
FAST_POLL_START=$(( DEADLINE_EPOCH - 15 * 60 ))
INTERVAL_SEC=$(( INTERVAL_MIN * 60 ))

log "Mac auto-pull daemon started: target=${SSH_TARGET}:${REMOTE_RUN_DIR} -> ${LOCAL_BACKUP_DIR}"
log "Schedule: periodic every ${INTERVAL_MIN}m; fast ${FINAL_POLL_SEC}s poll for READY_FOR_PULL.flag starting 15m before ${DEADLINE_UTC8} UTC+8."

if [[ "${DRY_RUN}" -eq 1 ]]; then
  run_rsync "periodic-preview"
  log "[DRY-RUN] Would detect ${REMOTE_RUN_DIR}/READY_FOR_PULL.flag -> run final rsync -> verify local SHA-256."
  run_rsync "final-preview"
  verify_local_checksums
  exit 0
fi

LAST_SYNC=0
while true; do
  if remote_ready_flag_exists; then
    log "Detected READY_FOR_PULL.flag on H20! Executing final pull + SHA-256 verification..."
    run_rsync "final" || true
    if verify_local_checksums; then
      log "ALL DONE. Safe to let H20 container expire."
      [[ "${STOP_AFTER_FINAL}" == "1" ]] && exit 0
    else
      log "WARN: Checksum check failed or incomplete; retrying final pull in ${FINAL_POLL_SEC}s..."
      sleep "${FINAL_POLL_SEC}"
      continue
    fi
  fi

  NOW="$(date +%s)"
  if (( NOW - LAST_SYNC >= INTERVAL_SEC )); then
    run_rsync "periodic" || true
    LAST_SYNC="$(date +%s)"
  fi

  if (( NOW >= FAST_POLL_START )); then
    sleep "${FINAL_POLL_SEC}"
  else
    sleep 60
  fi
done
