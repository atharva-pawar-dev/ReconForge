"""Strict Pydantic v2 request/response models for ReconForge API."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.recon_engine.config import parse_memory_limit_bytes

_MAX_CONFIGURED_WORKER_BYTES = 64 * (1024**3)


def validate_safe_feed_name(value: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned or len(cleaned) > 120:
        raise ValueError("feed_name must be 1..120 characters.")
    if cleaned in (".", "..") or ".." in cleaned or any(sep in cleaned for sep in ("/", "\\", ":", "\x00")):
        raise ValueError("feed_name contains forbidden path characters.")
    if any(ord(ch) < 32 for ch in cleaned):
        raise ValueError("feed_name contains control characters.")
    return cleaned


class RuleSettingsModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key_columns: List[str] = Field(default_factory=list)
    ignore_columns: List[str] = Field(default_factory=list)
    ignore_patterns: List[str] = Field(default_factory=list)
    include_columns: List[str] = Field(default_factory=list)
    col_map: Dict[str, str] = Field(default_factory=dict)
    abs_tol: float = Field(default=0.0, ge=0.0)
    rel_tol: float = Field(default=0.0, ge=0.0)
    col_tolerances: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    normalize_dates: bool = False
    date_order: Literal["MDY", "DMY", "ISO_ONLY"] = "MDY"
    normalize_booleans: bool = False
    bool_allow_tf: bool = True
    bool_allow_numeric: bool = False
    case_sensitive: bool = False
    no_trim: bool = False
    treat_nan_as_null: bool = True
    dup_mode: Literal["first", "multiset", "error"] = "first"
    short_row_policy: Literal["pad", "quarantine", "error"] = "pad"
    max_mismatch_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    max_sample_rows: int = Field(default=100, ge=0, le=5000)
    matched_sample_rows: int = Field(default=20, ge=0, le=1000)
    memory_limit: str = "2GB"
    threads: int = Field(default=0, ge=0, le=64)
    parallel_jobs: int = Field(default=2, ge=1, le=16)
    pair_prefixes: List[str] = Field(default_factory=list)
    environment_aliases: List[str] = Field(default_factory=list)
    pii_mask_enabled: bool = False
    pii_mask_columns: List[str] = Field(default_factory=list)
    header_override_src: Optional[bool] = None
    header_override_tgt: Optional[bool] = None
    delimiter_override_src: Optional[str] = None
    delimiter_override_tgt: Optional[str] = None

    @field_validator("memory_limit")
    @classmethod
    def _validate_memory_limit(cls, value: str) -> str:
        bytes_val = parse_memory_limit_bytes(value)
        if bytes_val > _MAX_CONFIGURED_WORKER_BYTES:
            raise ValueError(f"memory_limit={value!r} exceeds maximum supported cap (64GB).")
        return str(value).strip()


class InspectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["single", "folder", "manifest", "shards"] = "single"
    source_path: Optional[str] = None
    target_path: Optional[str] = None
    manifest_path: Optional[str] = None
    pair_prefixes: List[str] = Field(default_factory=list)
    environment_aliases: List[str] = Field(default_factory=list)
    header_override_src: Optional[bool] = None
    header_override_tgt: Optional[bool] = None
    delimiter_override_src: Optional[str] = None
    delimiter_override_tgt: Optional[str] = None
    suggest_keys: bool = True


class PairSelectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feed_name: str
    source_path: str
    target_path: str
    included: bool = True
    key_override: List[str] = Field(default_factory=list)

    @field_validator("feed_name")
    @classmethod
    def _validate_feed_name(cls, value: str) -> str:
        return validate_safe_feed_name(value)


class CreateRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = None
    mode: Literal["single", "folder", "manifest", "shards"] = "single"
    source_path: Optional[str] = None
    target_path: Optional[str] = None
    manifest_path: Optional[str] = None
    pair_overrides: Optional[List[PairSelectionModel]] = None
    profile_id: Optional[str] = None
    rerun_of_run_id: Optional[str] = Field(default=None, max_length=64)
    idempotency_key: Optional[str] = Field(default=None, max_length=96)
    rules: RuleSettingsModel = Field(default_factory=RuleSettingsModel)


class RerunExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = None
    pair_overrides: Optional[List[PairSelectionModel]] = None
    rules: Optional[RuleSettingsModel] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=96)


class ProfileCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    rules: RuleSettingsModel


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    rules: RuleSettingsModel


class ProfileImportRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    schema_version: str = "2.0"
    rules: RuleSettingsModel


class DemoGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=42, ge=1, le=2_147_483_647)
    rows_per_feed: int = Field(default=120, ge=40, le=50_000)


class NativePickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["file", "directory"] = "file"
    filter_preset: Literal["data", "manifest", "any"] = "data"
    initial_path: Optional[str] = None
    title: Optional[str] = Field(default=None, max_length=120)
