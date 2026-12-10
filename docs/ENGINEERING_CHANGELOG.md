# Engineering Changelog

## 2026-12-11 — Release closure and initial verified baseline

- Upgraded frontend build/test tooling to patched dependency versions and declared the Node.js runtime required for frontend rebuilds.
- Fixed PII masking for configured or heuristically selected primary-key columns across reconciliation persistence and report presentation; added API and export regression coverage.
- Unified benchmark elapsed-time reporting, preserved the prior engine timer as a separate field, added unique safe artifact tags and overwrite refusal, and moved transient datasets into ignored workspace storage.
- Ran fresh 250K and 1M benchmark workloads with expected discrepancy counts; preserved historical fixed-name reports.
- Verified Python, frontend, Playwright, dependency audit, and Windows launcher gates; documented Docker as blocked because Docker is not installed.
- Redacted workstation-specific paths from the archived legacy source and reviewed the initial tracked project scope.
- Added a durable readiness ledger, known-limitations register, and engineering changelog to preserve release context across sessions.
- Added SHA-256 hash-locked Python dependencies, verified a clean locked development install and all 28 Python tests, and separated the minimal 24-package container runtime lock from pytest/httpx tooling.
- Added a regression guard and operator guidance for loopback-only Compose port publishing; arbitrary Docker host-port publishing remains an explicitly unsupported exposure risk.
- Added the initial workspace commit: `eea430bc9fc8dd553bfe346f260d4fa5bf748f09`.

See [VERIFICATION.md](VERIFICATION.md) for exact evidence and [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md) for open gates and next actions.
