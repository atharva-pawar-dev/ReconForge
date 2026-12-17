import React, { useCallback, useEffect, useState } from "react";
import { ArrowUpRight, GitCompare, RefreshCw, RotateCcw, TrendingUp } from "lucide-react";
import { apiClient } from "../api/client";
import type { RunComparisonResponse, RunRecord } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";

interface HistoryTrendsPageProps {
  onOpenRun: (runId: string) => void;
  onRedoRun?: (runId: string) => void;
  refreshToken?: number;
  initialFilter?: { outcome?: string; status?: string; token?: number } | null;
}

export const HistoryTrendsPage: React.FC<HistoryTrendsPageProps> = ({
  onOpenRun,
  onRedoRun,
  refreshToken = 0,
  initialFilter = null,
}) => {
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [outcomeFilter, setOutcomeFilter] = useState(() => initialFilter?.outcome ?? "");
  const [statusFilter, setStatusFilter] = useState(() => initialFilter?.status ?? "");
  const [modeFilter, setModeFilter] = useState("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);

  const [baselineId, setBaselineId] = useState("");
  const [candidateId, setCandidateId] = useState("");
  const [comparison, setComparison] = useState<RunComparisonResponse | null>(null);
  const [comparing, setComparing] = useState(false);
  const [cmpError, setCmpError] = useState<string | null>(null);

  useEffect(() => {
    if (!initialFilter) return;
    setOutcomeFilter(initialFilter.outcome ?? "");
    setStatusFilter(initialFilter.status ?? "");
  }, [initialFilter]);

  useEffect(() => {
    if (!refreshToken) return;
    void loadRuns();
  }, [refreshToken]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadRuns = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiClient.listRuns({
        limit: 100,
        outcome: outcomeFilter || undefined,
        status: statusFilter || undefined,
        search: search.trim() || undefined,
      });
      setRuns(res.items);
      setTotal(res.total);
      if (res.items.length >= 2 && !baselineId && !candidateId) {
        setCandidateId(res.items[0].run_id);
        setBaselineId(res.items[1].run_id);
      }
    } finally {
      setLoading(false);
    }
  }, [outcomeFilter, statusFilter, search, baselineId, candidateId]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const handleCompare = async () => {
    if (!baselineId || !candidateId) return;
    setComparing(true);
    setCmpError(null);
    try {
      const res = await apiClient.compareRuns(baselineId, candidateId);
      setComparison(res);
    } catch (err: any) {
      setCmpError(err?.message ?? "Failed to compare runs.");
    } finally {
      setComparing(false);
    }
  };

  // Chronological finished runs for SVG Match-Rate Trend Chart
  const trendPoints = [...runs]
    .filter((r) => r.status === "SUCCEEDED")
    .reverse()
    .slice(-20);

  return (
    <div className="space-y-5" data-testid="history-trends-page">
      {/* Persisted Match-Rate Trend Chart */}
      <div className="rf-ceramic rounded-2xl p-4 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-[#1B7A43] dark:text-emerald-400" />
            <h2 className="text-sm font-bold">UAT Unique-Key Match-Rate Trend</h2>
          </div>
          <span className="text-[11px] font-mono text-slate-500">
            Metric: matched_records / unique_keys_evaluated &times; 100%
          </span>
        </div>

        {trendPoints.length === 0 ? (
          <div className="py-6 text-center text-xs text-slate-500">
            Complete at least one validation run to plot UAT match-rate progression.
          </div>
        ) : (
          <div className="overflow-x-auto pt-2" data-testid="match-rate-trend-chart">
            <svg viewBox="0 0 720 170" className="h-40 w-full min-w-[480px]">
              {/* Horizontal reference lines (0%, 50%, 100%) */}
              {[0, 50, 100].map((pctVal) => {
                const y = 135 - (pctVal / 100) * 110;
                return (
                  <g key={pctVal}>
                    <line
                      x1={46}
                      x2={700}
                      y1={y}
                      y2={y}
                      stroke="currentColor"
                      className="text-slate-200 dark:text-slate-800"
                      strokeDasharray="3 3"
                    />
                    <text
                      x={38}
                      y={y + 4}
                      textAnchor="end"
                      className="fill-slate-400 text-[10px] font-mono"
                    >
                      {pctVal}%
                    </text>
                  </g>
                );
              })}

              {trendPoints.length > 1 && (
                <polyline
                  fill="none"
                  stroke="#1B7A43"
                  strokeWidth="2.4"
                  points={trendPoints
                    .map((pt, idx) => {
                      const x = 65 + (idx / Math.max(trendPoints.length - 1, 1)) * 610;
                      const y = 135 - (Math.min(100, Math.max(0, pt.overall_match_rate_pct)) / 100) * 110;
                      return `${x},${y}`;
                    })
                    .join(" ")}
                />
              )}

              {trendPoints.map((pt, idx) => {
                const x =
                  trendPoints.length === 1
                    ? 370
                    : 65 + (idx / Math.max(trendPoints.length - 1, 1)) * 610;
                const y = 135 - (Math.min(100, Math.max(0, pt.overall_match_rate_pct)) / 100) * 110;
                return (
                  <g
                    key={pt.run_id}
                    className="cursor-pointer"
                    onClick={() => onOpenRun(pt.run_id)}
                  >
                    <circle
                      cx={x}
                      cy={y}
                      r={5}
                      className={pt.outcome === "PASS" ? "fill-[#1B7A43] dark:fill-emerald-400" : "fill-[#14532D] dark:fill-emerald-600"}
                    />
                    <text
                      x={x}
                      y={y - 9}
                      textAnchor="middle"
                      className="fill-slate-700 dark:fill-slate-200 text-[10px] font-mono font-semibold"
                    >
                      {pt.overall_match_rate_pct.toFixed(1)}%
                    </text>
                    <text
                      x={x}
                      y={154}
                      textAnchor="middle"
                      className="fill-slate-400 text-[9px] font-mono"
                    >
                      #{idx + 1}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        )}
      </div>

      {/* Run-vs-Run Aligned Key Discrepancy Comparison */}
      <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <GitCompare className="h-4 w-4 text-amber-600" />
          <h3 className="text-sm font-bold">
            Resolved vs. Remaining Discrepancy Comparison (Aligned Keys &amp; Comparable Columns)
          </h3>
        </div>
        <div className="flex flex-wrap items-end gap-2.5 text-xs">
          <div className="flex-1 min-w-[220px]">
            <label className="block font-semibold text-slate-600 dark:text-slate-400">Baseline Run (Cycle A)</label>
            <select
              aria-label="Baseline run"
              value={baselineId}
              onChange={(e) => setBaselineId(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="">Select baseline run...</option>
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.name} ({r.overall_match_rate_pct.toFixed(2)}% • {r.run_id})
                </option>
              ))}
            </select>
          </div>

          <div className="flex-1 min-w-[220px]">
            <label className="block font-semibold text-slate-600 dark:text-slate-400">Candidate Run (Cycle B)</label>
            <select
              aria-label="Candidate run"
              value={candidateId}
              onChange={(e) => setCandidateId(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="">Select candidate run...</option>
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.name} ({r.overall_match_rate_pct.toFixed(2)}% • {r.run_id})
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            disabled={!baselineId || !candidateId || comparing}
            onClick={() => void handleCompare()}
            className="rf-btn-primary rounded-full px-4 py-1.5 text-xs font-semibold disabled:opacity-50"
          >
            {comparing ? "Comparing Key Sets..." : "Compare Runs"}
          </button>
        </div>

        {cmpError && (
          <div className="rounded border border-rose-300 bg-rose-50 p-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
            {cmpError}
          </div>
        )}

        {comparison && (
          <div className="space-y-3 pt-1">
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs">
              <div className="rounded border border-emerald-200 bg-emerald-50/70 p-2.5 dark:border-emerald-900 dark:bg-emerald-950/40">
                <div className="text-[10px] uppercase font-semibold text-emerald-700 dark:text-emerald-300">
                  Resolved Discrepancy Keys
                </div>
                <div className="text-lg font-bold font-mono tabular-nums text-emerald-800 dark:text-emerald-200">
                  {comparison.totals.resolved_keys.toLocaleString()}
                </div>
              </div>
              <div className="rounded border border-amber-200 bg-amber-50/70 p-2.5 dark:border-amber-900 dark:bg-amber-950/40">
                <div className="text-[10px] uppercase font-semibold text-amber-800 dark:text-amber-300">
                  Remaining Discrepancy Keys
                </div>
                <div className="text-lg font-bold font-mono tabular-nums">
                  {comparison.totals.remaining_keys.toLocaleString()}
                </div>
              </div>
              <div className="rounded border border-rose-200 bg-rose-50/70 p-2.5 dark:border-rose-900 dark:bg-rose-950/40">
                <div className="text-[10px] uppercase font-semibold text-rose-800 dark:text-rose-300">
                  Newly Regressed Keys
                </div>
                <div className="text-lg font-bold font-mono tabular-nums text-rose-700 dark:text-rose-300">
                  {comparison.totals.regressed_keys.toLocaleString()}
                </div>
              </div>
              <div className="rounded border border-slate-200 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-950">
                <div className="text-[10px] uppercase font-semibold text-slate-500">Match-Rate Delta</div>
                <div className="text-lg font-bold font-mono tabular-nums">
                  {comparison.totals.match_rate_delta_pct >= 0 ? "+" : ""}
                  {comparison.totals.match_rate_delta_pct.toFixed(2)}%
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Persisted Run History Table */}
      <div className="rf-ceramic rounded-[20px] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold">Persisted Run History ({total})</h3>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <input
              type="text"
              placeholder="Search run name or ID..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1 text-[var(--rf-text)]"
            />
            <select
              aria-label="Filter history by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2 py-1 text-[var(--rf-text)]"
            >
              <option value="">All States</option>
              <option value="RUNNING">RUNNING</option>
              <option value="QUEUED">QUEUED</option>
              <option value="SUCCEEDED">SUCCEEDED</option>
              <option value="FAILED">FAILED</option>
              <option value="INTERRUPTED">INTERRUPTED</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
            <select
              aria-label="Filter history by mode"
              value={modeFilter}
              onChange={(e) => setModeFilter(e.target.value)}
              className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2 py-1 text-[var(--rf-text)]"
            >
              <option value="">All Modes</option>
              <option value="single">SINGLE</option>
              <option value="folder">FOLDER</option>
              <option value="manifest">MANIFEST</option>
              <option value="shards">SHARDS</option>
            </select>
            <select
              aria-label="Filter history by outcome"
              value={outcomeFilter}
              onChange={(e) => setOutcomeFilter(e.target.value)}
              className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2 py-1 text-[var(--rf-text)]"
            >
              <option value="">All Outcomes</option>
              <option value="PASS">PASS</option>
              <option value="FAIL">FAIL</option>
              <option value="ERROR">ERROR</option>
              <option value="INTERRUPTED">INTERRUPTED</option>
            </select>
            <button
              type="button"
              onClick={() => void loadRuns()}
              className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border-strong)] px-3 py-1 hover:bg-[var(--rf-pill)]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
          </div>
        </div>

        <div className="overflow-x-auto rounded-2xl border border-[var(--rf-border)]">
          <table className="w-full text-left text-xs" data-testid="history-runs-table">
            <thead className="bg-[var(--rf-surface-muted)] text-[var(--rf-text-secondary)]">
              <tr>
                <th className="px-3 py-2">Run Label / ID</th>
                <th className="px-3 py-2">Mode</th>
                <th className="px-3 py-2">Outcome</th>
                <th className="px-3 py-2 text-right">Pairs (Pass / Fail)</th>
                <th className="px-3 py-2 text-right">Unique-Key Match %</th>
                <th className="px-3 py-2 text-right">Discrepancies</th>
                <th className="px-3 py-2 text-right">Elapsed</th>
                <th className="px-3 py-2 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--rf-border)]">
              {runs.filter((r) => !modeFilter || r.mode === modeFilter).length === 0 ? (
                <tr>
                  <td colSpan={8} className="p-6 text-center text-[var(--rf-text-muted)]">
                    No persisted runs match current filters.
                  </td>
                </tr>
              ) : (
                runs
                  .filter((r) => !modeFilter || r.mode === modeFilter)
                  .map((r) => (
                  <tr key={r.run_id} className="hover:bg-[var(--rf-surface-muted)]/60">
                    <td className="px-3 py-2">
                      <div className="font-semibold">{r.name}</div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <code className="text-[10px] text-[var(--rf-text-muted)]">{r.run_id}</code>
                        {r.rerun_of_run_id && (
                          <span className="rounded bg-[var(--rf-mint-surface)] px-1.5 py-0.5 text-[9px] font-mono font-semibold text-[#14532D] dark:text-emerald-300">
                            Rerun of {r.rerun_of_run_id}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2 uppercase font-mono text-[11px]">{r.mode}</td>
                    <td className="px-3 py-2">
                      <StatusBadge status={r.outcome ?? r.status} />
                    </td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">
                      {r.passed_pairs} / {r.failed_pairs} (of {r.total_pairs})
                    </td>
                    <td className="px-3 py-2 text-right font-mono font-bold tabular-nums">
                      {r.overall_match_rate_pct.toFixed(2)}%
                    </td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">
                      {r.total_discrepancies.toLocaleString()}
                    </td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">
                      {r.elapsed_seconds.toFixed(2)}s
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="inline-flex items-center justify-end gap-1.5">
                        {onRedoRun && ["SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"].includes(r.status) && (
                          <button
                            type="button"
                            data-testid={`history-redo-${r.run_id}`}
                            onClick={() => onRedoRun(r.run_id)}
                            className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border-strong)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--rf-text)] hover:border-[#1B7A43] hover:text-[#1B7A43]"
                          >
                            <RotateCcw className="h-3 w-3" /> Redo
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => onOpenRun(r.run_id)}
                          className="inline-flex items-center gap-1 rounded-full border border-[#1B7A43] px-2.5 py-0.5 text-[11px] font-semibold text-[#1B7A43] hover:bg-[var(--rf-mint-surface)] dark:text-emerald-300"
                        >
                          Open <ArrowUpRight className="h-3 w-3" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
