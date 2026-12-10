# Known Limitations

These are current, evidence-based constraints. See [VERIFICATION.md](VERIFICATION.md) for the latest executed commands and [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md) for gate status.

## Deployment and operations

- ReconForge is designed for one local user and does not provide built-in authentication or multi-tenant isolation. Do not expose it to untrusted networks without an authenticated, TLS-protected deployment boundary and per-user storage isolation.
- The Docker image's Uvicorn listener binds inside the container for port forwarding. The supported Compose configuration publishes only on host loopback; plain `docker run -p 8000:8000` can expose the unauthenticated API on every host interface. Use an explicit loopback mapping for local-only access.
- Docker and Docker Compose are **not runtime-verified** in the current environment because Docker, Podman, and nerdctl are unavailable; WSL is also not installed, and the repository has no configured remote CI runner. Static Dockerfile review is not a substitute for an image build, health check, volume persistence, or shutdown test.
- Clean provisioning on a completely empty Windows workstation has not been repeated during this closure; the already-installed Python environment and frontend dependencies were used for verification.
- Backup/restore, disk-full handling, power loss, and forced process termination have not been comprehensively exercised.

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

- Fresh reproducible performance evidence covers a synthetic ten-column CSV workload at 250,000 and 1,000,000 configured rows per side on one Windows host. It does not establish performance or reliability at larger scales, with other formats, or on other hardware.
- Drift classifications are statistical and advisory, not proof of an upstream cause.
- The HTML audit artifact is a local report with hashes and fingerprints, not a cryptographically signed certificate.
- PII masking does not prevent sensitive values from appearing in the original input data or in other operator-controlled copies.
