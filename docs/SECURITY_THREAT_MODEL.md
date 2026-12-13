# ReconForge Security Threat Model & OWASP Mapping

Last updated: 2026-12-13  
Target baseline commit: `91a54032d101940a7af40bafa84f053bde6eefbc` (branch `release/production-hardening-001`)

---

## 1. Initial Production Deployment Profile

ReconForge is engineered for a **single-organization, single-workspace, private/internal deployment**:

- **Runtime host**: Operator-controlled Linux server/VM (Docker Compose) or single-user Windows workstation (`run_reconforge.ps1`).
- **Network perimeter**: Private corporate network, VPN, or host loopback (`127.0.0.1`). If remote browser access across a private network is enabled, HTTPS **must** be terminated at an operator-controlled TLS reverse proxy (`nginx` / `Caddy` / load balancer) enforcing `RECONFORGE_ALLOWED_HOSTS` and `RECONFORGE_ALLOWED_ORIGINS`.
- **Storage & Encryption at Rest**: Persistent SQLite (`data/reconforge.sqlite3`), saved profiles (`data/profiles/`), and DuckDB/Parquet/Excel run artifacts (`runs/`) reside on local host/VM storage. Application databases are **not** natively encrypted by SQLCipher/DuckDB encryption; full-disk / volume encryption (`LUKS`, `dm-crypt`, cloud KMS EBS encryption, or BitLocker) is a mandatory operational host control.
- **Explicit non-goals (out of scope)**: Unauthenticated internet exposure and multi-tenant user/storage isolation (shared workspace across operators only; separate tenants require separate container instances and isolated volumes).

---

## 2. Trust Boundaries & Data Flow Assets

| Boundary | Components / Interfaces | Untrusted Input Risks | Primary Controls |
|---|---|---|---|
| **TB-1: Network / Browser -> Reverse Proxy -> FastAPI** | HTTP REST `/api/*`, SPA `/assets/*`, WebSocket `/ws/runs/{run_id}` | CSRF, DNS rebinding, unauthenticated exposure, forged proxy headers, brute-force token guessing, oversized request DoS | Loopback peer check (`local_loopback`), fail-closed `RECONFORGE_AUTH_MODE=token`, `Host`/`Origin`/`Sec-Fetch-Site` guards, HMAC-SHA256 `HttpOnly; SameSite=Strict` cookies, single-use WS tickets, login rate limiter, body size cap, CSP/nosniff/DENY headers |
| **TB-2: FastAPI AuthZ -> Services** | Route layer -> `FilesystemService`, `RunService`, `ProfileService`, `ArtifactService` | Viewer privilege escalation, filename/feed traversal, glob/symlink escapes | Server-side `operator` vs `viewer` role check, canonical `Path.resolve()` allowlist verification, opaque `artifact_id` download resolution, sanitized `feed_name` slugs |
| **TB-3: Data Files -> DuckDB Engine** | Local/mounted CSV, PSV, TSV, XLSX, Parquet, JSONL, `.gz`, `.zst` inputs -> DuckDB / OpenPyXL | ZIP/XML bombs in XLSX, decompression bombs in `.gz`/`.zst`, extreme column explosion, symlink escape inside shard globs, SQL injection via column names / memory settings, memory exhaustion | File extension + size caps, XLSX central-directory uncompressed-size & compression-ratio inspection, bounded sample readers, `qident`/`qlit`/schema allowlisting, DuckDB `memory_limit` cap & `duckdb_spill_*` cleanup |
| **TB-4: Outputs & Persistence -> Disk / Users** | SQLite WAL, `pair_diffs.duckdb`, Excel, HTML, Parquet, logs, backups | Formula injection in Excel, XSS in `audit_certificate.html`, PII leakage in logs/keys/errors, unencrypted backup exfiltration or archive traversal | `sanitize_excel_string`, `html.escape`, PII primary-key & sample masking, sanitized `500` error responses + correlation IDs, manifest SHA-256 + safe tar validation, encrypted backup option |

---

## 3. OWASP ASVS 5.0.0 Level 2 Applicability & Exceptions

| ASVS 5.0 Domain | Target Level / Scope | Implemented Controls | Justified Exceptions / Remaining Work |
|---|---|---|---|
| **V1 Architecture, Design & Threat Modeling** | Level 2 Applicable | Strict separation of `recon_engine`, FastAPI orchestration, SQLite metadata, and DuckDB diff stores; single-workspace threat model documented. | Multi-tenant tenant isolation excluded by single-workspace deployment profile. |
| **V2 Authentication & V3 Session Management** | Level 2 (Adapted for token auth) | Fail-closed startup without >=24-char token on non-loopback binds; SHA-256 constant-time verify (`hmac.compare_digest`); HMAC-SHA256 signed cookies (`HttpOnly; SameSite=Strict; Secure` under HTTPS); sliding-window rate limit (`429`); single-use 30s WebSocket tickets. | Password complexity, email reset, and MFA flows are N/A because ReconForge uses high-entropy provisioning tokens (`RECONFORGE_AUTH_TOKEN`, `RECONFORGE_READONLY_TOKEN`) rather than interactive username/password accounts. Persistent SQLite JTI revocation across restarts tracked in `RF-GATE-04`. |
| **V4 Access Control** | Level 2 Applicable | Central middleware enforces authentication on `/api/*`, `/ws/*`, `/openapi.json`, `/docs`, `/redoc`; server-side `operator` vs `viewer` RBAC denies `viewer` on `/api/fs/*`, `/api/inspect`, `/api/demo/*`, `POST /api/runs`, cancel, and profile writes. | Fine-grained per-user workspace ACLs N/A in single-workspace deployment profile. |
| **V5 Validation, Sanitization & Encoding** | Level 2 Applicable | Strict Pydantic `extra="forbid"` schemas; parameterized SQLite/DuckDB values; `qident` identifier quoting; Excel `=`/`+`/`-`/`@` formula escaping; HTML `html.escape`. | Ingestion DoS bounds (XLSX zip-bomb/decompression caps, `feed_name` slug checks, shard symlink checks) tracked in `RF-GATE-06` and `RF-GATE-07`. |
| **V6 Cryptography at Rest** | Level 2 (Infrastructure + Backup) | SHA-256 digests (`hmac.compare_digest`, manifests), CSPRNG `secrets` token/ticket/key generation. | Application SQLite/DuckDB native encryption not implemented; delegated to OS volume encryption (`LUKS`/BitLocker). Encrypted CLI backup (`RF-GATE-09`) tracked for Phase 4. |
| **V7 Error Handling, Logging & Audit** | Level 2 Applicable | No raw CSV rows or PII logged in diagnostics/events; structured run events in SQLite. | Persistent security audit event log, `X-Request-ID`, structured JSON logging, and redacted `500` exception payloads tracked in `RF-GATE-05` and `RF-GATE-12`. |
| **V8 Data Protection & Privacy** | Level 2 Applicable | Optional `--pii-mask` redacts PII across key columns, samples, summaries, diagnostics, API diffs, HTML, Excel, and Parquet; `--cleanup-older-than-days` retention purge. | Formal retention lifecycle documentation and host encryption validation checklist tracked in `RF-GATE-15`. |
| **V12 Files & Resources** | Level 2 Applicable | Strict root allowlists (`Path.resolve()`), symlink rejection in `/api/fs/browse` and artifact downloads, tar traversal/link rejection on `--restore`. | Expanded glob/shard symlink & upload/payload size caps tracked in `RF-GATE-07`. |
| **V13 API, Web Service & Containers** | Level 2 Applicable | Strict `Host`/`Origin` validation, `no-store` on `/api/*`, `X-Frame-Options: DENY`, non-root container (`USER reconforge`), `no-new-privileges:true`, loopback port binding. | Production hardened Compose (`read_only`, `cap_drop: ALL`, `tmpfs`, resource caps), CSP/nosniff/Sec-Fetch-Site headers, Trivy container scan, and SBOM tracked in `RF-GATE-10`, `RF-GATE-13`, `RF-GATE-14`. |

---

## 4. OWASP Top 10:2025 & API Security Top 10 Alignment Summary

- **Broken Access Control / BOLA / BFLA (`API1`, `API5`)**: Enforced server-side by `security_boundary_middleware`, RBAC route rules (`operator` vs `viewer`), and allowlisted `ArtifactService.resolve_download` / `FilesystemService.validate_allowed_path`.
- **Security Misconfiguration (`A02`, `API8`)**: Non-loopback bindings fail closed without strong tokens (`test_dockerfile_env_fails_closed_when_started_without_token`).
- **Injection (`A05`)**: Parameterized queries + strict SQL identifier allowlists + Excel formula prefixing + HTML escaping.
- **Unrestricted Resource Consumption (`API4`)**: DuckDB `memory_limit`, worker memory budgeting, `max_concurrent_runs`, cursor pagination (`limit <= 500`), event log pruning (`<= 500`), plus Phase 2–3 request/file/XLSX bomb caps (`RF-GATE-06`).
- **Software Supply Chain Failures (`A03`)**: SHA-256 hash-locked Python full & runtime locks (`pip install --require-hashes`), `package-lock.json`, Gitleaks, `npm audit`, plus CI Trivy/SAST/SBOM/Dependabot (`RF-GATE-13`, `RF-GATE-14`).
