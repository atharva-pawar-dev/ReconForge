# Security Verification Matrix

> **Assurance Disclosure**: Self-authored automated tests, static analysis, container image scans, and secret scans validate implemented engineering controls, **not** an independent third-party penetration test or formal regulatory certification.

| Control Area | Verification Evidence | Tooling / Test Coverage |
|---|---|---|
| **Authentication, Fail-Closed & RBAC** | `test_security.py`: Dockerfile `0.0.0.0` subprocess exit (`!= 0`), Bearer/`X-ReconForge-Token`, cookie HMAC, DB-persisted session logout revocation across restart, `operator` vs `viewer` RBAC, login rate-limit `429`, redacted unauth health/ready | `pytest` + live Docker CI `[1/7]`–`[4/7]` |
| **Proxy, CSRF, Headers & Payload Limits** | `test_security.py`: `Host` allowlist, `Origin` check, `Sec-Fetch-Site: cross-site` `403`, `trust_proxy_headers` `X-Forwarded-For` loopback rejection & spoof resistance, CSP/nosniff/DENY/HSTS headers, `413 PAYLOAD_TOO_LARGE`, redacted `500` + `request_id` | `pytest` |
| **Filesystem, Artifact & Shard Boundaries** | `test_security.py`: traversal (`..`), symlink escapes, multi-token shard escapes, `feed_name` traversal, tar archive traversal/symlink rejection, `audit_events` RBAC | `pytest` (note OS symlink creation test skipped on non-admin Windows; executed unskipped on Linux CI) |
| **Ingestion DoS & Input Immutability** | `test_ingestion_security.py`: file size cap, column cap, XLSX ZIP-bomb ratio & ZIP-slip checks, Parquet/Gzip magic headers, bounded `.gz`/`.zst` decompression stream, input SHA-256 immutability | `pytest` |
| **Secrets Scanning** | `gitleaks detect --redact --source . --log-opts="master"` + GitHub CI Gitleaks job (`0` secrets across commit history) | `gitleaks` |
| **SAST & Dependency/Container Scans** | `npm audit`, `npm audit --omit=dev` (`0` vulnerabilities), `pip check`, `pip-audit` (`0` known CVEs), Python `bandit` (`HIGH=0`), Trivy container image scan (`CRITICAL=0, HIGH=0` fixable CVEs in Run `49084848308`), deterministic CycloneDX 1.5 SBOM (`sbom/reconforge-sbom.cdx.json`, `363` components) | CI Run `49084848308` + local audits |
| **Authenticated Browser E2E** | `frontend/e2e/auth_journey.spec.ts` + `reconforge.spec.ts`: real browser login gate, viewer 403 block, operator workflow, downloads & restart persistence | Playwright Chromium |

See [SECURITY_THREAT_MODEL.md](SECURITY_THREAT_MODEL.md) and [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md) for gate statuses and open blockers (`RF-GATE-17` independent security review).
