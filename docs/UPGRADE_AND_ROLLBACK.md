# Upgrade & Rollback Procedure

## 1. Pre-Upgrade Checklist

1. Pause new reconciliation submissions (confirm `GET /api/runs?status=RUNNING` returns 0 active runs, or accept `INTERRUPTED` recovery for in-flight runs).
2. Take a full encrypted offline backup (`cli.py --backup pre_upgrade.tar.gz.enc --encrypt`).
3. Verify lockfile/SBOM integrity on target release tag (`python scripts/generate_sbom.py --verify sbom/reconforge-sbom.cdx.json`).

## 2. Upgrade Execution

Note: `MetadataDatabase.initialize()` automatically snapshots `reconforge.sqlite3.pre_v<old>_to_v<new>.bak` before applying idempotent SQLite migrations inside a `BEGIN IMMEDIATE` transaction.

```bash
docker compose -f docker-compose.prod.yml stop --timeout 25
git fetch --tags origin
git checkout <target-release-tag-or-sha>
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d --wait
curl -fsS http://127.0.0.1:8000/api/ready
```

## 3. Rollback Procedure

If startup or post-upgrade smoke checks fail:

```bash
docker compose -f docker-compose.prod.yml stop --timeout 25
git checkout <previous-known-good-sha>
python3 cli.py --restore pre_upgrade.tar.gz.enc --data-root ... --runs-root ... --force
docker compose -f docker-compose.prod.yml up -d --wait
```
