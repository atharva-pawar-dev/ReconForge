#!/usr/bin/env python3
"""Deterministic CycloneDX 1.5 JSON SBOM generator and verifier for ReconForge lockfiles."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]


def _parse_pip_lock(path: Path) -> Dict[str, Dict[str, Any]]:
    raw = path.read_text(encoding="utf-8")
    logical_lines = raw.replace("\\\r\n", " ").replace("\\\n", " ").splitlines()
    pkgs: Dict[str, Dict[str, Any]] = {}
    for line in logical_lines:
        clean = line.strip()
        if not clean or clean.startswith("#") or "==" not in clean:
            continue
        pkg_spec = clean.split()[0].split(";", 1)[0]
        name, ver = pkg_spec.split("==", 1)
        base_name = name.split("[", 1)[0].strip()
        hashes = re.findall(r"--hash=sha256:([0-9a-f]{64})", clean)
        norm_key = base_name.lower().replace("_", "-")
        pkgs[norm_key] = {
            "name": base_name,
            "version": ver.strip(),
            "sha256_hashes": sorted(set(hashes)),
        }
    return pkgs


def _parse_npm_lock(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    packages = data.get("packages", {})
    seen = set()
    components: List[Dict[str, Any]] = []
    for pkg_path, meta in sorted(packages.items()):
        if not pkg_path or pkg_path == "":
            continue
        name = meta.get("name")
        if not name:
            # node_modules/<pkg> or node_modules/@scope/pkg
            marker = "node_modules/"
            idx = pkg_path.rfind(marker)
            name = pkg_path[idx + len(marker) :] if idx >= 0 else pkg_path
        version = str(meta.get("version") or "").strip()
        if not name or not version:
            continue
        purl = f"pkg:npm/{name.replace('@', '%40')}@{version}"
        if purl in seen:
            continue
        seen.add(purl)
        comp: Dict[str, Any] = {
            "type": "library",
            "bom-ref": purl,
            "name": name,
            "version": version,
            "scope": "optional" if meta.get("dev") else "required",
            "purl": purl,
        }
        integrity = str(meta.get("integrity") or "")
        if integrity.startswith("sha512-"):
            import base64
            try:
                digest_hex = base64.b64decode(integrity.split("-", 1)[1]).hex()
                comp["hashes"] = [{"alg": "SHA-512", "content": digest_hex}]
            except Exception:
                pass
        components.append(comp)
    return components


def build_cyclonedx_sbom(repo_root: Path) -> Dict[str, Any]:
    runtime_lock = repo_root / "requirements-runtime-lock.txt"
    dev_lock = repo_root / "requirements-lock.txt"
    npm_lock = repo_root / "frontend" / "package-lock.json"

    runtime_pkgs = _parse_pip_lock(runtime_lock)
    dev_pkgs = _parse_pip_lock(dev_lock)

    # Deterministic UUID derived strictly from LF-normalized lockfile bytes (cross-OS invariant)
    def _norm_bytes(p: Path) -> bytes:
        return p.read_bytes().replace(b"\r\n", b"\n")

    lock_digest = hashlib.sha256(
        _norm_bytes(runtime_lock) + _norm_bytes(dev_lock) + _norm_bytes(npm_lock)
    ).hexdigest()
    det_uuid = str(uuid.UUID(lock_digest[:32]))

    py_components: List[Dict[str, Any]] = []
    for norm_key in sorted(dev_pkgs):
        info = dev_pkgs[norm_key]
        is_runtime = norm_key in runtime_pkgs
        purl = f"pkg:pypi/{info['name'].lower()}@{info['version']}"
        comp: Dict[str, Any] = {
            "type": "library",
            "bom-ref": purl,
            "name": info["name"],
            "version": info["version"],
            "scope": "required" if is_runtime else "optional",
            "purl": purl,
        }
        if info["sha256_hashes"]:
            # Canonical sorted primary wheel/sdist SHA-256 hash list from lockfile
            comp["hashes"] = [{"alg": "SHA-256", "content": info["sha256_hashes"][0]}]
        py_components.append(comp)

    npm_components = _parse_npm_lock(npm_lock)
    all_components = sorted(
        py_components + npm_components,
        key=lambda c: (c["purl"], c["version"]),
    )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{det_uuid}",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "bom-ref": "reconforge@2.0.0",
                "name": "ReconForge",
                "version": "2.0.0",
            },
            "properties": [
                {"name": "reconforge:lockfiles_sha256", "value": lock_digest},
                {"name": "reconforge:python_runtime_packages", "value": str(len(runtime_pkgs))},
                {"name": "reconforge:python_total_locked_packages", "value": str(len(dev_pkgs))},
                {"name": "reconforge:npm_locked_packages", "value": str(len(npm_components))},
            ],
        },
        "components": all_components,
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate or verify deterministic CycloneDX 1.5 SBOM.")
    ap.add_argument("--out", default="sbom/reconforge-sbom.cdx.json", help="Output SBOM path")
    ap.add_argument("--verify", help="Verify existing SBOM matches current lockfiles byte-for-byte")
    args = ap.parse_args(argv)

    sbom = build_cyclonedx_sbom(REPO_ROOT)
    rendered = json.dumps(sbom, indent=2) + "\n"

    if args.verify:
        target = (REPO_ROOT / args.verify) if not Path(args.verify).is_absolute() else Path(args.verify)
        if not target.is_file():
            print(f"SBOM file not found: {target}", file=sys.stderr)
            return 1
        actual = target.read_text(encoding="utf-8").replace("\r\n", "\n")
        if actual != rendered:
            print("SBOM is out of sync with lockfiles. Re-run: python scripts/generate_sbom.py", file=sys.stderr)
            return 1
        print(f"SBOM VERIFIED: {len(sbom['components'])} components match lockfiles.")
        return 0

    out_path = (REPO_ROOT / args.out) if not Path(args.out).is_absolute() else Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(rendered.encode("utf-8"))
    print(f"Wrote CycloneDX 1.5 SBOM ({len(sbom['components'])} components) -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
