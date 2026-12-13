# Data Lifecycle, Privacy & Retention Policy

## 1. Local & Container Data Inventory

| Asset | Default Path | Sensitivity | Lifecycle & Cleanup |
|---|---|---|---|
| **Source & target input files** | Operator-provided allowlisted roots | Often contains business/PII records | Read in-place; ReconForge never modifies original input files. |
| **SQLite metadata & audit DB** | `data/reconforge.sqlite3` (`-wal`, `-shm`) | Run names, counts, config fingerprints, security audit events (no bulk data rows or passwords) | Persistent across runs; excluded from transient spill cleanup; backed up online via `cli.py --backup`. |
| **Saved profiles** | `data/profiles/` | Comparison rules & column mappings | Persistent operator configuration; included in backups. |
| **Container auto-init token** | `data/.reconforge_token` (POSIX `0600`) | High (operator API secret) | **Excluded** from `--backup` archives; rotate manually by replacing file and restarting container. |
| **Temporary DuckDB spill & staging** | `runs/<run_id>/.../duckdb_spill_*`, `/tmp/recon_inspect_*` | Transient subsets during joins/normalization | Deleted automatically on completion/error/cancellation; clean leftovers during maintenance when idle. |
| **Persistent diffs & sign-off exports** | `runs/<run_id>/` (`pair_diffs.duckdb`, `.xlsx`, `.html`, `.parquet`, `.json`) | Discrepancy rows & sample rows (masked only when `--pii-mask` is enabled) | Retained until purged via `cli.py --out runs --cleanup-older-than-days <N>`. |
| **Application & audit logs** | stdout (`RECONFORGE_LOG_FORMAT=json`), `logs/`, SQLite `audit_events` | Request IDs, IPs, run IDs, row counts (never raw PII/tokens/passwords) | Rotate stdout/container logs via Docker/host log driver (`json-file` `max-size`/`max-file`). |

## 2. Encryption at Rest & Secure Deletion Realities

- **Native DB encryption**: `reconforge.sqlite3`, `pair_diffs.duckdb`, and raw CSV/XLSX/Parquet files are **not** natively encrypted by SQLCipher. **Host full-disk / volume encryption (`LUKS`, `dm-crypt`, BitLocker, or cloud KMS encrypted disks) is mandatory** for any server storing confidential data.
- **Backup encryption**: Use `cli.py --backup <out.tar.gz.enc> --encrypt` (`RECONFORGE_BACKUP_PASSPHRASE`) to encrypt archives cleanly via OpenSSL AES-256 + Encrypt-then-MAC HMAC-SHA256 before moving off-host.
- **Deletion caveats**: Purging via `--cleanup-older-than-days` removes ReconForge-owned run folders from the active filesystem, **not** prior filesystem snapshots, backup archives, SQLite WAL pages prior to checkpoint, or unencrypted swap. Maintain synchronized retention windows across host snapshots and offline backups.

## 3. Recommended Baseline Retention Schedule (Pending Owner Sign-Off)

- `runs/<run_id>/` & temporary staging: `30` days (`cli.py --out runs --cleanup-older-than-days 30`) or per project audit window.
- Encrypted backup archives: `30–90` days in access-controlled backup storage.
- Security `audit_events` (SQLite): retain alongside `reconforge.sqlite3` or archive quarterly.
