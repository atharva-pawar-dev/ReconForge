# ReconForge External Security Review Handoff Package (`RF-GATE-17`)

> **Assurance Disclaimer**: Self-authored automated tests, static analysis (`Bandit`), dependency audits (`pip-audit`, `npm audit`), container CVE scans (`Trivy`), and secret scans (`Gitleaks`) validate implemented engineering controls, **not** an independent third-party penetration test, cryptographic audit, or formal regulatory certification. **No external security approval is claimed in this document.**

Target baseline for assessment:
- **Repository**: `https://github.com/atharva-pawar-dev/ReconForge` (private)
- **Branch / PR**: `release/production-hardening-001` -> `master`
- **Deployment Scope**: Single-organization, single-workspace, private/VPN Linux host (`docker-compose.prod.yml`) behind an operator-managed TLS reverse proxy, or single-user local Windows loopback (`run_reconforge.ps1`).

---

## 1. Requested Independent Assessment Scope

Independent reviewers are asked to assess and issue findings against:
1. **Authentication and session handling**: `local_loopback` vs `token` startup fail-closed logic, SHA-256 constant-time token verification, HMAC-SHA256 `HttpOnly; SameSite=Strict` cookies, SQLite-backed `revoked_sessions` JTI logout revocation, and login sliding-window rate limits (`429`).
2. **Authorization boundaries**: Server-side `operator` vs `viewer` RBAC across `/api/fs/*`, `/api/inspect`, `/api/demo/*`, `/api/runs`, `/api/profiles`, `/api/audit/events`, and artifact downloads.
3. **File upload and parser attack surface**: Path allowlists (`Path.resolve()`), multi-token shard/glob & symlink escape validation, ZIP-bomb central-directory inspection (`.xlsx`), decompression stream byte caps (`.gz`/`.zst`), magic-header verification, column caps (`500`), and SQL identifier quoting (`qident`/`qlit`).
4. **CSRF and API protections**: `Host` header allowlist, `Origin` check, `Sec-Fetch-Site: cross-site` rejection, reverse-proxy `X-Forwarded-For` loopback trust boundary, request body byte cap (`413`), redacted `500` responses, and strict security headers (`CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Permissions-Policy`, conditional `HSTS`).
5. **WebSocket access control**: `/ws/runs/{run_id}` `Host`, `Origin`, peer IP, cookie/token, and 30-second single-use WebSocket ticket validation (`POST /api/auth/ws-ticket`).
6. **Database and file isolation**: SQLite WAL metadata DB (`v2`), DuckDB isolated spill directories & out-of-core `pair_diffs.duckdb`, opaque `artifact_id` downloads, and tar archive traversal/symlink rejection.
7. **Backup encryption and key management**: `RFENC1` PBKDF2-HMAC-SHA256 + OpenSSL AES-256-CBC + Encrypt-then-MAC HMAC-SHA256 implementation (`backend/app/backup.py`) and passphrase provisioning via environment variables.
8. **Host and container security**: `Dockerfile` non-root `UID 1000`, package hardening (`apt-get upgrade`, removal of `pip`/`setuptools`/`wheel`), `docker-compose.prod.yml` (`127.0.0.1:8000`, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, `tmpfs`, `mem_limit`, `pids_limit`), and mandatory host LUKS/KMS volume encryption.
9. **Data confidentiality and retention**: `--pii-mask` redaction scope, audit-log & error redaction, `--cleanup-older-than-days` purge semantics, and backup/WAL/snapshot deletion caveats.

---

## 2. System Architecture & Data Flow

```mermaid
flowchart LR
    B["Browser UI (React 18 / TS)"] -->|"HTTPS + WSS (Private / VPN)"| RP["Operator TLS Reverse Proxy (nginx / Caddy)"]
    RP -->|"HTTP / WS 127.0.0.1:8000 (Host, X-Forwarded-*)"| MW["FastAPI Security Middleware (Host, Origin, Sec-Fetch-Site, Body Cap, Rate Limit, AuthN/RBAC)"]
    MW --> RT["REST Routers & WebSocket Hub (/api/*, /ws/runs/*)"]
    CLI["CLI (cli.py)"] --> ENG
    RT --> SVC["Services (Filesystem, Inspect, Run, Artifact, Profile)"]
    SVC --> DB["SQLite WAL v2 (runs, pairs, profiles, events, revoked_sessions, audit_events)"]
    SVC --> ENG["DuckDB Engine (recon_engine: ingest, normalize, pk_discovery, reconcile, diagnostics, exporters)"]
    ENG --> DDB["Per-Pair DuckDB Diff Store + Exports (.xlsx, .html, .parquet, .json)"]
    CLI -->|"--backup --encrypt / --restore"| BK["Authenticated Backup Archive (RFENC1 AES-256-CBC + HMAC-SHA256)"]
```

### Primary Data Lifecycle Flow
1. **Input Selection**: Operator provides allowlisted file, folder, or glob/multi-token shard paths (`FilesystemService.validate_input_spec` expands and validates every target/symlink against allowed roots). Original input files are read-only and never modified.
2. **Inspection & Reconciliation**: `ingest.py` checks file byte caps (`2048MB` default, `256MB` XLSX), ZIP-bomb ratios (`>150` or `>4096MB` decompressed), Parquet/Gzip magic headers, bounded decompression streams, and `500`-column cap before DuckDB streaming normalization (`DECIMAL(38,18)`/`HUGEINT`).
3. **Persistence & Masking**: Summary metrics, run states, and bounded replay events (`<=500/run`) write to SQLite (`data/reconforge.sqlite3`). Full row discrepancies write to unindexed DuckDB tables (`runs/<run_id>/<pair>/pair_diffs.duckdb`) and optional Excel/HTML/Parquet/JSON exports (redacted when `--pii-mask` is enabled; Excel cells formula-sanitized; HTML escaped).
4. **Backup & Purge**: `cli.py --backup` snapshots SQLite online (`sqlite3.Connection.backup()`), copies profiles and `runs/` (excluding `.reconforge_token` and transient `duckdb_spill_*`), records a SHA-256 `backup_manifest.json`, and wraps the `.tar.gz` in `RFENC1` authenticated encryption when `--encrypt` is supplied. Old runs are purged via `cli.py --out runs --cleanup-older-than-days <N>`.

See [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY_THREAT_MODEL.md](SECURITY_THREAT_MODEL.md), and [DATA_LIFECYCLE_AND_RETENTION.md](DATA_LIFECYCLE_AND_RETENTION.md).

---

## 3. Complete HTTP & WebSocket API Inventory

*(Note: Under `RECONFORGE_AUTH_MODE=token`, every `/api/*`, `/ws/*`, `/openapi.json`, `/docs`, and `/redoc` route denies unauthenticated requests with `401`, except the explicitly public/redacted endpoints noted below.)*

| Method & Path | Access Level | Notes / Controls |
|---|---|---|
| `GET /api/health` | Public (`200`) | Redacted health ping (`{"status": "ok"}`); returns extra version details only when authenticated |
| `GET /api/ready` | Public (`200`/`503`) | Unauth returns only `{"ready": true|false}`; auth returns DB/writable/free-disk telemetry |
| `GET /api/auth/session` | Public (`200`) | Reports active auth mode (`local_loopback`/`token`) and current caller role if authenticated |
| `POST /api/auth/login` | Public (`200`/`401`/`429`) | Validates operator/viewer token (`hmac.compare_digest`), sets HMAC `HttpOnly; SameSite=Strict` cookie; sliding-window IP rate-limited; writes `audit_events` |
| `POST /api/auth/logout` | Any authenticated | Persists cookie `jti` into SQLite `revoked_sessions` across restarts; clears cookie; logs audit event |
| `POST /api/auth/ws-ticket` | Any authenticated | Issues 30s single-use CSPRNG ticket (`secrets.token_urlsafe`) bound to caller role; logs audit event |
| `GET /api/audit/events` | `operator` only | Lists persistent security audit events (`LOGIN`, `LOGOUT`, `RUN_*`, `PROFILE_*`) |
| `GET /api/fs/browse` | `operator` only | Directory listing restricted to canonical allowlisted roots; excludes symlinks |
| `POST /api/inspect` | `operator` only | Validates paths/globs and inspects schema/PKs within bounded sample/ZIP caps |
| `POST /api/demo/generate` | `operator` only | Generates synthetic 8-feed migration datasets inside allowlisted workspace |
| `POST /api/runs` | `operator` only | Validates `RunCreateModel` (`extra="forbid"`, `feed_name` slug, `memory_limit <= 64GB`), queues bounded run, audits `RUN_CREATED` |
| `GET /api/runs` | `viewer` or `operator` | Cursor-paginated run history (`limit <= 500`) |
| `GET /api/runs/compare` | `viewer` or `operator` | Compares two run IDs |
| `GET /api/runs/{run_id}` | `viewer` or `operator` | Run detail + pair KPIs |
| `GET /api/runs/{run_id}/events` | `viewer` or `operator` | Bounded run lifecycle events |
| `POST /api/runs/{run_id}/cancel` | `operator` only | Cancels queued/active run; audits `RUN_CANCELLED` |
| `GET /api/runs/{run_id}/artifacts` | `viewer` or `operator` | Lists generated exports per run |
| `GET /api/runs/{run_id}/artifacts/{artifact_id}` | `viewer` or `operator` | Resolves opaque `artifact_id` inside allowlisted `runs_root` with canonical/symlink check |
| `GET /api/runs/{run_id}/pairs/{pair_index}/diffs` | `viewer` or `operator` | Keyset/offset-paginated query against `pair_diffs.duckdb` |
| `GET /api/profiles`, `GET /api/profiles/{id}`, `GET /api/profiles/{id}/export` | `viewer` or `operator` | Read/export saved comparison profiles |
| `POST /api/profiles`, `POST /api/profiles/import`, `PUT /api/profiles/{id}`, `DELETE /api/profiles/{id}` | `operator` only | Mutates profiles + audits `PROFILE_*` |
| `WS /ws/runs/{run_id}` | `viewer` or `operator` | Checks `Host`, `Origin`, client IP, and single-use `ticket` / header / cookie; streams replayable events |
| `GET /{full_path:path}` | Public (SPA) | Serves built `frontend/dist` files inside allowlisted `dist_dir` (never traverses) |

---

## 4. Cryptographic Backup Implementation Review (`RFENC1`, `backend/app/backup.py`)

### Implemented Design
- **Binary Header Format**: `ENCRYPTED_MAGIC (8B: b"RFENC1\n\x00") || salt (16B CSPRNG) || hmac_tag (32B SHA-256) || openssl_ciphertext (...)`.
- **Key Derivation & Separation**: `_derive_keys(passphrase, salt)` computes `hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=64)` and derives two independent keys: `dk[:32].hex()` (AES key material) and `dk[32:]` (32-byte HMAC-SHA256 authentication key). Minimum passphrase length enforced (`MIN_PASSPHRASE_LENGTH = 12`).
- **Encryption & Unique IVs**: `_encrypt_file_authenticated` invokes OpenSSL (`enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -md sha256 -pass env:RECONFORGE_OSSL_KEY`). OpenSSL writes a fresh random 8-byte `"Salted__"` salt per archive, producing a unique random AES-256 key and 128-bit IV on every run.
- **Encrypt-then-MAC & Pre-Decrypt Authentication**: HMAC-SHA256 (`mac_key`, `ENCRYPTED_MAGIC || salt || entire ciphertext`) is computed *after* encryption. On restore, `_decrypt_file_authenticated` validates header length/magic, computes `HMAC-SHA256` across the streaming ciphertext, and verifies `hmac.compare_digest(calc_mac, stored_mac)` **strictly before** calling OpenSSL decryption or touching `tarfile`. Both wrong passphrases and byte tampering fail uniformly before plaintext release.

### Cryptographic Observations & Backward-Compatible Strategy
1. **Double PBKDF2 Construction (Functional, Non-Critical)**: Passing `dk[:32].hex()` into `openssl enc -pbkdf2 -iter 200000 -salt` causes a second 200,000-iteration PBKDF2 pass on high-entropy hex material using OpenSSL's random 8-byte salt. Security properties (random IVs, domain-separated enc vs MAC keys, Encrypt-then-MAC) remain intact, while doubling KDF CPU cost (~0.2–0.5s). **Decision**: Preserve `RFENC1` unchanged so existing backups remain restorable. Any future format upgrade (`RFENC2\n\x00`) should adopt single-pass HKDF/PBKDF2/Argon2id + raw `-K`/`-iv` (or AEAD AES-256-GCM) while retaining read support for `RFENC1` headers.
2. **Staging Directory & Archive Permissions**: While staging dirs use `tempfile.mkdtemp()` (`0700` on POSIX), `tmp_archive`/`enc_tmp` sit briefly in `archive_path.parent` prior to atomic `os.replace`, and final archives inherit process `umask` rather than explicitly `chmod 0600`. Operators are instructed in [STAGING_PREFLIGHT.md](STAGING_PREFLIGHT.md) to place backups inside `0700` encrypted directories; explicitly hardening temp placement/mode (`chmod 0600`) can be reviewed alongside `RFENC2`.
3. **Operational Key Lifecycle**: Passphrase rotation and offline escrow remain operator responsibilities (`RECONFORGE_BACKUP_PASSPHRASE`).

---

## 5. Supply Chain, Scan Results, SBOM & Security Test Evidence

- **Container & Compose Security**: [`Dockerfile`](file:///C:/Users/Admin/Downloads/File_Validation_Application/Dockerfile) runs as non-root `reconforge` (`UID 1000`), upgrades Debian OS packages cleanly (`apt-get upgrade`), removes unused Python build tools (`setuptools`, `wheel`, `pip`), installs `requirements-runtime-lock.txt` with `--require-hashes`, and sets `RECONFORGE_AUTH_MODE=token` + `RECONFORGE_AUTH_AUTO_INIT=0`. [`docker-compose.prod.yml`](file:///C:/Users/Admin/Downloads/File_Validation_Application/docker-compose.prod.yml) binds `127.0.0.1:8000:8000`, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, `tmpfs` `/tmp` & `/app/logs`, `mem_limit: 4g`, `cpus: "2.0"`, `pids_limit: 256`, and `RECONFORGE_LOG_FORMAT=json`.
- **SBOM**: [`sbom/reconforge-sbom.cdx.json`](file:///C:/Users/Admin/Downloads/File_Validation_Application/sbom/reconforge-sbom.cdx.json) — CycloneDX 1.5, **`363` components**, byte-verified against SHA-256 Python locks (`35` dev / `25` runtime) and `frontend/package-lock.json`.
- **Automated Scan Summary** (GitHub Actions Run `49085432675` on `9b2974d` / Run `49084848308` on `a15d241` + local Windows Gitleaks on `9b2974d`):
  - **Trivy container scan**: `CRITICAL=0, HIGH=0` fixable CVEs
  - **Gitleaks full-history scan**: `16` commits scanned locally / `0` leaks found (`15` commits / `0` leaks on Run `49084848308`)
  - **Bandit Python SAST (`-lll`)**: `0` HIGH-severity findings
  - **`pip-audit` & `npm audit` / `--omit=dev`**: `0` known vulnerabilities (`pip check` clean)
- **Automated Security & E2E Test Suites**:
  - `backend/tests/test_security.py` + `test_api.py` (auth, RBAC, persistent logout, CSRF/proxy headers, `413`, audit log RBAC, storage readiness, hardened Compose, multi-token shard/symlink escapes)
  - `backend/tests/unit/test_ingestion_security.py` (XLSX ZIP-bomb/zip-slip, magic headers, bounded decompression, column limit, immutability)
  - `backend/tests/test_backup_and_recovery.py` (`RFENC1` encryption/tamper/wrong passphrase, SQLite `v1->v2` backup/rollback, WAL `proc.kill()` recovery)
  - `frontend/e2e/auth_journey.spec.ts` (live browser login gate, invalid token, viewer `403`, operator run & restart persistence)
  - `scripts/ci_docker_verify.sh` (`[1/7]`–`[8/8]` live Docker Dev + Hardened Prod Compose suite)
  - Overall suites: **`46 passed`** on Linux CI (Run `49084848308`), **`45 passed, 1 skipped`** on Windows (`test_shard_glob_symlink_escape_rejected`), Playwright **`2 passed`**, Vitest **`4 passed`**.

---

## 6. Known Limitations & Residual Risk Register

See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) and [SECURITY_THREAT_MODEL.md](SECURITY_THREAT_MODEL.md):
1. **No built-in TLS termination or multi-tenant isolation**: Relies on operator TLS proxy + private/VPN boundary + single-workspace design.
2. **No native SQLCipher/DuckDB database encryption at rest**: Requires host/cloud full-volume encryption (`LUKS`, `dm-crypt`, KMS, BitLocker).
3. **`RFENC1` double-PBKDF2 & process umask archiving**: Non-breaking; documented above for external crypto assessment.
4. **Upstream dependency caveats**: `ESLint 9.39.1` dev dependency pinned for React Hooks plugin peer compatibility; existing non-blocking Starlette `httpx2` warning; PyPI artifact SHA-256 pinning without independent upstream publisher provenance attestation.
5. **Windows vs Linux host**: Windows dev host lacks Docker/WSL (Linux CI covers all Docker runtime gates); Windows OS symlink test skips under non-admin privileges while passing in Linux CI.
