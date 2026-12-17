# ReconForge Owner Acceptance & Release Sign-Off Package (`RF-GATE-18`)

> **Classification**: **`PRODUCTION_CANDIDATE`**  
> **Release Scope**: PR from `release/production-hardening-001` -> `master` (`https://github.com/atharva-pawar-dev/ReconForge`)  
> **Notice**: All items below **require explicit repository owner action and authorization**. No owner approval, RPO/RTO acceptance, or third-party security sign-off is assumed or pre-checked.

---

## 1. GitHub Repository & Branch Protection Checklist (`master`)

Configure the following settings on `master` in GitHub (**Settings -> Rules / Branches -> Branch protection rule for `master`**):

- [ ] **Require a pull request before merging**
  - Require at least **1** approving review before merge
  - Enable **Dismiss stale pull request approvals when new commits are pushed**
- [ ] **Require status checks to pass before merging**
  - Enable **Require branches to be up to date before merging**
  - Select all 3 required workflow jobs from `.github/workflows/private-docker-ci.yml`:
    - `Docker Build, Auth, Hardened Compose, Trivy & Recovery`
    - `Secret Scan (Gitleaks), Python SAST, Pip-Audit & SBOM`
    - `Full Python, Frontend & Playwright Regression Suite`
- [ ] **Prevent history destruction & bypass**
  - **Do not** allow force pushes (`git push --force`) on `master`
  - **Do not** allow branch deletions on `master`
  - Enable **Do not allow bypassing the above settings** (enforce for administrators)
- [ ] **Pull request review & merge (`release/production-hardening-001` -> `master`)**
  - Review the open PR diff, CI checks, [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md), and [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md)
  - Owner approves and merges the PR (never self-merged automatically)

---

## 2. Proposed Operational Recovery & Retention Targets *(Owner Selection Required)*

*The values below are engineering proposals supported by benchmark and backup/restore tests; they are **NOT** owner-approved until explicitly signed below.*

| Parameter | Engineering Proposed Value | Supporting Evidence | Owner Decision (`Approve / Modify`) |
|---|---|---|---|
| **RPO (Recovery Point Objective)** | **24 hours** (daily scheduled `--backup --encrypt`) + pre-upgrade snapshots | `cli.py --backup --encrypt` online SQLite snapshot + SHA-256 manifest ([BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md)) | `[ ] Approve 24h` / Custom: `______` |
| **RTO (Recovery Time Objective)** | **< 30 minutes** (container startup + `--restore --force` + `/api/ready` verify) | Docker Compose + `restore_backup` verified in CI Run `49084848308` / `49085432675` (`test_backup_and_recovery.py`) | `[ ] Approve <30m` / Custom: `______` |
| **Run Artifact Retention** | **30 days** (`cli.py --out runs --cleanup-older-than-days 30`) | Documented in [DATA_LIFECYCLE_AND_RETENTION.md](DATA_LIFECYCLE_AND_RETENTION.md) | `[ ] Approve 30d` / Custom: `______` |
| **Encrypted Backup Retention** | **30–90 days** in restricted off-host storage + monthly restore drill | Authenticated `RFENC1` archive format | `[ ] Approve` / Custom: `______` |

---

## 3. Production Deployment Scope & External Gate Prerequisites

- [ ] **Approve Initial Deployment Scope** (`RF-GATE-18`): Single-organization, single-workspace deployment on an operator-controlled Linux host/VM using `docker-compose.prod.yml` inside a private/VPN network behind TLS reverse-proxy termination (no public internet listener, no multi-tenant isolation claims).
- [ ] **Complete Live Staging Verification (`RF-GATE-16`)**: Provision the owner Linux VM, internal DNS, TLS certificate, host `LUKS`/KMS volume encryption, and `/etc/reconforge/prod.env` secrets; execute [STAGING_PREFLIGHT.md](STAGING_PREFLIGHT.md) and pass `bash scripts/staging_preflight_verify.sh --live-url https://<staging-host>`.
- [ ] **Complete Independent Security Assessment (`RF-GATE-17`)**: Engage a qualified independent third-party assessor using [EXTERNAL_SECURITY_REVIEW_HANDOFF.md](EXTERNAL_SECURITY_REVIEW_HANDOFF.md) and remediate or formally accept any resulting findings.

---

## 4. Residual Risk Acceptance Register *(Owner Sign-Off)*

| Risk ID | Summary | Mitigating Controls | Owner Acceptance |
|---|---|---|---|
| `RR-01` | **No native SQLite/DuckDB database encryption at rest** | Mandatory host/volume encryption (`LUKS`/`dm-crypt`/KMS/BitLocker) + authenticated `RFENC1` backup encryption | `[ ] Accepted` |
| `RR-02` | **No application TLS or multi-tenant workspace separation** | Loopback port binding (`127.0.0.1:8000`), fail-closed token auth + RBAC, operator TLS reverse proxy on private/VPN | `[ ] Accepted` |
| `RR-03` | **`RFENC1` backup double-PBKDF2 derivation & process-umask archive file mode** | Encrypt-then-MAC (`HMAC-SHA256`) + unique salts/IVs verified; store archives in `0700` dir; scheduled for external crypto review (`RF-GATE-17`) | `[ ] Accepted` |
| `RR-04` | **ESLint `9.39.1` dev pin & non-blocking Starlette `httpx2` pytest warning** | ESLint is build/dev-only (never runtime); 0 production vulnerabilities across `npm audit --omit=dev` & `pip-audit` | `[ ] Accepted` |
| `RR-05` | **PyPI package publisher provenance not attested beyond SHA-256 hashes** | Separate `requirements-runtime-lock.txt` (`25` entries) & `requirements-lock.txt` (`35` entries) with `--require-hashes` + CycloneDX SBOM | `[ ] Accepted` |

---

## 5. Formal Owner Release Authorization

> Only mark **`PRODUCTION_READY`** in [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md) after all external gates (`RF-GATE-16`, `RF-GATE-17`, `RF-GATE-18`) and branch protection above are completed.

- Owner Name & Role: `_______________________________`
- PR Merge Authorized (`release/production-hardening-001` -> `master`): `[ ] YES`
- `RF-GATE-16` Staging Report Attached: `_______________________________`
- `RF-GATE-17` External Security Report Reference: `_______________________________`
- Target Release Date & Signature: `_______________________________`
