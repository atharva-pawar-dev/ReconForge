# Backup & Disaster Recovery

## 1. Proposed Recovery Objectives *(Pending Owner Sign-Off)*

- **Proposed RPO (Recovery Point Objective)**: **24 hours** (daily scheduled encrypted backups) or immediately prior to upgrades/bulk batches. Metadata, profiles, diffs, and reports since the last backup would require re-running reconciliation against source inputs.
- **Proposed RTO (Recovery Time Objective)**: **< 30 minutes** on a provisioned container/workstation host (pull image/checkout code + `--restore --force` + start service + verify `/api/ready`).
*(These targets are engineering baselines and remain `BLOCKED` on owner approval in `RF-GATE-18`.)*

## 2. Creating an Authenticated Encrypted Backup

```powershell
# Store passphrase in environment variable ONLY (never pass secrets as CLI flags)
$env:RECONFORGE_BACKUP_PASSPHRASE = "<strong-random-passphrase-min-12-chars>"
.\.venv\Scripts\python.exe cli.py --backup backups\reconforge_snapshot.tar.gz.enc --encrypt --data-root data --runs-root runs
```

Inside Docker production container:
```bash
docker compose -f docker-compose.prod.yml exec -T -e RECONFORGE_BACKUP_PASSPHRASE="${RECONFORGE_BACKUP_PASSPHRASE}" reconforge \
  python cli.py --backup /tmp/reconforge_snapshot.tar.gz.enc --encrypt --data-root /app/data --runs-root /app/runs
```

Backup contents: consistent online SQLite snapshot (`sqlite3.Connection.backup()`), `data/profiles/`, `runs/` artifacts/`pair_diffs.duckdb`, and SHA-256 manifest. `.reconforge_token` and transient `duckdb_spill_*` directories are excluded.

## 3. Verifying & Restoring to a Clean Environment

`--restore` fails closed before altering target directories if:
- `RFENC1` HMAC-SHA256 authentication fails (wrong passphrase or tampered ciphertext),
- any tar member uses `..`, absolute paths, or symlinks/hardlinks,
- any file violates its manifest SHA-256 checksum or byte size, or
- SQLite `PRAGMA integrity_check` or DuckDB `pair_diffs.duckdb` verification fails.

```powershell
$env:RECONFORGE_BACKUP_PASSPHRASE = "<strong-random-passphrase>"
.\.venv\Scripts\python.exe cli.py --restore backups\reconforge_snapshot.tar.gz.enc --data-root data_restored --runs-root runs_restored --force
```

## 4. Crash Recovery Verification

On restart after ungraceful process termination (`SIGKILL` / power cut), `MetadataDatabase.initialize()` automatically recovers SQLite WAL state and transitions stale `QUEUED` / `RUNNING` / `CANCEL_REQUESTED` runs to `INTERRUPTED` (`RUN_INTERRUPTED` event), preventing hung active state. Re-run interrupted jobs cleanly after startup.
