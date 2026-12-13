# Incident Response Runbook

## 1. Token / Session Compromise

1. Generate replacement high-entropy `RECONFORGE_AUTH_TOKEN` (and optional `RECONFORGE_READONLY_TOKEN`), `>= 24` characters.
2. Update secret configuration (or overwrite `/app/data/.reconforge_token` in Compose auto-init mode) and restart the service cleanly — changing `RECONFORGE_AUTH_TOKEN` immediately invalidates **all** prior `reconforge_session` HMAC signing keys and Bearer access.
3. Inspect `/api/audit/events` (`LOGIN`, `RUN_CREATED`, `PROFILE_*`) and reverse-proxy logs (`X-Request-ID`) for unauthorized actions; revoke compromised backup passphrases and rotate backups.

## 2. Brute-Force Authentication Abuse

- ReconForge enforces a 10-failure / 60-second sliding-window rate limit per effective client IP (`HTTP 429 RATE_LIMITED`) and emits `LOGIN_RATE_LIMITED` events in SQLite `audit_events`.
- Block offending client IPs at the host firewall / TLS reverse proxy; confirm `RECONFORGE_TRUST_PROXY_HEADERS=1` is enabled **only** behind a loopback/trusted proxy so `X-Forwarded-For` identifies real clients accurately.

## 3. Storage Exhaustion / Corrupted Database

1. Confirm `/api/ready` returns `503` with `storage_free_space_ok: false`.
2. Stop active runs cleanly, run `cli.py --out runs --cleanup-older-than-days <N>`, and verify `PRAGMA integrity_check` on `data/reconforge.sqlite3`.
3. If `reconforge.sqlite3` fails integrity checks, restore from the latest verified encrypted backup (`cli.py --restore <archive> --force`) and re-verify `/api/ready`.

## 4. Suspected Hostile Input / Parser Failure

- Input files are opened read-only and never modified. Preserve the offending input file hash, capture the `request_id` from server JSON logs, confirm size/ZIP-bomb/column rejections triggered (`ConfigurationError` / `400` / `413` / `403`), and keep `duckdb_spill_*` scratch directories clean.
