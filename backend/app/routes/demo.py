"""Deterministic 8-feed demo generation route."""
from __future__ import annotations

import asyncio
from fastapi import APIRouter, Request

from backend.recon_engine import generate_demo_dataset

from ..schemas import DemoGenerateRequest

router = APIRouter(prefix="/api/demo", tags=["demo"])


@router.post("/generate")
async def post_generate_demo(request: Request, req: DemoGenerateRequest = DemoGenerateRequest()) -> dict:
    ctx = request.app.state.ctx
    demo_root = ctx.settings.demo_dir
    result = await asyncio.to_thread(
        generate_demo_dataset,
        str(demo_root),
        seed=req.seed,
        rows_per_feed=req.rows_per_feed,
    )
    return {
        "seed": result["seed"],
        "rows_per_feed": result["rows_per_feed"],
        "source_dir": result["source_dir"],
        "target_dir": result["target_dir"],
        "manifest_yaml": result["manifest_yaml"],
        "manifest_json": result["manifest_json"],
        "paired_feed_count": result["paired_feed_count"],
        "unpaired_source_count": len(result["unpaired_source_files"]),
        "feeds_summary": {
            k: {
                "expected_status": v["status"],
                "keys": v["keys"],
                "source_rows": v["source_rows"],
                "target_rows": v["target_rows"],
                "expected_diagnostics": v["expected_diagnostics"],
            }
            for k, v in result["feeds"].items()
        },
    }
