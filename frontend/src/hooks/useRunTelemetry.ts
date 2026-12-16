import { useCallback, useEffect, useRef, useState } from "react";
import { apiClient, buildRunWebSocketUrl } from "../api/client";
import type { RunRecord, WsRunEvent } from "../api/types";

const TERMINAL = new Set(["SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"]);

export interface TelemetryState {
  run: RunRecord | null;
  events: WsRunEvent[];
  latestEvent: WsRunEvent | null;
  wsConnected: boolean;
  reconnecting: boolean;
  loading: boolean;
  error: string | null;
  refreshRun: () => Promise<void>;
}

export function useRunTelemetry(runId: string | null): TelemetryState {
  const [run, setRun] = useState<RunRecord | null>(null);
  const [events, setEvents] = useState<WsRunEvent[]>([]);
  const [wsConnected, setWsConnected] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const lastSeqRef = useRef<number>(0);
  const activeRunIdRef = useRef<string | null>(null);

  const refreshRun = useCallback(async () => {
    if (!runId) return;
    try {
      const rec = await apiClient.getRun(runId);
      if (activeRunIdRef.current === runId) {
        setRun(rec);
        setError(null);
      }
    } catch (err: any) {
      if (activeRunIdRef.current === runId) {
        setError(err?.message ?? "Failed to load run details.");
      }
    }
  }, [runId]);

  useEffect(() => {
    activeRunIdRef.current = runId;
    setRun(null);
    setEvents([]);
    lastSeqRef.current = 0;
    setWsConnected(false);
    setReconnecting(false);
    setError(null);

    if (!runId) {
      setRun(null);
      return;
    }

    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let pollTimer: number | undefined;

    setLoading(true);
    apiClient
      .getRun(runId)
      .then((rec) => {
        if (cancelled) return;
        setRun(rec);
        setLoading(false);
        if (!TERMINAL.has(rec.status)) {
          connectWs();
        }
      })
      .catch((err: any) => {
        if (cancelled) return;
        setError(err?.message ?? "Failed to fetch run.");
        setLoading(false);
      });

    function connectWs() {
      if (cancelled || !runId) return;
      try {
        ws = new WebSocket(buildRunWebSocketUrl(runId, lastSeqRef.current));
      } catch {
        scheduleFallbackPoll();
        return;
      }

      ws.onopen = () => {
        if (cancelled) return;
        setWsConnected(true);
        setReconnecting(false);
      };

      ws.onmessage = (ev) => {
        if (cancelled) return;
        try {
          const msg = JSON.parse(ev.data) as WsRunEvent;
          if (typeof msg.seq === "number" && msg.seq > lastSeqRef.current) {
            lastSeqRef.current = msg.seq;
          }
          if (msg.event_type !== "HEARTBEAT") {
            setEvents((prev) => [...prev.slice(-199), msg]);
          }
          const st = msg.payload?.status;
          if (st && TERMINAL.has(st)) {
            void refreshRun();
          }
        } catch {
          // Ignore malformed frame
        }
      };

      ws.onclose = () => {
        if (cancelled) return;
        setWsConnected(false);
        // Check REST status immediately; reconnect WS if still active
        apiClient
          .getRun(runId)
          .then((rec) => {
            if (cancelled) return;
            setRun(rec);
            if (!TERMINAL.has(rec.status)) {
              setReconnecting(true);
              reconnectTimer = window.setTimeout(connectWs, 1500);
            }
          })
          .catch(() => {
            scheduleFallbackPoll();
          });
      };

      ws.onerror = () => {
        ws?.close();
      };
    }

    function scheduleFallbackPoll() {
      if (cancelled || !runId) return;
      setReconnecting(true);
      pollTimer = window.setTimeout(async () => {
        if (cancelled) return;
        try {
          const rec = await apiClient.getRun(runId);
          setRun(rec);
          if (!TERMINAL.has(rec.status)) {
            connectWs();
          } else {
            setReconnecting(false);
          }
        } catch {
          scheduleFallbackPoll();
        }
      }, 2000);
    }

    return () => {
      cancelled = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (pollTimer) window.clearTimeout(pollTimer);
      if (ws && ws.readyState <= WebSocket.OPEN) {
        ws.close();
      }
    };
  }, [runId, refreshRun]);

  return {
    run,
    events,
    latestEvent: events.length > 0 ? events[events.length - 1] : null,
    wsConnected,
    reconnecting,
    loading,
    error,
    refreshRun,
  };
}
