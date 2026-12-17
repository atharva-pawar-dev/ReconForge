# Known Limitations

These are current, evidence-based constraints. See [VERIFICATION.md](VERIFICATION.md) for the latest executed commands and [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md) for gate status.

## Deployment and operations

- ReconForge supports single-user loopback mode (`local_loopback`, enforcing TCP loopback peer IP) and fail-closed token authentication (`RECONFORGE_AUTH_MODE=token` with optional read-only `RECONFORGE_READONLY_TOKEN` RBAC), but does not provide built-in TLS termination or multi-tenant user/storage isolation. Any network-accessible deployment must terminate TLS in front of ReconForge.
- `Dockerfile` defaults to `RECONFORGE_AUTH_MODE=token` and `RECONFORGE_AUTH_AUTO_INIT=0`, failing closed on startup if `docker run -p 8000:8000` is invoked without supplying `RECONFORGE_AUTH_TOKEN`. Supported local Compose (`127.0.0.1:8000:8000`) auto-initializes `/app/data/.reconforge_token`.
- Docker build and Compose lifecycle gates (`[1/7]`–`[7/7]` dev Compose and `[8/8]` hardened prod Compose `docker-compose.prod.yml`) were runtime-verified on Linux (`ubuntu-latest`) in GitHub Actions Run `49084848308` (`a15d241`); the local Windows workstation still has no Docker/Podman/nerdctl or WSL installed for local container execution.
- Clean provisioning on a completely empty Windows workstation has not been repeated during this session; verified existing `.venv` and checksum-verified Node `24.24.0` were used.
- Online backup/restore (`cli.py --backup` / `--restore`) and forced Uvicorn process-kill WAL recovery have been verified; OS-level hardware power loss, disk-full error handling, and physical storage corruption remain outside automated test coverage.

## Security and privacy

- PII masking is optional presentation redaction, not encryption, secure erasure, or input-file sanitization. Raw input remains on disk; when masking is disabled, raw discrepancy values are stored locally for investigation.
- Explicit PII masking lists are operator-controlled. Sensitive columns with non-obvious names should be named explicitly.
- Runtime external-network behavior is statically audited for covered modules, while package and browser downloads during setup require access to configured package mirrors.
- Python runtime and developer dependencies are installed from separate SHA-256 hash-locked files; verified Windows/Linux wheels matched the hashes. Dependency publisher identity and package-index provenance are not independently attested.

## Dependencies and compatibility

- The verified frontend runtime is Node.js `24.24.0`; its package manifest requires Node `>=22.13.0` to rebuild.
- ESLint `9.39.1` was retained because the selected React Hooks plugin's declared peer range excludes ESLint 10. npm reports the ESLint 9 line as no longer supported upstream; revisit when compatible plugin support is available.
- Python tests emit an existing Starlette/httpx deprecation warning recommending `httpx2`; tests pass, but the dependency compatibility should be reviewed separately.

## Performance and correctness scope

- Fresh reproducible performance evidence covers synthetic ten-column CSV workloads up to 2,500,000 configured rows per side (~4.99M total rows) on one Windows host (5.95 GB RAM, `2GB` DuckDB limit), plus `35`-column wide-schema constrained-memory (`192MB`) concurrency/spill tests in `test_capacity_and_failure.py`. It does not establish latency across arbitrary ultra-wide schemas at extreme scale or production bare-metal hardware.
- Drift classifications are statistical and advisory, not proof of an upstream cause.
- The HTML audit artifact is a local report with hashes and fingerprints, not a cryptographically signed certificate.
- PII masking does not prevent sensitive values from appearing in the original input data or in other operator-controlled copies.
