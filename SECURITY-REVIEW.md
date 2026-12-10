# ReconForge Security Review

Review date: 2026-12-11

## Scope and method

Reviewed report HTML/XSS handling, filesystem traversal and symlink boundaries, local API Host/Origin checks, SQL identifiers and parameterized values, logging and exports, PII masking, artifact download validation, subprocess use, runtime external-network behavior, and Docker port exposure. The review considered the current working tree and the focused regression suite.

## Current finding

| ID | Severity | Location | Finding | Status |
|---|---|---|---|---|
| RF-SEC-01 | HIGH | `Dockerfile:40` | Uvicorn listens on `0.0.0.0` without API authentication. If an operator publishes the container with `docker run -p 8000:8000`, Docker normally binds the host port on all host interfaces. A remote client can then access filesystem browsing, run controls, and artifacts. Host/Origin checks are not authentication. | Deployment-dependent risk remains open. |

### Conditions and mitigation

The finding requires the container port to be published beyond host loopback. The repository's supported local Compose configuration binds `127.0.0.1:8000:8000`, and `backend/tests/test_security.py::test_docker_compose_publishes_only_to_host_loopback` guards that setting. Documentation warns against unrestricted `docker run -p` publication and requires an authenticated deployment boundary and per-user storage isolation for non-loopback access.

The container must listen on a non-loopback interface internally for Docker bridge port forwarding. The repository does not implement application authentication, and arbitrary Docker port publication cannot be constrained by the image itself. Treat non-loopback container access as unsupported until an authenticated deployment boundary is configured. Docker image and Compose runtime behavior remain unverified because no container engine is available.

## Previously remediated issue

Configured PII columns used as primary keys previously bypassed masking in persisted diff keys and some presentation samples. The reconciliation projections and report outputs were corrected, with regression coverage for API responses, stored diffs, JSON, HTML, Excel, and Parquet. This issue is documented as fixed in [VERIFICATION.md](docs/VERIFICATION.md).

## Other reviewed areas

No additional exploitable issue was confirmed in the reviewed paths. Existing tests cover filesystem traversal and symlink escapes, artifact download traversal/tampering, Host/Origin guards, HTML escaping, spreadsheet formula injection, PII masking, and static runtime outbound-network behavior. This is not a certification for multi-user or network-accessible deployment.

## Verification evidence

- Python suite: 28 passed, with one existing Starlette/httpx deprecation warning.
- Focused security suite: 5 passed, with the same warning.
- Frontend dependency audit: 0 vulnerabilities; full frontend and Playwright evidence is recorded in [VERIFICATION.md](docs/VERIFICATION.md).
- Docker build and runtime: not tested; Docker is unavailable.

The release remains **NOT CERTIFIED PRODUCTION-READY**. See [PRODUCTION_READINESS_LEDGER.md](docs/PRODUCTION_READINESS_LEDGER.md) for all open release gates.
