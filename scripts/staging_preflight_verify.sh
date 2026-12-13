#!/usr/bin/env bash
set -euo pipefail

# Read-only staging preflight and live-deployment smoke verification script.
# Validates local prerequisites, hardened Compose posture, SBOM integrity,
# secret hygiene, and optional live HTTPS endpoint/header protections.

LIVE_URL=""
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --live-url)
      LIVE_URL="${2:-}"
      shift 2
      ;;
    --compose-file)
      COMPOSE_FILE="${2:-}"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [--live-url https://reconforge.internal.corp] [--compose-file docker-compose.prod.yml]"
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

echo "[1/5] Checking host runtime prerequisites..."
for bin in docker openssl curl python3; do
  if ! command -v "$bin" >/dev/null 2>&1; then
    echo "FAIL: Required binary '$bin' not found in PATH." >&2
    exit 1
  fi
done
docker compose version >/dev/null

echo "[2/5] Verifying SBOM & lockfile integrity..."
python3 scripts/generate_sbom.py --verify sbom/reconforge-sbom.cdx.json

echo "[3/5] Validating required staging/production secret & origin configuration..."
TOKEN="${RECONFORGE_AUTH_TOKEN:-}"
if [[ ${#TOKEN} -lt 24 ]]; then
  echo "FAIL: RECONFORGE_AUTH_TOKEN must be set and at least 24 characters." >&2
  exit 1
fi
if [[ "${RECONFORGE_AUTH_AUTO_INIT:-0}" != "0" ]]; then
  echo "FAIL: RECONFORGE_AUTH_AUTO_INIT must be '0' in production." >&2
  exit 1
fi
if [[ -n "${RECONFORGE_BACKUP_PASSPHRASE:-}" && ${#RECONFORGE_BACKUP_PASSPHRASE} -lt 12 ]]; then
  echo "FAIL: RECONFORGE_BACKUP_PASSPHRASE must be >= 12 characters when supplied." >&2
  exit 1
fi

echo "[4/5] Validating hardened Docker Compose profile (${COMPOSE_FILE})..."
docker compose -f "${COMPOSE_FILE}" config --quiet
RENDERED_CFG="$(docker compose -f "${COMPOSE_FILE}" config)"
python3 - "${RENDERED_CFG}" <<'PY'
import sys
cfg = sys.argv[1]
required_markers = [
    "127.0.0.1",
    "read_only:",
    "no-new-privileges",
    "ALL",
]
for marker in required_markers:
    if marker not in cfg:
        raise SystemExit(f"FAIL: Hardened Compose config missing expected control: {marker!r}")
print("Hardened Compose config assertions passed.")
PY

echo "[5/5] Checking live staging endpoint (if --live-url provided)..."
if [[ -z "${LIVE_URL}" ]]; then
  echo "SKIP: No --live-url passed; static preflight passed."
  exit 0
fi

BASE_URL="${LIVE_URL%/}"
curl -fsS "${BASE_URL}/api/health" >/dev/null
READY_CODE="$(curl -sS -o /dev/null -w "%{http_code}" "${BASE_URL}/api/ready")"
if [[ "${READY_CODE}" != "200" ]]; then
  echo "FAIL: Unauthenticated GET ${BASE_URL}/api/ready returned HTTP ${READY_CODE} (expected 200)." >&2
  exit 1
fi

UNAUTH_CODE="$(curl -sS -o /dev/null -w "%{http_code}" "${BASE_URL}/api/runs")"
if [[ "${UNAUTH_CODE}" != "401" ]]; then
  echo "FAIL: Unauthenticated GET ${BASE_URL}/api/runs returned HTTP ${UNAUTH_CODE} (expected 401)." >&2
  exit 1
fi

AUTH_READY_CODE="$(curl -sS -o /dev/null -w "%{http_code}" -H "Authorization: Bearer ${TOKEN}" "${BASE_URL}/api/ready")"
if [[ "${AUTH_READY_CODE}" != "200" ]]; then
  echo "FAIL: Authenticated GET ${BASE_URL}/api/ready returned HTTP ${AUTH_READY_CODE}." >&2
  exit 1
fi

HEADERS="$(curl -fsSI "${BASE_URL}/api/health" | tr -d '\r')"
for hdr in "x-content-type-options: nosniff" "x-frame-options: DENY" "content-security-policy:"; do
  if ! echo "${HEADERS}" | grep -iq "${hdr}"; then
    echo "FAIL: Missing expected security header '${hdr}' on ${BASE_URL}/api/health" >&2
    exit 1
  fi
done

echo "PASS: Staging preflight & live security checks succeeded for ${BASE_URL}."
