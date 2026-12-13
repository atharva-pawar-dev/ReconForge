"""Transactional online backup and verified restore for ReconForge SQLite metadata, profiles, and run artifacts."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import posixpath
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

import duckdb

BACKUP_SCHEMA_VERSION = "1.0"
MANIFEST_FILENAME = "backup_manifest.json"
ALLOWED_TOP_LEVEL_DIRS = {"data", "runs"}
ENCRYPTED_MAGIC = b"RFENC1\n\x00"
MIN_PASSPHRASE_LENGTH = 12


def _find_openssl_exe() -> str:
    found = shutil.which("openssl")
    if found:
        return found
    git_openssl = Path(r"C:\Program Files\Git\usr\bin\openssl.exe")
    if git_openssl.is_file():
        return str(git_openssl)
    raise BackupValidationError(
        "OpenSSL binary is required for encrypted backup/restore but was not found on PATH."
    )


def _derive_keys(passphrase: str, salt: bytes) -> Tuple[str, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=64)
    enc_key_hex = dk[:32].hex()
    mac_key = dk[32:]
    return enc_key_hex, mac_key


def _encrypt_file_authenticated(plain_path: Path, out_enc_path: Path, passphrase: str) -> None:
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise BackupValidationError(
            f"Backup passphrase must be at least {MIN_PASSPHRASE_LENGTH} characters."
        )
    openssl_exe = _find_openssl_exe()
    salt = os.urandom(16)
    enc_key_hex, mac_key = _derive_keys(passphrase, salt)
    cipher_tmp = out_enc_path.with_suffix(".cipher.tmp")
    env = dict(os.environ)
    env["RECONFORGE_OSSL_KEY"] = enc_key_hex
    try:
        proc = subprocess.run(
            [
                openssl_exe,
                "enc",
                "-aes-256-cbc",
                "-pbkdf2",
                "-iter",
                "200000",
                "-salt",
                "-md",
                "sha256",
                "-in",
                str(plain_path),
                "-out",
                str(cipher_tmp),
                "-pass",
                "env:RECONFORGE_OSSL_KEY",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0 or not cipher_tmp.is_file():
            raise BackupValidationError(f"OpenSSL backup encryption failed: {proc.stderr.strip()}")
        mac = hmac.new(mac_key, ENCRYPTED_MAGIC + salt, hashlib.sha256)
        with open(cipher_tmp, "rb") as cf:
            while True:
                chunk = cf.read(1024 * 1024)
                if not chunk:
                    break
                mac.update(chunk)
        with open(out_enc_path, "wb") as out_f, open(cipher_tmp, "rb") as cf:
            out_f.write(ENCRYPTED_MAGIC)
            out_f.write(salt)
            out_f.write(mac.digest())
            shutil.copyfileobj(cf, out_f)
    finally:
        cipher_tmp.unlink(missing_ok=True)


def _decrypt_file_authenticated(enc_path: Path, out_plain_path: Path, passphrase: Optional[str]) -> None:
    if not passphrase:
        raise BackupValidationError(
            "Backup archive is encrypted; provide passphrase via --passphrase-env / RECONFORGE_BACKUP_PASSPHRASE."
        )
    header_len = len(ENCRYPTED_MAGIC) + 16 + 32
    file_size = enc_path.stat().st_size
    if file_size <= header_len:
        raise BackupValidationError("Encrypted backup archive is truncated or corrupted.")
    with open(enc_path, "rb") as ef:
        magic = ef.read(len(ENCRYPTED_MAGIC))
        if magic != ENCRYPTED_MAGIC:
            raise BackupValidationError("Unsupported encrypted backup header.")
        salt = ef.read(16)
        stored_mac = ef.read(32)
        enc_key_hex, mac_key = _derive_keys(passphrase, salt)
        calc_mac = hmac.new(mac_key, magic + salt, hashlib.sha256)
        while True:
            chunk = ef.read(1024 * 1024)
            if not chunk:
                break
            calc_mac.update(chunk)
    if not hmac.compare_digest(calc_mac.digest(), stored_mac):
        raise BackupValidationError(
            "Encrypted backup authentication failed (wrong passphrase or tampered archive)."
        )

    openssl_exe = _find_openssl_exe()
    cipher_tmp = out_plain_path.with_suffix(".cipher.tmp")
    env = dict(os.environ)
    env["RECONFORGE_OSSL_KEY"] = enc_key_hex
    try:
        with open(enc_path, "rb") as ef, open(cipher_tmp, "wb") as cf:
            ef.seek(header_len)
            shutil.copyfileobj(ef, cf)
        proc = subprocess.run(
            [
                openssl_exe,
                "enc",
                "-d",
                "-aes-256-cbc",
                "-pbkdf2",
                "-iter",
                "200000",
                "-md",
                "sha256",
                "-in",
                str(cipher_tmp),
                "-out",
                str(out_plain_path),
                "-pass",
                "env:RECONFORGE_OSSL_KEY",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0 or not out_plain_path.is_file():
            raise BackupValidationError("Encrypted backup decryption failed.")
    finally:
        cipher_tmp.unlink(missing_ok=True)


class BackupValidationError(ValueError):
    """Raised when a backup archive fails structural, path-safety, checksum, or DB integrity verification."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _copy_tree_regular_files(src_dir: Path, dst_dir: Path) -> None:
    if not src_dir.exists():
        return
    for root, dirs, files in os.walk(src_dir, followlinks=False):
        rel = Path(root).relative_to(src_dir)
        # Skip transient DuckDB spill directories if any remain
        dirs[:] = sorted(d for d in dirs if not d.startswith("duckdb_spill_") and not (Path(root) / d).is_symlink())
        target_parent = dst_dir / rel
        target_parent.mkdir(parents=True, exist_ok=True)
        for fname in sorted(files):
            src_file = Path(root) / fname
            if src_file.is_symlink() or not src_file.is_file():
                continue
            shutil.copy2(src_file, target_parent / fname)


def _sqlite_integrity_ok(sqlite_path: Path) -> str:
    con = sqlite3.connect(str(sqlite_path), timeout=15.0)
    try:
        row = con.execute("PRAGMA integrity_check").fetchone()
        res = str(row[0]) if row else "unknown"
    finally:
        con.close()
    if res.lower() != "ok":
        raise BackupValidationError(f"SQLite integrity check failed for {sqlite_path}: {res}")
    return res


def _rebase_path_value(val: str, *, run_id: str, source_runs_root: str, target_runs_root: Path) -> str:
    raw = str(val or "").strip()
    if not raw:
        return raw
    raw_posix = raw.replace("\\", "/")
    src_posix = source_runs_root.replace("\\", "/").rstrip("/")
    if src_posix and raw_posix.lower().startswith(src_posix.lower() + "/"):
        rel = raw_posix[len(src_posix) + 1 :]
        return str((target_runs_root / Path(rel)).resolve())
    marker = f"/{run_id}"
    idx = raw_posix.lower().find(marker.lower())
    if idx >= 0:
        rel = raw_posix[idx + 1 :]
        return str((target_runs_root / Path(rel)).resolve())
    return raw


def _rebase_sqlite_run_paths(sqlite_path: Path, *, source_runs_root: str, target_runs_root: Path) -> None:
    con = sqlite3.connect(str(sqlite_path), timeout=15.0)
    try:
        runs = con.execute("SELECT run_id, output_dir FROM runs").fetchall()
        for run_id, output_dir in runs:
            if output_dir:
                new_out = _rebase_path_value(
                    str(output_dir),
                    run_id=str(run_id),
                    source_runs_root=source_runs_root,
                    target_runs_root=target_runs_root,
                )
                con.execute("UPDATE runs SET output_dir = ? WHERE run_id = ?", (new_out, run_id))

        pairs = con.execute("SELECT run_id, pair_index, diff_db_path FROM run_pairs WHERE diff_db_path IS NOT NULL").fetchall()
        for run_id, pair_index, diff_db_path in pairs:
            new_diff = _rebase_path_value(
                str(diff_db_path),
                run_id=str(run_id),
                source_runs_root=source_runs_root,
                target_runs_root=target_runs_root,
            )
            con.execute(
                "UPDATE run_pairs SET diff_db_path = ? WHERE run_id = ? AND pair_index = ?",
                (new_diff, run_id, pair_index),
            )
        con.commit()
    finally:
        con.close()


def _verify_duckdb_files(runs_dir: Path) -> int:
    verified = 0
    if not runs_dir.exists():
        return verified
    for db_file in sorted(runs_dir.rglob("pair_diffs.duckdb")):
        con = duckdb.connect(str(db_file), read_only=True)
        try:
            tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
            if "discrepancies" in tables:
                con.execute("SELECT COUNT(*) FROM discrepancies").fetchone()
            verified += 1
        finally:
            con.close()
    return verified


def create_backup(
    archive_path: Path,
    *,
    data_root: Path,
    runs_root: Path,
    passphrase: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create a verified `.tar.gz` backup containing:
      - Online transactional snapshot of `data/reconforge.sqlite3` via `sqlite3.Connection.backup()`
      - Saved profiles under `data/profiles/`
      - Run artifacts, diff DuckDBs, logs, and certificates under `runs/`
      - `backup_manifest.json` with SHA-256 checksums and byte sizes for every file

    Note: Auth tokens (`.reconforge_token`) are intentionally excluded from backups.
    """
    archive_path = Path(archive_path).resolve()
    data_root = Path(data_root).resolve()
    runs_root = Path(runs_root).resolve()
    archive_path.parent.mkdir(parents=True, exist_ok=True)

    staging_root = Path(tempfile.mkdtemp(prefix="reconforge_backup_", dir=str(archive_path.parent)))
    tmp_archive = archive_path.parent / f".{archive_path.name}.tmp.{os.getpid()}"
    try:
        staged_data = staging_root / "data"
        staged_runs = staging_root / "runs"
        staged_data.mkdir(parents=True, exist_ok=True)
        staged_runs.mkdir(parents=True, exist_ok=True)

        sqlite_src = data_root / "reconforge.sqlite3"
        sqlite_integrity = "absent"
        if sqlite_src.is_file():
            sqlite_dst = staged_data / "reconforge.sqlite3"
            src_con = sqlite3.connect(str(sqlite_src), timeout=15.0)
            dst_con = sqlite3.connect(str(sqlite_dst), timeout=15.0)
            try:
                src_con.backup(dst_con)
            finally:
                dst_con.close()
                src_con.close()
            sqlite_integrity = _sqlite_integrity_ok(sqlite_dst)

        profiles_src = data_root / "profiles"
        if profiles_src.is_dir():
            _copy_tree_regular_files(profiles_src, staged_data / "profiles")

        if runs_root.is_dir():
            _copy_tree_regular_files(runs_root, staged_runs)

        manifest_files: List[Dict[str, Any]] = []
        total_bytes = 0
        for top in ("data", "runs"):
            top_dir = staging_root / top
            for p in sorted(top_dir.rglob("*")):
                if not p.is_file():
                    continue
                rel_posix = p.relative_to(staging_root).as_posix()
                size = p.stat().st_size
                total_bytes += size
                manifest_files.append(
                    {
                        "archive_path": rel_posix,
                        "size_bytes": size,
                        "sha256": _sha256_file(p),
                    }
                )

        manifest = {
            "schema_version": BACKUP_SCHEMA_VERSION,
            "created_at_utc": _utc_now_iso(),
            "source_runs_root": str(runs_root),
            "sqlite_integrity": sqlite_integrity,
            "file_count": len(manifest_files),
            "total_bytes": total_bytes,
            "files": manifest_files,
        }
        manifest_path = staging_root / MANIFEST_FILENAME
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        with tarfile.open(tmp_archive, "w:gz") as tf:
            tf.add(manifest_path, arcname=MANIFEST_FILENAME)
            for item in manifest_files:
                arcname = item["archive_path"]
                tf.add(staging_root / arcname, arcname=arcname)

        encrypted = False
        if passphrase is not None:
            enc_tmp = archive_path.parent / f".{archive_path.name}.enc.tmp.{os.getpid()}"
            try:
                _encrypt_file_authenticated(tmp_archive, enc_tmp, passphrase)
                os.replace(enc_tmp, archive_path)
                encrypted = True
            finally:
                enc_tmp.unlink(missing_ok=True)
        else:
            os.replace(tmp_archive, archive_path)

        return {
            "action": "backup",
            "archive_path": str(archive_path),
            "archive_size_bytes": archive_path.stat().st_size,
            "encrypted": encrypted,
            "sqlite_integrity": sqlite_integrity,
            "file_count": len(manifest_files),
            "total_bytes": total_bytes,
        }
    finally:
        if tmp_archive.exists():
            tmp_archive.unlink(missing_ok=True)
        shutil.rmtree(staging_root, ignore_errors=True)


def _validate_tar_member(member: tarfile.TarInfo) -> str:
    raw_name = member.name
    if not raw_name or raw_name.startswith("/") or "\\" in raw_name:
        raise BackupValidationError(f"Unsafe archive member path: {raw_name!r}")
    if ":" in raw_name.split("/")[0]:
        raise BackupValidationError(f"Unsafe archive member path (drive prefix): {raw_name!r}")
    norm = posixpath.normpath(raw_name)
    parts = PurePosixPath(raw_name).parts
    if any(p == ".." for p in parts) or norm.startswith("..") or norm.startswith("/"):
        raise BackupValidationError(f"Unsafe archive member traversal path: {raw_name!r}")
    if member.issym() or member.islnk():
        raise BackupValidationError(f"Unsafe archive link member rejected: {raw_name!r}")
    if not (member.isfile() or member.isdir()):
        raise BackupValidationError(f"Unsupported special file in archive rejected: {raw_name!r}")
    if member.isfile():
        if norm != MANIFEST_FILENAME and parts[0] not in ALLOWED_TOP_LEVEL_DIRS:
            raise BackupValidationError(f"Unexpected archive file location rejected: {raw_name!r}")
    return norm


def _has_existing_state(data_root: Path, runs_root: Path) -> bool:
    if (data_root / "reconforge.sqlite3").exists():
        return True
    profiles_dir = data_root / "profiles"
    if profiles_dir.is_dir() and any(profiles_dir.iterdir()):
        return True
    if runs_root.is_dir() and any(runs_root.iterdir()):
        return True
    return False


def restore_backup(
    archive_path: Path,
    *,
    data_root: Path,
    runs_root: Path,
    force: bool = False,
    passphrase: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Verify archive member paths, SHA-256 manifest checksums, SQLite integrity, and DuckDB diff DBs
    in an isolated staging directory before restoring into `data_root` and `runs_root`.
    """
    archive_path = Path(archive_path).resolve()
    data_root = Path(data_root).resolve()
    runs_root = Path(runs_root).resolve()
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_path}")

    if _has_existing_state(data_root, runs_root) and not force:
        raise FileExistsError(
            "Target data_root or runs_root already contains ReconForge state. "
            "Pass --force (or restore into clean directories) to overwrite."
        )

    parent_dir = data_root.parent if data_root.parent.exists() else archive_path.parent
    staging_root = Path(tempfile.mkdtemp(prefix="reconforge_restore_", dir=str(parent_dir)))
    try:
        effective_tar_path = archive_path
        with open(archive_path, "rb") as magic_f:
            head_magic = magic_f.read(len(ENCRYPTED_MAGIC))
        if head_magic == ENCRYPTED_MAGIC:
            effective_tar_path = staging_root / "decrypted_backup.tar.gz"
            _decrypt_file_authenticated(archive_path, effective_tar_path, passphrase)

        try:
            with tarfile.open(effective_tar_path, "r:gz") as tf:
                members = tf.getmembers()
                validated: List[tuple[tarfile.TarInfo, str]] = []
                for m in members:
                    norm = _validate_tar_member(m)
                    validated.append((m, norm))

                for m, norm in validated:
                    if m.isdir():
                        continue
                    dest = (staging_root / norm).resolve()
                    dest.relative_to(staging_root.resolve())
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    src_f = tf.extractfile(m)
                    if src_f is None:
                        raise BackupValidationError(f"Could not read archive member: {norm}")
                    with src_f, open(dest, "wb") as out_f:
                        shutil.copyfileobj(src_f, out_f)
        except (tarfile.TarError, EOFError, OSError) as exc:
            raise BackupValidationError(f"Invalid or corrupted backup archive {archive_path}: {exc}") from exc

        manifest_file = staging_root / MANIFEST_FILENAME
        if not manifest_file.is_file():
            raise BackupValidationError(f"Backup archive is missing {MANIFEST_FILENAME}.")

        try:
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BackupValidationError(f"Corrupted {MANIFEST_FILENAME}: {exc}") from exc

        entries = manifest.get("files")
        if not isinstance(entries, list):
            raise BackupValidationError(f"Invalid {MANIFEST_FILENAME}: 'files' must be a list.")

        expected_paths = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise BackupValidationError(f"Invalid manifest entry: {entry!r}")
            arc = str(entry.get("archive_path", ""))
            expected_sha = str(entry.get("sha256", ""))
            expected_size = int(entry.get("size_bytes", -1))
            if not arc or not expected_sha or expected_size < 0:
                raise BackupValidationError(f"Incomplete manifest entry: {entry!r}")
            fpath = (staging_root / arc).resolve()
            fpath.relative_to(staging_root.resolve())
            if not fpath.is_file():
                raise BackupValidationError(f"Archive missing file declared in manifest: {arc}")
            actual_size = fpath.stat().st_size
            if actual_size != expected_size:
                raise BackupValidationError(
                    f"Size mismatch for {arc}: expected {expected_size}, got {actual_size}"
                )
            actual_sha = _sha256_file(fpath)
            if actual_sha != expected_sha:
                raise BackupValidationError(
                    f"SHA-256 checksum mismatch for {arc}: expected {expected_sha}, got {actual_sha}"
                )
            expected_paths.add(arc)

        # Reject any unexpected payload files inside data/ or runs/ not covered by manifest
        for top in ("data", "runs"):
            top_dir = staging_root / top
            if not top_dir.exists():
                continue
            for p in top_dir.rglob("*"):
                if p.is_file():
                    rel = p.relative_to(staging_root).as_posix()
                    if rel not in expected_paths:
                        raise BackupValidationError(f"Unlisted file in backup archive: {rel}")

        sqlite_staged = staging_root / "data" / "reconforge.sqlite3"
        sqlite_integrity = "absent"
        if sqlite_staged.is_file():
            sqlite_integrity = _sqlite_integrity_ok(sqlite_staged)
            _rebase_sqlite_run_paths(
                sqlite_staged,
                source_runs_root=str(manifest.get("source_runs_root") or ""),
                target_runs_root=runs_root,
            )

        duckdb_verified = _verify_duckdb_files(staging_root / "runs")

        # Promote verified backup contents into target roots
        data_root.mkdir(parents=True, exist_ok=True)
        runs_root.mkdir(parents=True, exist_ok=True)

        if force:
            for db_sidecar in ("reconforge.sqlite3", "reconforge.sqlite3-wal", "reconforge.sqlite3-shm"):
                (data_root / db_sidecar).unlink(missing_ok=True)
            if (data_root / "profiles").exists():
                shutil.rmtree(data_root / "profiles")
            for child in list(runs_root.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink(missing_ok=True)

        if sqlite_staged.is_file():
            shutil.copy2(sqlite_staged, data_root / "reconforge.sqlite3")
        if (staging_root / "data" / "profiles").is_dir():
            _copy_tree_regular_files(staging_root / "data" / "profiles", data_root / "profiles")
        if (staging_root / "runs").is_dir():
            _copy_tree_regular_files(staging_root / "runs", runs_root)

        return {
            "action": "restore",
            "archive_path": str(archive_path),
            "encrypted": head_magic == ENCRYPTED_MAGIC,
            "data_root": str(data_root),
            "runs_root": str(runs_root),
            "sqlite_integrity": sqlite_integrity,
            "duckdb_verified_count": duckdb_verified,
            "file_count": len(entries),
        }
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)
