"""Saved reconciliation profile CRUD and portable `.recon.json` import/export."""
from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, List

from backend.recon_engine import Config

from ..db import MetadataDatabase
from ..schemas import ProfileCreateRequest, ProfileImportRequest, ProfileUpdateRequest, RuleSettingsModel
from ..settings import AppSettings


class ProfileService:
    def __init__(self, settings: AppSettings, db: MetadataDatabase):
        self._settings = settings
        self._db = db

    def _validate_rules(self, rules: RuleSettingsModel) -> Dict[str, Any]:
        d = rules.model_dump()
        # Run full engine Config validation (tolerances, memory_limit, col_map collisions, etc.)
        Config(
            key_columns=d["key_columns"],
            ignore_columns=d["ignore_columns"],
            ignore_patterns=d["ignore_patterns"],
            include_columns=d["include_columns"],
            col_map=d["col_map"],
            abs_tol=d["abs_tol"],
            rel_tol=d["rel_tol"],
            col_tolerances=d["col_tolerances"],
            normalize_dates=d["normalize_dates"],
            date_order=d["date_order"],
            normalize_booleans=d["normalize_booleans"],
            bool_allow_tf=d["bool_allow_tf"],
            bool_allow_numeric=d["bool_allow_numeric"],
            case_sensitive=d["case_sensitive"],
            no_trim=d["no_trim"],
            treat_nan_as_null=d["treat_nan_as_null"],
            dup_mode=d["dup_mode"],
            short_row_policy=d["short_row_policy"],
            max_mismatch_pct=d["max_mismatch_pct"],
            max_sample_rows=d["max_sample_rows"],
            matched_sample_rows=d["matched_sample_rows"],
            memory_limit=d["memory_limit"],
            threads=d["threads"],
            parallel_jobs=d["parallel_jobs"],
            pair_prefixes=d["pair_prefixes"],
            pii_mask_enabled=d["pii_mask_enabled"],
            pii_mask_columns=d["pii_mask_columns"],
        )
        return d

    def _mirror_to_disk(self, profile: Dict[str, Any]) -> None:
        self._settings.profiles_dir.mkdir(parents=True, exist_ok=True)
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", profile["profile_id"])
        target = self._settings.profiles_dir / f"{safe_id}.recon.json"
        target.write_text(json.dumps(profile, indent=2), encoding="utf-8")

    def list_profiles(self) -> List[Dict[str, Any]]:
        return self._db.list_profiles()

    def get_profile(self, profile_id: str) -> Dict[str, Any]:
        prof = self._db.get_profile(profile_id)
        if not prof:
            raise KeyError(f"Profile {profile_id!r} not found.")
        return prof

    def create_profile(self, req: ProfileCreateRequest) -> Dict[str, Any]:
        rules_dict = self._validate_rules(req.rules)
        slug = re.sub(r"[^a-z0-9]+", "-", req.name.strip().lower()).strip("-")[:32] or "profile"
        profile_id = f"{slug}-{uuid.uuid4().hex[:8]}"
        saved = self._db.upsert_profile(
            profile_id=profile_id,
            name=req.name.strip(),
            description=req.description.strip(),
            rules=rules_dict,
            is_update=False,
        )
        self._mirror_to_disk(saved)
        return saved

    def update_profile(self, profile_id: str, req: ProfileUpdateRequest) -> Dict[str, Any]:
        rules_dict = self._validate_rules(req.rules)
        saved = self._db.upsert_profile(
            profile_id=profile_id,
            name=req.name.strip(),
            description=req.description.strip(),
            rules=rules_dict,
            is_update=True,
        )
        self._mirror_to_disk(saved)
        return saved

    def delete_profile(self, profile_id: str) -> None:
        deleted = self._db.delete_profile(profile_id)
        if not deleted:
            raise KeyError(f"Profile {profile_id!r} not found.")
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", profile_id)
        disk_file = self._settings.profiles_dir / f"{safe_id}.recon.json"
        if disk_file.is_file():
            disk_file.unlink()

    def import_profile(self, req: ProfileImportRequest) -> Dict[str, Any]:
        return self.create_profile(
            ProfileCreateRequest(name=req.name, description=req.description, rules=req.rules)
        )

    def export_profile(self, profile_id: str) -> Dict[str, Any]:
        prof = self.get_profile(profile_id)
        return {
            "format": "reconforge_profile",
            "schema_version": prof.get("schema_version", "2.0"),
            "version": prof.get("version", 1),
            "name": prof["name"],
            "description": prof.get("description", ""),
            "exported_from_profile_id": prof["profile_id"],
            "rules": prof["rules"],
        }
