#!/usr/bin/env bash
# Idempotent setup for 1x H20 + ceph persistent volume.
# Persists .dotnet, .venv, both repositories, HearthPilot V6 weights, and the
# 5-mana Arcane Seal patch under ${CEPH_ROOT} so container teardown loses nothing.
set -euo pipefail

CEPH_ROOT="${CEPH_ROOT:-/ceph/hearthstone-h20}"
HS_REPO_URL="${HS_REPO_URL:-https://github.com/KeineAhnungLi/HearthstoneAI-Research.git}"
HS_BRANCH="${HS_BRANCH:-codex/research}"
HP_REPO_URL="${HP_REPO_URL:-https://github.com/AmazingAmbudance/HearthPilot.git}"
HP_COMMIT="${HP_COMMIT:-0e769f34b01df99971c8bd3b443809fa6dfacecf}"
HP_WEIGHT_URL="${HP_WEIGHT_URL:-https://github.com/AmazingAmbudance/HearthPilot/releases/download/V6/hearthpilot-r12a-eotv3-mild-18k.pt}"
HP_WEIGHT_NAME="hearthpilot-r12a-eotv3-mild-18k.pt"
DOTNET_CHANNEL="${DOTNET_CHANNEL:-10.0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCAL_HS_REPO="$(cd "${SCRIPT_DIR}/../.." && pwd)"

mkdir -p "${CEPH_ROOT}"/{repos,weights,runs,tools,logs}

export DOTNET_ROOT="${CEPH_ROOT}/tools/dotnet"
export PATH="${DOTNET_ROOT}:${PATH}"
export DOTNET_CLI_HOME="${CEPH_ROOT}/tools/dotnet-home"
export DOTNET_CLI_TELEMETRY_OPTOUT=1

echo "[1/6] Checking GPU & host resources..."
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || echo "WARN: nvidia-smi unavailable"
echo "vCPUs: $(nproc) | RAM: $(free -h | awk '/Mem:/ {print $2}')"

echo "[2/6] Ensuring .NET ${DOTNET_CHANNEL} SDK under ${DOTNET_ROOT}..."
if ! "${DOTNET_ROOT}/dotnet" --list-sdks 2>/dev/null | grep -q "^${DOTNET_CHANNEL}\."; then
  mkdir -p "${DOTNET_ROOT}" "${DOTNET_CLI_HOME}"
  curl -fsSL https://dot.net/v1/dotnet-install.sh -o "${CEPH_ROOT}/tools/dotnet-install.sh"
  bash "${CEPH_ROOT}/tools/dotnet-install.sh" --channel "${DOTNET_CHANNEL}" --install-dir "${DOTNET_ROOT}"
fi
"${DOTNET_ROOT}/dotnet" --info | head -n 12

echo "[3/6] Ensuring Python venv under ${CEPH_ROOT}/tools/venv..."
VENV_DIR="${CEPH_ROOT}/tools/venv"
if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
  python3 -m venv --system-site-packages "${VENV_DIR}"
fi
"${VENV_DIR}/bin/python" -c "import torch, numpy; print('PyTorch', torch.__version__, 'CUDA', torch.version.cuda, 'avail=', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'cpu')"

echo "[4/6] Syncing HearthstoneAI-Research to ${CEPH_ROOT}/repos/HearthstoneAI-Research..."
HS_DIR="${CEPH_ROOT}/repos/HearthstoneAI-Research"
if [[ ! -d "${HS_DIR}/.git" ]]; then
  if [[ -d "${LOCAL_HS_REPO}/.git" ]]; then
    git clone "${LOCAL_HS_REPO}" "${HS_DIR}"
    git -C "${HS_DIR}" remote set-url origin "${HS_REPO_URL}" || true
  else
    git clone --branch "${HS_BRANCH}" "${HS_REPO_URL}" "${HS_DIR}"
  fi
fi
git -C "${HS_DIR}" rev-parse --short HEAD

echo "[5/6] Syncing HearthPilot + applying patches + building Release..."
HP_DIR="${CEPH_ROOT}/repos/HearthPilot"
if [[ ! -d "${HP_DIR}/.git" ]]; then
  git clone "${HP_REPO_URL}" "${HP_DIR}"
fi
git -C "${HP_DIR}" fetch --tags origin || true
for PATCH_NAME in \
  "fasterstone-arcane-seal-5mana.patch" \
  "hearthpilot-advisor-dormant-taunt.patch"
do
  PATCH_FILE="${HS_DIR}/scripts/h20/${PATCH_NAME}"
  if [[ ! -f "${PATCH_FILE}" ]]; then
    PATCH_FILE="${SCRIPT_DIR}/${PATCH_NAME}"
  fi
  if git -C "${HP_DIR}" apply --check "${PATCH_FILE}" 2>/dev/null; then
    git -C "${HP_DIR}" apply "${PATCH_FILE}"
    echo "Applied ${PATCH_NAME} to ${HP_DIR}."
  elif git -C "${HP_DIR}" apply --check --reverse "${PATCH_FILE}" 2>/dev/null; then
    echo "${PATCH_NAME} already applied in ${HP_DIR}."
  else
    echo "ERROR: ${HP_DIR} has conflicting state for ${PATCH_FILE}." >&2
    exit 1
  fi
done
"${DOTNET_ROOT}/dotnet" build "${HP_DIR}/exp/Experiment.csproj" -c Release -nologo
"${DOTNET_ROOT}/dotnet" "${HP_DIR}/exp/bin/Release/net10.0/Experiment.dll" advisor-live-smoke | tail -n 5

echo "[6/6] Ensuring HearthPilot V6 weights & running ppo-1216 doctor..."
WEIGHT_PATH="${CEPH_ROOT}/weights/${HP_WEIGHT_NAME}"
if [[ ! -s "${WEIGHT_PATH}" ]]; then
  curl -fL --retry 3 -o "${WEIGHT_PATH}.tmp" "${HP_WEIGHT_URL}"
  mv "${WEIGHT_PATH}.tmp" "${WEIGHT_PATH}"
fi
sha256sum "${WEIGHT_PATH}"

cd "${HS_DIR}"
"${VENV_DIR}/bin/python" -I -B 03_models/ppo-1216/run.py doctor
echo "SETUP COMPLETE. CEPH_ROOT=${CEPH_ROOT}"
