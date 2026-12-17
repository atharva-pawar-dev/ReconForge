#!/usr/bin/env bash
# End-to-end Docker & Docker Compose verification suite for ReconForge CI.
# Executes all 7 container verification gates against a live Docker daemon:
#   1. Image builds (`docker build` + `docker compose build`) & fail-closed unauthenticated `docker run`
#   2. Loopback-bound `docker compose up -d --wait` & auto-init `.reconforge_token` (`0600`)
#   3. Auth / unauthorized rejection / Host+Origin / cookie+WS-ticket / `operator` vs `viewer` RBAC
#   4. Unauthenticated redacted `/api/health`, `/api/ready`, and container `HEALTHCHECK` (`healthy`)
#   5. Persistent SQLite + artifact named volumes across live reconciliation
#   6. Container `restart`, `down`->`up` recreation, and mid-flight `SIGKILL` WAL `INTERRUPTED` recovery
#   7. Graceful `docker compose stop` (`ExitCode == 0` + clean Uvicorn shutdown logs)
set -euo pipefail

BASE_URL="http://127.0.0.1:8000"
RO_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "::add-mask::${RO_TOKEN}"
export RECONFORGE_READONLY_TOKEN="${RO_TOKEN}"
unset RECONFORGE_AUTH_TOKEN || true

cleanup() {
  local rc=$?
  if [[ ${rc} -ne 0 ]]; then
    echo "=== Docker Compose logs on failure ==="
    docker compose logs --no-color reconforge || true
    docker compose -f docker-compose.prod.yml logs --no-color reconforge || true
  fi
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  docker compose -f docker-compose.prod.yml down -v --remove-orphans >/dev/null 2>&1 || true
  docker rm -f reconforge-failclosed >/dev/null 2>&1 || true
  docker image rm -f reconforge-ci:test >/dev/null 2>&1 || true
  exit "${rc}"
}
trap cleanup EXIT

wait_for_healthy() {
  local cid
  cid="$(docker compose ps -q reconforge)"
  if [[ -z "${cid}" ]]; then
    echo "ERROR: reconforge container ID is empty" >&2
    return 1
  fi
  for _ in $(seq 1 60); do
    local status
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${cid}")"
    if [[ "${status}" == "healthy" ]]; then
      return 0
    fi
    if [[ "${status}" == "unhealthy" ]]; then
      echo "ERROR: Container became unhealthy" >&2
      docker inspect -f '{{json .State.Health}}' "${cid}" >&2
      return 1
    fi
    sleep 2
  done
  echo "ERROR: Timed out waiting for Docker HEALTHCHECK == healthy" >&2
  return 1
}

echo "=== [1/7] Building Docker image & testing fail-closed container startup ==="
docker build -t reconforge-ci:test .
docker compose build

set +e
FAILCLOSED_OUT="$(docker run --rm --name reconforge-failclosed reconforge-ci:test 2>&1)"
FAILCLOSED_RC=$?
set -e
if [[ ${FAILCLOSED_RC} -eq 0 ]]; then
  echo "ERROR: Container exited 0 when started without RECONFORGE_AUTH_TOKEN!" >&2
  exit 1
fi
if ! grep -Eq "RECONFORGE_AUTH_TOKEN|ConfigurationError" <<< "${FAILCLOSED_OUT}"; then
  echo "ERROR: Unexpected fail-closed error output: ${FAILCLOSED_OUT}" >&2
  exit 1
fi
echo "PASS: Unauthenticated non-loopback container failed closed (exit=${FAILCLOSED_RC})."

echo "=== [2/7] Starting Docker Compose (host-loopback only) ==="
docker compose up -d --wait
wait_for_healthy

PORT_BIND="$(docker compose port reconforge 8000)"
if [[ "${PORT_BIND}" != "127.0.0.1:8000" ]]; then
  echo "ERROR: Expected loopback port 127.0.0.1:8000, got ${PORT_BIND!r}" >&2
  exit 1
fi

TOKEN_MODE="$(docker compose exec -T reconforge stat -c '%a' /app/data/.reconforge_token)"
if [[ "${TOKEN_MODE}" != "600" ]]; then
  echo "ERROR: Expected /app/data/.reconforge_token mode 600, got ${TOKEN_MODE}" >&2
  exit 1
fi
OP_TOKEN="$(docker compose exec -T reconforge cat /app/data/.reconforge_token | tr -d '\r\n')"
echo "::add-mask::${OP_TOKEN}"
if [[ ${#OP_TOKEN} -lt 32 ]]; then
  echo "ERROR: Auto-generated token too short (${#OP_TOKEN} chars)" >&2
  exit 1
fi
export RECONFORGE_CI_OP_TOKEN="${OP_TOKEN}"

echo "=== [3-5/7] Verifying health, auth, RBAC, WebSocket tickets & persistent run artifacts ==="
STATE_JSON="$(python3 - <<'PY'
import base64
import hashlib
import http.client
import json
import os
import socket
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
OP = os.environ["RECONFORGE_CI_OP_TOKEN"]
RO = os.environ["RECONFORGE_READONLY_TOKEN"]

def req(method, path, *, body=None, headers=None, timeout=15):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()

# 4. Health & readiness (redacted unauthenticated health)
st, _, b = req("GET", "/api/health")
assert st == 200, st
h_unauth = json.loads(b)
assert h_unauth == {"status": "ok", "application": "ReconForge", "auth_required": True, "authenticated": False}, h_unauth

st, _, b = req("GET", "/api/ready")
assert st == 200, st
assert json.loads(b).get("ready") is True

# 3a. Unauthorized rejections across filesystem, runs, profiles, demo, openapi
for method, path, payload in [
    ("GET", "/api/fs/browse", None),
    ("POST", "/api/inspect", {"mode": "single", "source_path": "/app/data/a.csv", "target_path": "/app/data/b.csv"}),
    ("POST", "/api/demo/generate", {}),
    ("GET", "/api/runs", None),
    ("POST", "/api/runs", {"mode": "single", "source_path": "a", "target_path": "b"}),
    ("GET", "/api/profiles", None),
    ("GET", "/openapi.json", None),
]:
    st, _, _ = req(method, path, body=payload)
    assert st == 401, f"Expected 401 for unauth {method} {path}, got {st}"

st, _, _ = req("GET", "/api/fs/browse", headers={"Authorization": "Bearer wrong-invalid-token-0123456789"})
assert st == 401, st
st, _, _ = req("GET", "/api/health", headers={"Host": "evil.attacker.com"})
assert st == 403, st

# 3b. Unauthenticated WebSocket rejected
key = base64.b64encode(os.urandom(16)).decode("ascii")
with socket.create_connection(("127.0.0.1", 8000), timeout=5) as sock:
    sock.sendall((
        f"GET /ws/runs/missing HTTP/1.1\r\nHost: 127.0.0.1:8000\r\n"
        f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii"))
    first_line = sock.recv(512).decode("utf-8", "replace")
    assert "101 Switching Protocols" not in first_line, f"Unauth WS accepted: {first_line}"

# 3c. Viewer RBAC enforcement
ro_hdrs = {"Authorization": f"Bearer {RO}"}
assert req("GET", "/api/runs", headers=ro_hdrs)[0] == 200
assert req("GET", "/api/fs/browse", headers=ro_hdrs)[0] == 403
assert req("POST", "/api/demo/generate", body={}, headers=ro_hdrs)[0] == 403
assert req("POST", "/api/runs", body={"mode": "single", "source_path": "x", "target_path": "y"}, headers=ro_hdrs)[0] == 403
assert req("POST", "/api/profiles", body={"name": "ViewerNo", "description": "", "rules": {}}, headers=ro_hdrs)[0] == 403

# 3d. Operator cookie login + WS ticket + authenticated health
st, hdrs, b = req("POST", "/api/auth/login", body={"token": OP})
assert st == 200, (st, b)
cookie_val = ""
for k, v in hdrs.items():
    if k.lower() == "set-cookie" and "reconforge_session=" in v:
        cookie_val = v.split(";", 1)[0]
assert cookie_val, f"Missing session cookie in headers: {hdrs}"
cookie_hdrs = {"Cookie": cookie_val}

st, _, b = req("GET", "/api/health", headers=cookie_hdrs)
assert st == 200 and json.loads(b)["authenticated"] is True
st, _, b = req("POST", "/api/auth/ws-ticket", body={}, headers=cookie_hdrs)
assert st == 200
ticket = json.loads(b)["ticket"]

# 5. Persistent profile + demo + reconciliation run + artifact download
st, _, b = req("POST", "/api/profiles", body={"name": "CI Docker Profile", "description": "Persist check", "rules": {"abs_tol": 0.001}}, headers=cookie_hdrs)
assert st == 201, (st, b)
profile_id = json.loads(b)["profile_id"]

st, _, b = req("POST", "/api/demo/generate", body={"seed": 42, "rows_per_feed": 500}, headers=cookie_hdrs)
assert st == 200, (st, b)
demo_info = json.loads(b)

st, _, b = req("POST", "/api/runs", body={
    "name": "CI Persistence Verification",
    "mode": "manifest",
    "manifest_path": demo_info["manifest_yaml"],
    "rules": {"memory_limit": "512MB"},
}, headers=cookie_hdrs)
assert st == 202, (st, b)
run_id = json.loads(b)["run_id"]

# Verify authenticated WebSocket upgrade succeeds
key2 = base64.b64encode(os.urandom(16)).decode("ascii")
with socket.create_connection(("127.0.0.1", 8000), timeout=5) as ws_sock:
    ws_sock.sendall((
        f"GET /ws/runs/{run_id}?ticket={ticket} HTTP/1.1\r\nHost: 127.0.0.1:8000\r\n"
        f"Origin: http://127.0.0.1:8000\r\n"
        f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key2}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii"))
    ws_resp = ws_sock.recv(1024).decode("utf-8", "replace")
    assert "101 Switching Protocols" in ws_resp, f"Authenticated WS handshake failed: {ws_resp}"

run_rec = {}
for _ in range(90):
    st, _, b = req("GET", f"/api/runs/{run_id}", headers=cookie_hdrs)
    assert st == 200
    run_rec = json.loads(b)
    if run_rec["status"] in ("SUCCEEDED", "FAILED"):
        break
    time.sleep(0.5)
assert run_rec["status"] == "SUCCEEDED", run_rec

st, _, b = req("GET", f"/api/runs/{run_id}/artifacts", headers=cookie_hdrs)
assert st == 200
arts = json.loads(b)["artifacts"]
assert len(arts) >= 2
art = arts[0]
st, _, art_bytes = req("GET", art["download_url"], headers=cookie_hdrs)
assert st == 200 and len(art_bytes) > 0
art_sha = hashlib.sha256(art_bytes).hexdigest()

inv_pair = next(p for p in run_rec["pairs"] if p["feed_name"] == "Invoices")
inv_idx = inv_pair["index"]
st, _, b = req("GET", f"/api/runs/{run_id}/pairs/{inv_idx}/diffs", headers=cookie_hdrs)
assert st == 200
diff_total = json.loads(b)["total"]

print(json.dumps({
    "profile_id": profile_id,
    "run_id": run_id,
    "inv_pair_index": inv_idx,
    "artifact_url": art["download_url"],
    "artifact_sha256": art_sha,
    "diff_total": diff_total,
    "total_discrepancies": run_rec["total_discrepancies"],
}))
PY
)"
echo "Persisted CI state: ${STATE_JSON}"
export RECONFORGE_CI_STATE="${STATE_JSON}"

verify_persisted_state() {
python3 - <<'PY'
import hashlib
import json
import os
import urllib.request

BASE = "http://127.0.0.1:8000"
OP = os.environ["RECONFORGE_CI_OP_TOKEN"]
STATE = json.loads(os.environ["RECONFORGE_CI_STATE"])
HDRS = {"Authorization": f"Bearer {OP}"}

def get_json(path):
    r = urllib.request.Request(BASE + path, headers=HDRS, method="GET")
    with urllib.request.urlopen(r, timeout=15) as resp:
        assert resp.status == 200
        return json.loads(resp.read())

profs = get_json("/api/profiles")["items"]
assert any(p["profile_id"] == STATE["profile_id"] for p in profs), "Profile missing after restart!"

run_rec = get_json(f"/api/runs/{STATE['run_id']}")
assert run_rec["status"] == "SUCCEEDED"
assert run_rec["total_discrepancies"] == STATE["total_discrepancies"]

diffs = get_json(f"/api/runs/{STATE['run_id']}/pairs/{STATE['inv_pair_index']}/diffs")
assert diffs["total"] == STATE["diff_total"]

r = urllib.request.Request(BASE + STATE["artifact_url"], headers=HDRS, method="GET")
with urllib.request.urlopen(r, timeout=15) as resp:
    assert resp.status == 200
    sha = hashlib.sha256(resp.read()).hexdigest()
assert sha == STATE["artifact_sha256"], "Artifact checksum changed after restart!"
print("PASS: SQLite metadata, profiles, diff DuckDB, and artifacts persisted intact.")
PY
}

echo "=== [6a/7] Testing container restart persistence ==="
docker compose restart
wait_for_healthy
TOKEN_AFTER_RESTART="$(docker compose exec -T reconforge cat /app/data/.reconforge_token | tr -d '\r\n')"
[[ "${TOKEN_AFTER_RESTART}" == "${OP_TOKEN}" ]]
verify_persisted_state

echo "=== [6b/7] Testing container recreation (down + up with volumes) ==="
docker compose down
docker compose up -d --wait
wait_for_healthy
TOKEN_AFTER_RECREATE="$(docker compose exec -T reconforge cat /app/data/.reconforge_token | tr -d '\r\n')"
[[ "${TOKEN_AFTER_RECREATE}" == "${OP_TOKEN}" ]]
verify_persisted_state

echo "=== [6c/7] Testing live SIGKILL crash & SQLite WAL INTERRUPTED recovery inside container ==="
docker compose exec -T reconforge python - <<'PY'
import csv, pathlib
d = pathlib.Path("/app/data/crash_drill")
d.mkdir(parents=True, exist_ok=True)
with open(d / "src.csv", "w", newline="") as fs, open(d / "tgt.csv", "w", newline="") as ft:
    ws, wt = csv.writer(fs), csv.writer(ft)
    hdr = ["ID", "ACCT", "AMT", "CCY", "REGION", "NOTE"]
    ws.writerow(hdr); wt.writerow(hdr)
    for i in range(1, 250001):
        ws.writerow([str(i), f"A{i:06d}", f"{i*1.1:.2f}", "USD", "US", f"Payload {i}"])
        wt.writerow([str(i), f"A{i:06d}", f"{(i*1.1 + (1.0 if i % 40 == 0 else 0.0)):.2f}", "USD", "US", f"Payload {i}"])
with open(d / "s_ok.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["ID", "V"]); w.writerow(["1", "A"])
with open(d / "t_ok.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["ID", "V"]); w.writerow(["1", "A"])
PY

CRASHED_RUN_ID="$(python3 - <<'PY'
import json, os, time, urllib.request
BASE = "http://127.0.0.1:8000"
HDRS = {"Authorization": f"Bearer {os.environ['RECONFORGE_CI_OP_TOKEN']}", "Content-Type": "application/json"}
req = urllib.request.Request(BASE + "/api/runs", data=json.dumps({
    "name": "Container Crash Drill",
    "mode": "single",
    "source_path": "/app/data/crash_drill/src.csv",
    "target_path": "/app/data/crash_drill/tgt.csv",
    "rules": {"key_columns": ["ID"]},
}).encode("utf-8"), headers=HDRS, method="POST")
with urllib.request.urlopen(req, timeout=10) as r:
    run_id = json.loads(r.read())["run_id"]
for _ in range(100):
    with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/runs/{run_id}", headers=HDRS), timeout=10) as r:
        st = json.loads(r.read())["status"]
        if st in ("RUNNING", "SUCCEEDED", "FAILED"):
            break
    time.sleep(0.05)
print(run_id)
PY
)"

docker compose kill -s SIGKILL reconforge
docker compose up -d --wait
wait_for_healthy

docker compose exec -T reconforge python -c "import sqlite3; c = sqlite3.connect('/app/data/reconforge.sqlite3'); print(c.execute('PRAGMA integrity_check').fetchone()[0])" | grep -iq "^ok$"

RECONFORGE_CRASHED_ID="${CRASHED_RUN_ID}" python3 - <<'PY'
import json, os, time, urllib.request
BASE = "http://127.0.0.1:8000"
HDRS = {"Authorization": f"Bearer {os.environ['RECONFORGE_CI_OP_TOKEN']}", "Content-Type": "application/json"}
cid = os.environ["RECONFORGE_CRASHED_ID"]
with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/runs/{cid}", headers=HDRS), timeout=10) as r:
    rec = json.loads(r.read())
assert rec["status"] in ("INTERRUPTED", "SUCCEEDED"), rec  # Fast runners may complete before SIGKILL; never stuck RUNNING!
with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/runs", data=json.dumps({
    "name": "Post-Crash Smoke",
    "mode": "single",
    "source_path": "/app/data/crash_drill/s_ok.csv",
    "target_path": "/app/data/crash_drill/t_ok.csv",
    "rules": {"key_columns": ["ID"]},
}).encode("utf-8"), headers=HDRS, method="POST"), timeout=10) as r:
    rid2 = json.loads(r.read())["run_id"]
for _ in range(60):
    with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/runs/{rid2}", headers=HDRS), timeout=10) as r:
        rec2 = json.loads(r.read())
        if rec2["status"] in ("SUCCEEDED", "FAILED"):
            break
    time.sleep(0.1)
assert rec2["status"] == "SUCCEEDED", rec2
print(f"PASS: Post-crash state={rec['status']}; follow-up run={rec2['status']}.")
PY

echo "=== [7/7] Verifying graceful shutdown ==="
CID_FINAL="$(docker compose ps -q reconforge)"
docker compose stop --timeout 20
EXIT_CODE="$(docker inspect -f '{{.State.ExitCode}}' "${CID_FINAL}")"
LOGS="$(docker compose logs --no-color reconforge)"
if [[ "${EXIT_CODE}" != "0" ]]; then
  echo "ERROR: Expected graceful stop ExitCode 0, got ${EXIT_CODE}" >&2
  exit 1
fi
if ! grep -Eq "Shutting down|Application shutdown complete" <<< "${LOGS}"; then
  echo "ERROR: Missing Uvicorn graceful shutdown log line" >&2
  exit 1
fi

echo "PASS: All 7 dev Compose runtime gates passed cleanly."

echo "=== [8/8] Verifying hardened production Compose (read_only, cap_drop: ALL, encrypted backup/restore) ==="
docker compose down -v --remove-orphans
PROD_OP_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "::add-mask::${PROD_OP_TOKEN}"
BK_PASS="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
echo "::add-mask::${BK_PASS}"
export RECONFORGE_AUTH_TOKEN="${PROD_OP_TOKEN}"

docker compose -f docker-compose.prod.yml up -d --wait
CID_PROD="$(docker compose -f docker-compose.prod.yml ps -q reconforge)"
for _ in $(seq 1 60); do
  P_ST="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${CID_PROD}")"
  [[ "${P_ST}" == "healthy" ]] && break
  [[ "${P_ST}" == "unhealthy" ]] && exit 1
  sleep 2
done
[[ "$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "${CID_PROD}")" == "true" ]]
docker inspect -f '{{json .HostConfig.CapDrop}}' "${CID_PROD}" | grep -q "ALL"

python3 - <<'PY'
import json, os, time, urllib.request
BASE = "http://127.0.0.1:8000"
HDRS = {"Authorization": f"Bearer {os.environ['RECONFORGE_AUTH_TOKEN']}", "Content-Type": "application/json"}
with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/ready", headers=HDRS), timeout=10) as r:
    rd = json.loads(r.read())
    assert rd["ready"] is True and rd["storage"]["data_root_free_mb"] >= 0, rd
with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/demo/generate", data=b"{}", headers=HDRS, method="POST"), timeout=20) as r:
    demo = json.loads(r.read())
with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/runs", data=json.dumps({
    "name": "Prod Hardened Run",
    "mode": "manifest",
    "manifest_path": demo["manifest_yaml"],
}).encode("utf-8"), headers=HDRS, method="POST"), timeout=15) as r:
    rid = json.loads(r.read())["run_id"]
for _ in range(90):
    with urllib.request.urlopen(urllib.request.Request(f"{BASE}/api/runs/{rid}", headers=HDRS), timeout=10) as r:
        rec = json.loads(r.read())
        if rec["status"] in ("SUCCEEDED", "FAILED"):
            break
    time.sleep(0.5)
assert rec["status"] == "SUCCEEDED", rec
PY

docker compose -f docker-compose.prod.yml exec -T -e RECONFORGE_BACKUP_PASSPHRASE="${BK_PASS}" reconforge \
  python cli.py --backup /tmp/ci_prod_bk.tar.gz.enc --encrypt --data-root /app/data --runs-root /app/runs
docker compose -f docker-compose.prod.yml exec -T -e RECONFORGE_BACKUP_PASSPHRASE="${BK_PASS}" reconforge \
  python cli.py --restore /tmp/ci_prod_bk.tar.gz.enc --data-root /tmp/rest_data --runs-root /tmp/rest_runs
docker compose -f docker-compose.prod.yml stop --timeout 20
[[ "$(docker inspect -f '{{.State.ExitCode}}' "${CID_PROD}")" == "0" ]]
echo "PASS: Hardened production Compose profile & encrypted backup/restore verified."
