"""Versioned, replayable WebSocket event broadcaster for run telemetry."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional, Set

from fastapi import WebSocket

from .db import MetadataDatabase, TERMINAL_RUN_STATES


class RunEventHub:
    """
    Coordinates persisted monotonic `run_events` in SQLite with live asyncio WebSocket subscribers.
    Supports reconnect replay (`?after_seq=N`) and safe cross-thread emission from worker threads.
    """

    def __init__(self, db: MetadataDatabase):
        self._db = db
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._subscribers: Dict[str, Set[asyncio.Queue]] = {}

    def bind_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def emit_from_worker(self, run_id: str, event_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Persist event synchronously in SQLite and fan out non-blockingly to active WebSocket queues."""
        envelope = self._db.append_run_event(run_id, event_type, payload)
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._fan_out_on_loop, run_id, envelope)
        return envelope

    def _fan_out_on_loop(self, run_id: str, envelope: Dict[str, Any]) -> None:
        queues = self._subscribers.get(run_id)
        if not queues:
            return
        for q in list(queues):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(envelope)
            except asyncio.QueueFull:
                pass

    async def stream_to_websocket(self, websocket: WebSocket, run_id: str, after_seq: int = 0) -> None:
        await websocket.accept()
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subscribers.setdefault(run_id, set()).add(queue)

        try:
            # 1. Replay persisted history after `after_seq`
            run_record = self._db.get_run(run_id, include_details=False)
            if not run_record:
                await websocket.send_json({
                    "schema_version": "2.0",
                    "run_id": run_id,
                    "seq": 0,
                    "event_type": "ERROR",
                    "payload": {"message": f"Run {run_id!r} not found."},
                })
                await websocket.close(code=1008)
                return

            history = self._db.list_run_events(run_id, after_seq=after_seq)
            last_seq = after_seq
            for evt in history:
                await websocket.send_json(evt)
                last_seq = max(last_seq, int(evt["seq"]))

            # Send current run snapshot so reconnecting UI always has authoritative status
            run_record = self._db.get_run(run_id, include_details=False) or run_record
            await websocket.send_json({
                "schema_version": "2.0",
                "run_id": run_id,
                "seq": last_seq,
                "event_type": "SNAPSHOT",
                "payload": {
                    "status": run_record["status"],
                    "outcome": run_record.get("outcome"),
                    "completed_pairs": run_record.get("completed_pairs", 0),
                    "total_pairs": run_record.get("total_pairs", 0),
                    "overall_match_rate_pct": run_record.get("overall_match_rate_pct", 0.0),
                },
            })

            if run_record["status"] in TERMINAL_RUN_STATES:
                return

            # 2. Stream live events with periodic heartbeat until run enters terminal state
            while True:
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=15.0)
                    if int(evt["seq"]) <= last_seq:
                        continue
                    last_seq = int(evt["seq"])
                    await websocket.send_json(evt)
                    st = evt.get("payload", {}).get("status")
                    if st in TERMINAL_RUN_STATES or evt["event_type"] in (
                        "RUN_SUCCEEDED",
                        "RUN_FAILED",
                        "RUN_CANCELLED",
                        "RUN_INTERRUPTED",
                    ):
                        break
                except asyncio.TimeoutError:
                    latest = self._db.get_run(run_id, include_details=False)
                    if not latest or latest["status"] in TERMINAL_RUN_STATES:
                        if latest:
                            await websocket.send_json({
                                "schema_version": "2.0",
                                "run_id": run_id,
                                "seq": last_seq,
                                "event_type": "SNAPSHOT",
                                "payload": {
                                    "status": latest["status"],
                                    "outcome": latest.get("outcome"),
                                },
                            })
                        break
                    await websocket.send_json({
                        "schema_version": "2.0",
                        "run_id": run_id,
                        "seq": last_seq,
                        "event_type": "HEARTBEAT",
                        "payload": {"status": latest["status"]},
                    })
        finally:
            subs = self._subscribers.get(run_id)
            if subs:
                subs.discard(queue)
                if not subs:
                    self._subscribers.pop(run_id, None)
