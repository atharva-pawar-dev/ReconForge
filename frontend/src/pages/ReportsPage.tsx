import React, { useEffect, useState } from "react";
import { Download, ExternalLink, FileSpreadsheet, Loader2, RefreshCw } from "lucide-react";
import { apiClient } from "../api/client";
import type { RunArtifact, RunRecord } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { formatBytes } from "../utils/validation";

interface ReportsPageProps {
  runs: RunRecord[];
  onRefreshRuns: () => Promise<void>;
  onOpenRun: (runId: string) => void;
}

export const ReportsPage: React.FC<ReportsPageProps> = ({ runs, onRefreshRuns, onOpenRun }) => {
  const [selectedRunId, setSelectedRunId] = useState<string>(() => runs[0]?.run_id ?? "");
  const [artifacts, setArtifacts] = useState<RunArtifact[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedRunId && runs.length > 0) {
      setSelectedRunId(runs[0].run_id);
    }
  }, [runs, selectedRunId]);

  useEffect(() => {
    if (!selectedRunId) {
      setArtifacts([]);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    void apiClient
      .getRun(selectedRunId)
      .then((rec) => {
        if (active) setArtifacts(rec.artifacts ?? []);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load run artifacts.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedRunId]);

  const selectedRun = runs.find((r) => r.run_id === selectedRunId);

  return (
    <div className="space-y-4" data-testid="reports-page">
      <div className="rf-ceramic flex flex-wrap items-center justify-between gap-3 rounded-2xl p-4">
        <div>
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
            Reconciliation Reports &amp; Sign-Off Exports
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Browse generated Excel workbooks, HTML Audit Certificates, full Parquet diff exports, and JSON summaries
            from persisted runs.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void onRefreshRuns()}
          className="inline-flex items-center gap-1.5 rounded border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh Runs
        </button>
      </div>

      {runs.length === 0 ? (
        <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900">
          Complete a validation run first to view and download reconciliation artifacts.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          {/* Left Run Selector */}
          <div className="rf-ceramic rounded-[20px] p-4 space-y-2">
            <div className="px-1 text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Select Validation Run ({runs.length})
            </div>
            <div className="max-h-[460px] divide-y divide-[var(--rf-border)] overflow-y-auto">
              {runs.map((r) => {
                const active = r.run_id === selectedRunId;
                return (
                  <button
                    key={r.run_id}
                    type="button"
                    onClick={() => setSelectedRunId(r.run_id)}
                    className={`w-full rounded-xl px-2.5 py-2.5 text-left text-xs transition ${
                      active
                        ? "bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-100"
                        : "hover:bg-[var(--rf-surface-muted)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-semibold text-slate-900 dark:text-slate-100">{r.name}</span>
                      <StatusBadge status={r.outcome ?? r.status} />
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500 font-mono">
                      <span>{r.mode.toUpperCase()}</span>
                      <span>{r.overall_match_rate_pct.toFixed(1)}% match</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right Artifacts List */}
          <div className="lg:col-span-2 rf-ceramic rounded-[20px] p-4 space-y-3">
            {selectedRun && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--rf-border)] pb-3">
                <div>
                  <h3 className="text-sm font-bold text-[var(--rf-text)]">{selectedRun.name}</h3>
                  <code className="text-[11px] text-[var(--rf-text-muted)]">{selectedRun.run_id}</code>
                </div>
                <button
                  type="button"
                  onClick={() => onOpenRun(selectedRun.run_id)}
                  className="inline-flex items-center gap-1 rounded-full border border-[#1B7A43] px-3 py-1 text-xs font-semibold text-[#1B7A43] hover:bg-[var(--rf-mint-surface)] dark:text-emerald-300"
                >
                  Open in Excel Preview
                  <ExternalLink className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {error && (
              <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
                {error}
              </div>
            )}

            {loading ? (
              <div className="flex items-center justify-center gap-2 py-10 text-xs text-slate-500">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading artifact inventory...
              </div>
            ) : artifacts.length === 0 ? (
              <div className="py-10 text-center text-xs text-slate-500">
                No downloadable artifacts registered for this run.
              </div>
            ) : (
              <div className="divide-y divide-slate-100 rounded border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
                {artifacts.map((art) => (
                  <div key={art.artifact_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-xs">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <FileSpreadsheet className="h-4 w-4 shrink-0 text-[#1B7A43] dark:text-emerald-400" />
                      <div className="min-w-0">
                        <div className="truncate font-mono font-semibold text-slate-900 dark:text-slate-100">
                          {art.file_name}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {art.feed_name ? `${art.feed_name} • ` : "Batch • "}
                          {art.kind} &bull; {formatBytes(art.size_bytes)}
                        </div>
                      </div>
                    </div>
                    <a
                      href={art.download_url}
                      download={art.file_name}
                      className="rf-btn-primary inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-xs font-semibold"
                    >
                      <Download className="h-3.5 w-3.5" /> Download
                    </a>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
