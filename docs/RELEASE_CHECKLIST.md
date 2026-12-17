# Production Release Checklist (Gates A–H)

Target Branch: `release/production-hardening-001` -> `master`

External closure handoff packages:
- Live Staging Preflight (`RF-GATE-16`): [STAGING_PREFLIGHT.md](STAGING_PREFLIGHT.md) + `scripts/staging_preflight_verify.sh`
- External Security Review Handoff (`RF-GATE-17`): [EXTERNAL_SECURITY_REVIEW_HANDOFF.md](EXTERNAL_SECURITY_REVIEW_HANDOFF.md)
- Owner Acceptance & Branch Protection (`RF-GATE-18`): [OWNER_ACCEPTANCE_PACKAGE.md](OWNER_ACCEPTANCE_PACKAGE.md)

| Gate | Requirement Summary | Code & Test Status | Blocking Owner / External Sign-Off |
|---|---|---|---|
| **GATE A** | Functional correctness (`35+` Python tests, capacity/failure tests, E2E) | Passing locally + Linux CI | — |
| **GATE B** | Application security (`RF-GATE-02`..`07`: auth, RBAC, persistent logout, CSP/CSRF/413, XLSX zip-bomb, ingestion limits, PII masking) | Verified in automated suites | — |
| **GATE C** | Database & recovery (SQLite `v1->v2` upgrade + `.bak` snapshot, rollback test, encrypted `--backup --encrypt`/`--restore`, Uvicorn `proc.kill()` + Docker `SIGKILL` recovery) | Verified in automated suites | Owner approval of proposed RPO (`24h`) / RTO (`<30m`) (`RF-GATE-18`) |
| **GATE D** | Deployment (`Dockerfile` + `docker-compose.prod.yml` `read_only`, `cap_drop: ALL`, loopback + TLS proxy docs) | Verified in GitHub Actions Docker CI | Live owner staging VM + real TLS certificate (`RF-GATE-16`) |
| **GATE E** | Reliability & performance (`scale-2m5-v2`, `192MB` wide-schema multi-batch, queue cancellation, `/api/ready` disk check, JSON logging, `X-Request-ID`) | Verified locally + CI | — |
| **GATE F** | Supply chain (Gitleaks, Trivy, Bandit, `pip-audit`, `npm audit`, SHA-256 Python locks, CycloneDX 1.5 SBOM, Dependabot) | Verified locally + GitHub CI | — |
| **GATE G** | Operational documentation pack (11 operational/security runbooks synchronized with code) | Complete | — |
| **GATE H** | Independent assurance & owner approval | **BLOCKED (External)** | **Required**: Independent third-party security review (`RF-GATE-17`) + Formal owner acceptance (`RF-GATE-18`) |

## Release Sign-Off Block

- [ ] **Owner approved deployment scope** (single-organization, single-workspace, private/internal behind TLS proxy, host volume encryption)
- [ ] **Owner accepted RPO (`24h`) / RTO (`<30m`) and retention (`30d`) baseline**
- [ ] **Owner accepted residual dependencies disclosures** (`ESLint 9.39.1` upstream support caveat, non-blocking Starlette `httpx2` warning, SHA-256 lock vs external PyPI publisher provenance attestation)
- [ ] **Independent security review report attached (`RF-GATE-17`)**
- [ ] **Staging VM + real TLS proxy smoke verification signed off (`RF-GATE-16`)**
