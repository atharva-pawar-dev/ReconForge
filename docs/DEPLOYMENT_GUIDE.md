# Deployment Guide

## 1. Supported Deployment Topologies

1. **Single-User Local Windows Workstation (`run_reconforge.ps1`)**: Strictly loopback (`127.0.0.1:8000`, `local_loopback` mode).
2. **Local Developer Docker Compose (`docker-compose.yml`)**: Strictly host-loopback (`127.0.0.1:8000:8000`) with `RECONFORGE_AUTH_MODE=token` + auto-initialized `/app/data/.reconforge_token`.
3. **Production Single-Workspace Linux VM (`docker-compose.prod.yml`)**: Hardened non-root container (`read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, writable `tmpfs`, resource limits, `RECONFORGE_LOG_FORMAT=json`) behind VPN / private network and an operator TLS termination reverse proxy.

## 2. Clean Linux Production Installation Lifecycle

1. **Prerequisites**: Docker Engine + Docker Compose v2, full-disk encryption (`LUKS`/KMS), TLS reverse proxy (`nginx` / `Caddy`) if browser access crosses the host network, and strong secret generation (`openssl`).
2. **Provision strong secrets** (never store tokens in Git or CLI history):
   ```bash
   export RECONFORGE_AUTH_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
   export RECONFORGE_READONLY_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" # optional
   export RECONFORGE_TRUST_PROXY_HEADERS=1
   export RECONFORGE_ALLOWED_HOSTS="reconforge.internal.example.com"
   export RECONFORGE_ALLOWED_ORIGINS="https://reconforge.internal.example.com"
   ```
3. **Start hardened production Compose**:
   ```bash
   docker compose -f docker-compose.prod.yml build
   docker compose -f docker-compose.prod.yml up -d --wait
   ```
4. **Verify readiness**:
   ```bash
   curl -fsS http://127.0.0.1:8000/api/ready
   curl -fsS -H "Authorization: Bearer ${RECONFORGE_AUTH_TOKEN}" -H "Host: reconforge.internal.example.com" http://127.0.0.1:8000/api/ready
   ```
5. **Configure TLS reverse proxy** (e.g., proxy HTTPS `443` -> `http://127.0.0.1:8000` forwarding `Host`, `X-Forwarded-For`, `X-Forwarded-Proto: https`, and WebSocket `Upgrade`/`Connection` headers for `/ws/*`).
6. **Verify Windows local workstation launch**:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run_reconforge.ps1
   ```
