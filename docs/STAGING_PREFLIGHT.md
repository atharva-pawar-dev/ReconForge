# ReconForge Live Staging Preflight & Deployment Package (`RF-GATE-16`)

> **Deployment Profile**: Single-organization, single-workspace, private/internal Linux server or VM. Multi-tenancy and public unauthenticated internet exposure are explicitly **out of scope**.
> **Status**: Preflight package ready; live execution on an owner-provisioned VM remains **`BLOCKED`** until owner infrastructure and TLS certificates are supplied.

---

## 1. Infrastructure & OS Requirements

| Resource | Minimum (Dev / Small) | Recommended Staging / Production VM | Notes |
|---|---|---|---|
| **Supported Linux OS** | Ubuntu 22.04+ / Debian 12 / RHEL 9 / Rocky 9 (`x86_64`) | Ubuntu 24.04 LTS (`x86_64`, cgroups v2) | Requires Linux namespaces and rootless/non-root bind/volume support |
| **vCPU** | 2 vCPU | 4 vCPU | `docker-compose.prod.yml` sets `cpus: "2.0"` for ReconForge container |
| **Memory (RAM)** | 4 GB | 8 GB (`>= 6 GB` recommended for >1M rows) | `docker-compose.prod.yml` sets `mem_limit: 4g`; `RECONFORGE_WORKER_MEMORY=2GB` default |
| **Disk (Encrypted Volume)** | 20 GB | 50+ GB SSD on LUKS / KMS-encrypted block volume | Separate capacity for persistent `data/`, `runs/`, DuckDB spill, and off-host/local backups |

## 2. Software Prerequisites

- Docker Engine (`>= 24.x`) and Docker Compose v2 (`docker compose version`).
- TLS reverse proxy on the host or upstream private LB (`nginx` or `Caddy`).
- Host utilities: `openssl`, `curl`, `python3` (for preflight checks & SBOM verification).
- Firewall utility: `ufw` or `nftables` (or private cloud security group).

## 3. Private Network, DNS, Firewall & TLS Termination

- **Private / VPN Scope**: Place the staging host inside a private VPC/VLAN or behind corporate VPN. Never expose container port `8000` externally; `docker-compose.prod.yml` binds strictly to `127.0.0.1:8000:8000`.
- **Internal DNS**: Create an internal A/AAAA record (e.g., `reconforge-staging.internal.corp`) resolvable only over VPN / private DNS.
- **TLS Certificate**: Issue a TLS 1.2+/1.3 server certificate (internal CA / enterprise PKI / ACME DNS-01) terminated by the reverse proxy.
- **Firewall Rules (`ufw` example)**:
  ```bash
  sudo ufw default deny incoming
  sudo ufw allow from <ADMIN_BASTION_CIDR> to any port 22 proto tcp
  sudo ufw allow from <PRIVATE_VPN_CIDR> to any port 443 proto tcp
  # Port 8000 stays loopback-only (127.0.0.1:8000); never open 8000/tcp externally
  sudo ufw enable
  ```
- **Reverse Proxy Reference (`nginx`, TLS + WebSocket `/ws/` + forwarding headers)**:
  ```nginx
  server {
      listen 443 ssl http2;
      server_name reconforge-staging.internal.corp;

      ssl_certificate     /etc/ssl/certs/reconforge-staging.crt;
      ssl_certificate_key /etc/ssl/private/reconforge-staging.key;
      ssl_protocols       TLSv1.2 TLSv1.3;

      client_max_body_size 2m; # Matches RECONFORGE_MAX_REQUEST_BYTES default

      location / {
          proxy_pass http://127.0.0.1:8000;
          proxy_http_version 1.1;
          proxy_set_header Host              $host;
          proxy_set_header X-Forwarded-For   $remote_addr;
          proxy_set_header X-Forwarded-Proto https;
          proxy_set_header Upgrade           $http_upgrade;
          proxy_set_header Connection        $connection_upgrade;
      }
  }
  ```
  *(Ensure `map $http_upgrade $connection_upgrade` is defined in `http {}`.)*

## 4. Storage, Host Encryption & Volume Permissions

- **Mandatory Host Encryption at Rest**: Encrypt the disk/volume backing Docker storage (`/var/lib/docker/volumes` or bind-mounted `/srv/reconforge/{data,runs,backups}`) with **`LUKS`/`dm-crypt`** or cloud **KMS-encrypted block storage** prior to starting ReconForge. Application SQLite/DuckDB files are not natively SQLCipher-encrypted.
- **Persistent Volumes**: `docker-compose.prod.yml` persists:
  - `reconforge_prod_data:/app/data` (SQLite metadata, audit log, saved profiles)
  - `reconforge_prod_runs:/app/runs` (run artifacts, `pair_diffs.duckdb`, reports)
  - Input datasets mounted read-only or placed under allowlisted container roots.
- **Container User & Writable Paths**: `Dockerfile` runs as non-root `reconforge` (`UID 1000` / `GID 1000`). `docker-compose.prod.yml` mounts `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, and ephemeral `tmpfs` on `/tmp` and `/app/logs`.

## 5. Secrets Provisioning & Administrator / RBAC Bootstrap

Generate high-entropy tokens locally in a root/operator `0600` environment file (`/etc/reconforge/prod.env`) — never store in Git or shell history:

```bash
sudo install -d -m 0700 /etc/reconforge
cat <<EOF | sudo tee /etc/reconforge/prod.env >/dev/null
RECONFORGE_AUTH_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
RECONFORGE_READONLY_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
RECONFORGE_BACKUP_PASSPHRASE=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
RECONFORGE_TRUST_PROXY_HEADERS=1
RECONFORGE_ALLOWED_HOSTS=reconforge-staging.internal.corp
RECONFORGE_ALLOWED_ORIGINS=https://reconforge-staging.internal.corp
RECONFORGE_MIN_FREE_DISK_MB=512
RECONFORGE_MAX_CONCURRENT_RUNS=2
RECONFORGE_WORKER_MEMORY=2GB
EOF
sudo chmod 0600 /etc/reconforge/prod.env
```

- **Operator vs Viewer Bootstrap**: `RECONFORGE_AUTH_TOKEN` grants `operator` access (inspect, submit/cancel runs, profile edits, audit events, artifact downloads). `RECONFORGE_READONLY_TOKEN` grants `viewer` read-only access (runs, diffs, downloads only). Do **not** set `RECONFORGE_AUTH_AUTO_INIT=1` in staging/production (`docker-compose.prod.yml` locks it to `"0"`).

## 6. Clean Installation, Preflight & Readiness Execution

```bash
# 1. Verify repository lockfiles & SBOM match source tree
python3 scripts/generate_sbom.py --verify sbom/reconforge-sbom.cdx.json

# 2. Run automated preflight script (validates env, permissions, compose hardening)
set -a; source /etc/reconforge/prod.env; set +a
bash scripts/staging_preflight_verify.sh

# 3. Build & start hardened container
docker compose --env-file /etc/reconforge/prod.env -f docker-compose.prod.yml build
docker compose --env-file /etc/reconforge/prod.env -f docker-compose.prod.yml up -d --wait

# 4. Run live endpoint & security-header verification through TLS proxy
bash scripts/staging_preflight_verify.sh --live-url https://reconforge-staging.internal.corp
```

Manual probe checks:
- Unauthenticated: `curl -fsS https://reconforge-staging.internal.corp/api/ready` -> `200 {"ready": true}` (redacted).
- Authenticated (`operator`): `curl -fsS -H "Authorization: Bearer ${RECONFORGE_AUTH_TOKEN}" https://reconforge-staging.internal.corp/api/ready` -> JSON report with `data_root_writable`, `runs_root_writable`, `sqlite_schema_ready`, `duckdb_engine_ready`, `storage_free_space_ok`.

## 7. Scheduled Encrypted Backup, Restore & Monitoring

- **Backup Directory**: `sudo install -d -m 0700 -o 1000 -g 1000 /srv/reconforge/backups`
- **Daily Encrypted Backup (`systemd` timer / `cron`, using `/etc/reconforge/prod.env` `RECONFORGE_BACKUP_PASSPHRASE`)**:
  ```bash
  docker compose -f docker-compose.prod.yml exec -T \
    -e RECONFORGE_BACKUP_PASSPHRASE="${RECONFORGE_BACKUP_PASSPHRASE}" reconforge \
    python cli.py --backup /tmp/reconforge_$(date -u +%Y%m%dT%H%M%SZ).tar.gz.enc \
    --encrypt --data-root /app/data --runs-root /app/runs
  ```
  Copy the encrypted `.tar.gz.enc` out of `/tmp` immediately to restricted off-host storage and verify monthly with `--restore ... --data-root /tmp/dr_verify/data --runs-root /tmp/dr_verify/runs`. See [BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md).
- **Monitoring & Upgrades**: Collect container `stdout` JSON logs (`RECONFORGE_LOG_FORMAT=json`), monitor `/api/ready` (`503` on low free disk) and `/api/audit/events` (`LOGIN_RATE_LIMITED` / `FAILED`), and follow [UPGRADE_AND_ROLLBACK.md](UPGRADE_AND_ROLLBACK.md) and [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) for zero-data-loss upgrades and rollbacks.
