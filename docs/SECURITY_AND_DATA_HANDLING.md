# Security, Privacy, and Local Data Handling

## 1. Deployment Scope & Threat Model Disclosure

ReconForge is engineered as a **single-user, local-first workstation application** for enterprise migration engineers, QA leads, and data stewards running reconciliations on local files.

- **No Built-In Multi-Tenant Authentication**: ReconForge relies on OS user-account isolation and loopback network binding (`127.0.0.1`). Do **not** expose the Uvicorn port (`0.0.0.0`) directly to untrusted corporate networks or the public internet without placing it behind an authenticated reverse proxy, TLS termination, and multi-user storage isolation.
- **Container Port Publishing**: Use `docker compose up --build` for the supported local container deployment; Compose binds the host port to `127.0.0.1`. Do not publish with `docker run -p 8000:8000`, which normally binds every host interface and exposes the unauthenticated API. If direct Docker use is unavoidable for local-only access, publish explicitly as `-p 127.0.0.1:8000:8000`. Non-loopback access requires an authenticated deployment boundary and per-user storage isolation.

---

## 2. Network & Origin Boundaries

1. **Loopback Default Binding**:
   - `AppSettings.host` and `run_reconforge.ps1` bind strictly to `127.0.0.1:8000` by default.
   - `docker-compose.yml` publishes strictly to host loopback (`127.0.0.1:8000:8000`).
   - The UI header indicator (`LOCAL PROCESSING • 127.0.0.1`) dynamically queries `/api/health` and reflects the actual runtime bind address.
2. **Host & Origin Guards**:
   - FastAPI HTTP middleware and the `/ws/runs/{run_id}` WebSocket endpoint validate `Host` and `Origin` headers against an explicit local allowlist (`127.0.0.1` / `localhost` ports `8000`, `5173`, `4173`), rejecting cross-site browser requests and DNS-rebinding attempts with HTTP `403` / WebSocket close code `1008`.
   - Wildcard CORS (`*`) with credentials is never used.
3. **Zero Runtime External Network Calls**:
   - Runtime execution makes **zero** outbound calls to external APIs, LLMs, telemetry/analytics endpoints, remote fonts, or CDNs. All UI assets and `audit_certificate.html` stylesheets are bundled inline/locally.
   - Verified automatically in `backend/tests/test_security.py::test_static_zero_external_network_audit`, which parses the Python AST of every runtime module in `backend/recon_engine`, `backend/app`, `cli.py`, and `file_comp_optimized.py`.
   - *Setup vs. Runtime Distinction*: Initial environment setup (`pip install`, `npm install`, `npx playwright install`) downloads packages from PyPI/npm/Playwright mirrors; once installed, all reconciliation workflows operate completely offline.

### Container Dependency Resolution
- Docker installs the minimal `requirements-runtime-lock.txt` with pip `--require-hashes`; its exact runtime versions are maintained in `requirements-runtime.in`. The Windows launcher and developer/test environment use the full `requirements-lock.txt`, pinned in `requirements-pins.in`.
- The runtime lock contains 24 packages and excludes pytest/httpx development tooling. Hash-enforced wheel downloads were verified for Windows CPython 3.11 and Linux manylinux x86_64 tags relevant to the Python 3.11 slim container base. This confirms downloaded package bytes match the lock's hashes, but does not independently attest package publisher identity or PyPI provenance. Docker image build/runtime remains unverified because no container engine is available.
- The frontend toolchain was upgraded and verified under Node.js `v24.24.0` (minimum declared runtime `>=22.13.0`). `npm audit` and `npm audit --omit=dev` report zero vulnerabilities after upgrading Playwright, Vite, Vitest, and TypeScript ESLint. ESLint is pinned to `9.39.1` because the React Hooks lint plugin's declared peer range does not include ESLint 10.

---

## 3. Filesystem & Artifact Isolation

1. **Allowlisted Filesystem Browser & Engine Inputs**:
   - `FilesystemService.validate_allowed_path` enforces an explicit allowlist of roots (`workspace_root`, `data_root`, `runs_root`, plus optional operator-configured `RECONFORGE_ALLOWED_ROOTS`).
   - Every path supplied to `/api/fs/browse`, `/api/inspect`, and `POST /api/runs` is canonicalized and resolved (`Path.resolve()`) prior to access. Relative path traversal (`..`) and symlinks/junctions pointing outside allowed roots are rejected with HTTP `403`.
2. **Opaque Allowlisted Artifact Downloads**:
   - Public API responses strip local absolute artifact paths and expose opaque `artifact_id` handles (`/api/runs/{run_id}/artifacts/{artifact_id}`).
   - On download, `ArtifactService.resolve_download` verifies the `artifact_id` exists in the run's SQLite manifest, rejects symlinks, and verifies the resolved target path resides strictly beneath `runs_root`.

---

## 4. Injection Defenses & Output Sanitization

- **SQL Parameterization**: Filter values, cursors, limits, and primary-key searches in `query_pair_diffs` and SQLite repositories use bound query parameters (`?`). Dynamic column identifiers are validated against the dataset's recorded schema allowlist and quoted via `qident`.
- **Spreadsheet Formula Injection Defense**: `exporters.sanitize_excel_string` strips illegal XML control characters and neutralizes strings starting with `=`, `+`, `@`, tab/CR-prefixed operators, or non-numeric `-` payloads by prefixing a literal leading apostrophe (`'`) and forcing string cell typing (`data_type = "s"`), while keeping valid negative numeric literals (e.g., `-123.45`) intact.
- **HTML XSS Defense**: `write_audit_certificate_html` escapes all filenames, headers, diagnostic examples, and sample row values with `html.escape`, verified against `<script>` injection payloads in unit tests.
- **Log Hygiene**: `ingestion_issues.json`, SQLite run records, exception messages, and WebSocket events record row numbers, structural column counts, and error classes without dumping raw sensitive data rows into logs.

---

## 5. Persistence Locations, PII Masking Scope & Data Retention

### Where Data Lives Locally
- **Source & Target Inputs**: Read in-place without modification; ReconForge never writes temporary or output files into user input directories by default.
- **Metadata SQLite DB**: `data/reconforge.sqlite3` (plus `-wal` / `-shm` files).
- **Per-Run Outputs & Diff Stores**: `runs/<run_id>/` (or `--out` in CLI mode), containing Excel workbooks, JSON summaries, `audit_certificate.html`, execution logs, optional Parquet/CSV.GZ diff exports, and `pair_diffs.duckdb`.
- **Temporary Spill Files**: Created per worker under `runs/<run_id>/.../duckdb_spill_*` and deleted automatically upon pair completion.

### Exact Scope & Limitations of PII Masking (`--pii-mask` / `pii_mask_enabled`)
- **What Is Masked**: When enabled, explicitly configured or heuristically matched `NAME`, `ADDR`, `EMAIL`, `SSN`, `PHONE`, `TAX_ID`, `CARD`, `IBAN`, `PASSPORT`, and `DOB` columns are redacted (e.g., `J***e (len=8)`) whether they are key or value columns. The masking applies to discrepancy and matched-sample values, drift-diagnostic examples, JSON summaries, the UI Diff Explorer, Excel, `audit_certificate.html`, and Parquet/CSV.GZ exports.
- **What Is NOT Masked**:
  1. Original input files on disk.
  2. PII masking is **presentation redaction**, not cryptographic encryption or secure erasure. When `pii_mask_enabled` is `false` (default), raw discrepancy values are stored locally inside `pair_diffs.duckdb` to support side-by-side root-cause investigation.
  3. Columns omitted from an explicit `pii_mask_columns` list are not masked unless they are heuristically selected; operators remain responsible for configuring sensitive column names that do not match the built-in hints.
- **HTML Audit Record Notice**: `audit_certificate.html` (and any browser Print-to-PDF generated from it) records streaming SHA-256 input file digests and configuration fingerprints, but is an operator-generated local audit record, not a cryptographically signed PKI certificate.

### Safe Data Retention Cleanup
Use the built-in CLI retention command to purge old ReconForge-owned run folders without touching non-ReconForge directories or source data:
```powershell
.\.venv\Scripts\python.exe cli.py --out runs --cleanup-older-than-days 7
```
