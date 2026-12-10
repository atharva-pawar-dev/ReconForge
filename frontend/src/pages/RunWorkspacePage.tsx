import React, { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Download,
  FileSpreadsheet,
  GitCompare,
  Radio,
  Square,
  WifiOff,
} from "lucide-react";
import { apiClient } from "../api/client";
import type { PairSummary, RunArtifact } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { VirtualizedDiffGrid } from "../components/VirtualizedDiffGrid";
import { useRunTelemetry } from "../hooks/useRunTelemetry";
import { formatBytes } from "../utils/validation";

interface RunWorkspacePageProps {
  activeRunId: string | null;
}

type DetailTab = "diffs" | "diagnostics" | "totals" | "schema_artifacts";

export const RunWorkspacePage: React.FC<RunWorkspacePageProps> = ({ activeRunId }) => {
  const { run, latestEvent, wsConnected, reconnecting, loading, error, refreshRun } =
    useRunTelemetry(activeRunId);

  const [selectedPairIndex, setSelectedPairIndex] = useState<number>(1);
  const [detailTab, setDetailTab] = useState<DetailTab>("diffs");
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    setSelectedPairIndex(1);
    setDetailTab("diffs");
  }, [activeRunId]);

  if (!activeRunId) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-10 text-center dark:border-slate-800 dark:bg-slate-900">
        <p className="text-sm font-semibold text-slate-800 dark:text-slate-200">
          No Active Validation Run Selected
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Start a validation run from <strong>New Validation</strong>, click{" "}
          <strong>Generate &amp; Load 8-Feed Demo</strong> in the top bar, or open any persisted run from{" "}
          <strong>UAT History &amp; Trends</strong>.
        </p>
      </div>
    );
  }

  if (loading && !run) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-10 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900">
        Loading durable run state ({activeRunId})...
      </div>
    );
  }

  if (error && !run) {
    return (
      <div className="rounded-lg border border-rose-300 bg-rose-50 p-6 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
        {error}
      </div>
    );
  }

  if (!run) return null;

  const isTerminal = ["SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"].includes(run.status);
  const pct = isTerminal ? 100 : latestEvent?.payload?.percent ?? (run.status === "RUNNING" ? 15 : 0);
  const currentPhase = isTerminal
    ? run.outcome ?? run.status
    : latestEvent?.payload?.phase ?? run.status;

  const pairs: PairSummary[] = run.pairs ?? [];
  const selectedPair: PairSummary | undefined =
    pairs.find((p) => p.index === selectedPairIndex) ?? pairs[0];

  const artifacts: RunArtifact[] = run.artifacts ?? [];
  const batchArtifacts = artifacts.filter((a) => a.pair_index === null);
  const pairArtifacts = selectedPair
    ? artifacts.filter((a) => a.pair_index === selectedPair.index)
    : [];

  const handleCancel = async () => {
    setCancelling(true);
    try {
      await apiClient.cancelRun(run.run_id);
      await refreshRun();
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="space-y-4" data-testid="run-workspace-page">
      {/* Run Header & Live WebSocket Telemetry Strip */}
      <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">{run.name}</h2>
              <StatusBadge status={run.outcome ?? run.status} />
              <code className="text-[11px] text-slate-500">{run.run_id}</code>
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              Mode: <strong>{run.mode.toUpperCase()}</strong> &bull; Engine v{run.engine_version} &bull; Config Hash:{" "}
              <code>{run.config_fingerprint.slice(0, 12)}</code>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {!isTerminal && (
              <span className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-mono dark:border-slate-700 dark:bg-slate-800">
                {wsConnected ? (
                  <>
                    <Radio className="h-3 w-3 text-emerald-500 animate-pulse" /> WS LIVE
                  </>
                ) : reconnecting ? (
                  <>
                    <WifiOff className="h-3 w-3 text-amber-500" /> RECONNECTING (REST FALLBACK)
                  </>
                ) : (
                  <span>POLLING</span>
                )}
              </span>
            )}

            {batchArtifacts.map((art) => (
              <a
                key={art.artifact_id}
                href={art.download_url}
                download={art.file_name}
                data-testid={`download-${art.kind}`}
                className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              >
                <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
                {art.kind === "master_excel" ? "Master Batch Excel" : art.file_name}
              </a>
            ))}

            {!isTerminal && (
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void handleCancel()}
                className="inline-flex items-center gap-1 rounded border border-rose-300 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
              >
                <Square className="h-3 w-3" /> Cancel Run
              </button>
            )}
          </div>
        </div>

        {/* Progress Timeline */}
        <div>
          <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-400 mb-1">
            <span>
              Phase: <strong data-testid="run-phase-label">{currentPhase}</strong>
              {latestEvent?.payload?.note ? ` — ${latestEvent.payload.note}` : ""}
            </span>
            <span className="font-mono tabular-nums">
              {pct.toFixed(0)}% &bull;{" "}
              {(latestEvent?.payload?.elapsed_seconds ?? run.elapsed_seconds).toFixed(2)}s
              {latestEvent?.payload?.rows_per_sec
                ? ` • ${Math.round(latestEvent.payload.rows_per_sec).toLocaleString()} rows/s`
                : ""}
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
            <div
              className={`h-full transition-all duration-300 ${
                run.status === "FAILED" || run.outcome === "ERROR"
                  ? "bg-rose-600"
                  : run.outcome === "FAIL"
                  ? "bg-amber-500"
                  : "bg-sky-600"
              }`}
              style={{ width: `${Math.min(100, Math.max(3, pct))}%` }}
            />
          </div>
        </div>

        {run.error_message && (
          <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
            <strong>Diagnostic:</strong> {run.error_message}
          </div>
        )}
      </div>

      {/* Batch Feed Scorecard (when >1 pair or batch run) */}
      {pairs.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Feed Scorecard ({pairs.length} Feed{pairs.length > 1 ? "s" : ""} &bull; Click a feed to inspect)
            </h3>
            {run.unpaired_count > 0 && (
              <span className="inline-flex items-center gap-1 text-xs text-amber-700 dark:text-amber-400">
                <AlertTriangle className="h-3.5 w-3.5" />
                {run.unpaired_count} Unpaired Orphan File(s)
              </span>
            )}
          </div>
          <div className="overflow-x-auto rounded border border-slate-200 dark:border-slate-800">
            <table className="w-full text-left text-xs" data-testid="batch-scorecard-table">
              <thead className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                <tr>
                  <th className="px-2.5 py-1.5">#</th>
                  <th className="px-2.5 py-1.5">Feed</th>
                  <th className="px-2.5 py-1.5">Status</th>
                  <th className="px-2.5 py-1.5">Primary Key(s)</th>
                  <th className="px-2.5 py-1.5 text-right">Rows (Src / Tgt)</th>
                  <th className="px-2.5 py-1.5 text-right">Record Match %</th>
                  <th className="px-2.5 py-1.5 text-right">Discrepancies</th>
                  <th className="px-2.5 py-1.5">Top Drift Pattern</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {pairs.map((p) => {
                  const isSel = selectedPair?.index === p.index;
                  const topDiag = p.diagnostics?.[0];
                  return (
                    <tr
                      key={p.index}
                      data-testid={`scorecard-feed-${p.feed_name}`}
                      onClick={() => setSelectedPairIndex(p.index)}
                      className={`cursor-pointer transition ${
                        isSel
                          ? "bg-sky-50/90 dark:bg-sky-950/40"
                          : "hover:bg-slate-50 dark:hover:bg-slate-800/40"
                      }`}
                    >
                      <td className="px-2.5 py-2 font-mono">{p.index}</td>
                      <td className="px-2.5 py-2 font-semibold text-slate-900 dark:text-slate-100">
                        {p.feed_name}
                      </td>
                      <td className="px-2.5 py-2">
                        <StatusBadge status={p.status} />
                      </td>
                      <td className="px-2.5 py-2 font-mono text-[11px]">{p.keys.join(", ") || "—"}</td>
                      <td className="px-2.5 py-2 text-right font-mono tabular-nums">
                        {p.source_rows.toLocaleString()} / {p.target_rows.toLocaleString()}
                      </td>
                      <td className="px-2.5 py-2 text-right font-mono font-semibold tabular-nums">
                        {p.overall_match_rate_pct.toFixed(2)}%
                      </td>
                      <td className="px-2.5 py-2 text-right font-mono tabular-nums">
                        {p.total_discrepancies.toLocaleString()}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-[11px] text-slate-600 dark:text-slate-300">
                        {topDiag
                          ? `${topDiag.column}: ${topDiag.classifier_id} (${topDiag.confidence_pct}%)`
                          : p.top_mismatched_cols || "Clean"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Selected Pair KPI Strip & Workspace Sub-Tabs */}
      {selectedPair && (
        <div className="space-y-4">
          {/* Explicit Denominator KPI Strip */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Unique-Key Match %</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums">
                {selectedPair.overall_match_rate_pct.toFixed(2)}%
              </div>
              <div className="text-[11px] text-slate-500 tabular-nums">
                {selectedPair.matched.toLocaleString()} / {selectedPair.unique_keys_evaluated.toLocaleString()} unique keys
              </div>
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Key Alignment %</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums">
                {selectedPair.key_match_rate_pct.toFixed(2)}%
              </div>
              <div className="text-[11px] text-slate-500 tabular-nums">
                {selectedPair.aligned_records.toLocaleString()} / max({selectedPair.source_rows.toLocaleString()},{" "}
                {selectedPair.target_rows.toLocaleString()})
              </div>
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Value Mismatches</div>
              <div className="mt-0.5 text-lg font-bold text-rose-600 dark:text-rose-400 tabular-nums">
                {selectedPair.value_mismatch.toLocaleString()}
              </div>
              <div className="text-[11px] text-slate-500">
                Across {Object.keys(selectedPair.column_mismatches ?? {}).length} failing col(s)
              </div>
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Orphans (Src / Tgt)</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums">
                {selectedPair.only_in_src.toLocaleString()} / {selectedPair.only_in_tgt.toLocaleString()}
              </div>
              <div className="text-[11px] text-slate-500">Unmatched active keys</div>
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Duplicates / Null PKs</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums">
                {(selectedPair.duplicates_src + selectedPair.duplicates_tgt).toLocaleString()} /{" "}
                {(selectedPair.invalid_keys_src + selectedPair.invalid_keys_tgt).toLocaleString()}
              </div>
              <div className="text-[11px] text-slate-500">Isolated dups / null keys</div>
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Drift / Ingest Repairs</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums">
                {selectedPair.schema_drift_count} /{" "}
                {selectedPair.repaired_rows_src +
                  selectedPair.repaired_rows_tgt +
                  selectedPair.quarantined_src +
                  selectedPair.quarantined_tgt}
              </div>
              <div className="text-[11px] text-slate-500">
                Quarantined: {selectedPair.quarantined_src + selectedPair.quarantined_tgt}
              </div>
            </div>
          </div>

          {/* Sub-navigation & Artifact Quick Downloads */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2 dark:border-slate-800">
            <div className="flex items-center gap-1.5">
              {(
                [
                  { id: "diffs", label: "Discrepancy Grid", icon: GitCompare },
                  {
                    id: "diagnostics",
                    label: `Drift Diagnostics (${selectedPair.diagnostics?.length ?? 0})`,
                    icon: Activity,
                  },
                  { id: "totals", label: "Control Totals", icon: BarChart3 },
                  {
                    id: "schema_artifacts",
                    label: `Schema & Exports (${pairArtifacts.length})`,
                    icon: Download,
                  },
                ] as const
              ).map((t) => {
                const Icon = t.icon;
                const active = detailTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    data-testid={`pair-tab-${t.id}`}
                    onClick={() => setDetailTab(t.id)}
                    className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-semibold transition ${
                      active
                        ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                        : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {t.label}
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {pairArtifacts
                .filter((a) =>
                  ["pair_excel", "audit_html", "full_diffs_parquet", "summary_json"].includes(a.kind)
                )
                .map((art) => (
                  <a
                    key={art.artifact_id}
                    href={art.download_url}
                    download={art.file_name}
                    data-testid={`pair-download-${art.kind}`}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
                  >
                    <Download className="h-3 w-3 text-sky-600" />
                    {art.kind === "pair_excel"
                      ? "5-Tab Excel"
                      : art.kind === "audit_html"
                      ? "Audit HTML"
                      : art.kind === "full_diffs_parquet"
                      ? "Parquet Diffs"
                      : "JSON Summary"}
                  </a>
                ))}
            </div>
          </div>

          {detailTab === "diffs" && (
            <VirtualizedDiffGrid
              runId={run.run_id}
              pairIndex={selectedPair.index}
              columnMismatches={selectedPair.column_mismatches ?? {}}
            />
          )}

          {detailTab === "diagnostics" && (
            <div className="space-y-3" data-testid="diagnostics-panel">
              {!selectedPair.diagnostics || selectedPair.diagnostics.length === 0 ? (
                <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900">
                  No column value drift detected for {selectedPair.feed_name}.
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {selectedPair.diagnostics.map((d, idx) => (
                    <div
                      key={`${d.column}-${d.classifier_id}-${idx}`}
                      className="rounded-lg border border-slate-200 bg-white p-4 space-y-2 dark:border-slate-800 dark:bg-slate-900"
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <code className="text-xs font-bold text-slate-900 dark:text-slate-100">
                            {d.column}
                          </code>
                          <span className="rounded bg-amber-100 px-2 py-0.5 font-mono text-[11px] font-bold text-amber-900 dark:bg-amber-950/70 dark:text-amber-300">
                            {d.classifier_id}
                          </span>
                        </div>
                        <span className="font-mono text-xs font-bold text-sky-700 dark:text-sky-400 tabular-nums">
                          {d.confidence_pct.toFixed(1)}% confidence
                        </span>
                      </div>
                      <p className="text-xs font-medium text-slate-800 dark:text-slate-200">
                        {d.evidence_summary}
                      </p>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">{d.explanation}</p>
                      <div className="rounded bg-slate-50 px-2.5 py-1.5 font-mono text-[11px] text-slate-700 dark:bg-slate-950 dark:text-slate-300">
                        Example: {d.example_transform} ({d.matched_pattern_count.toLocaleString()} /{" "}
                        {d.sample_count.toLocaleString()} sampled mismatches)
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {detailTab === "totals" && (
            <div
              className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
              data-testid="control-totals-panel"
            >
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  <tr>
                    <th className="px-3 py-2">Column</th>
                    <th className="px-3 py-2 text-right">Nulls (Src / Tgt)</th>
                    <th className="px-3 py-2 text-right">Distinct (Src / Tgt)</th>
                    <th className="px-3 py-2 text-right">Source Sum</th>
                    <th className="px-3 py-2 text-right">Target Sum</th>
                    <th className="px-3 py-2 text-right">Variance (Tgt - Src)</th>
                    <th className="px-3 py-2 text-right">Min .. Max (Src)</th>
                    <th className="px-3 py-2 text-right">Min .. Max (Tgt)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {(selectedPair.aggregates ?? []).map((a) => {
                    const hasVar = Boolean(a.sum_diff && a.sum_diff !== "0" && a.sum_diff !== "0.0");
                    return (
                      <tr key={a.column}>
                        <td className="px-3 py-2 font-mono font-semibold">{a.column}</td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums">
                          {a.src_nulls.toLocaleString()} / {a.tgt_nulls.toLocaleString()}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums">
                          {a.src_distinct.toLocaleString()} / {a.tgt_distinct.toLocaleString()}
                          {a.distinct_is_approximate ? " (approx)" : ""}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums">{a.src_sum ?? "—"}</td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums">{a.tgt_sum ?? "—"}</td>
                        <td
                          className={`px-3 py-2 text-right font-mono tabular-nums ${
                            hasVar
                              ? "font-bold text-rose-700 bg-rose-50/70 dark:text-rose-300 dark:bg-rose-950/40"
                              : "text-emerald-700 dark:text-emerald-400"
                          }`}
                        >
                          {a.sum_diff ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-[11px] tabular-nums">
                          {a.src_min ?? "—"} .. {a.src_max ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-[11px] tabular-nums">
                          {a.tgt_min ?? "—"} .. {a.tgt_max ?? "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {detailTab === "schema_artifacts" && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2 dark:border-slate-800 dark:bg-slate-900">
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  Schema Drift &amp; Cryptographic Hashes
                </h4>
                <div className="text-xs space-y-1.5">
                  <div>
                    <strong>Source SHA-256:</strong>{" "}
                    <code className="text-[11px] break-all">{selectedPair.source_sha256 || "—"}</code>
                  </div>
                  <div>
                    <strong>Target SHA-256:</strong>{" "}
                    <code className="text-[11px] break-all">{selectedPair.target_sha256 || "—"}</code>
                  </div>
                  <div>
                    <strong>Only in Source ({selectedPair.schema_drift?.only_in_source?.length ?? 0}):</strong>{" "}
                    <code>{selectedPair.schema_drift?.only_in_source?.join(", ") || "None"}</code>
                  </div>
                  <div>
                    <strong>Only in Target ({selectedPair.schema_drift?.only_in_target?.length ?? 0}):</strong>{" "}
                    <code>{selectedPair.schema_drift?.only_in_target?.join(", ") || "None"}</code>
                  </div>
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2 dark:border-slate-800 dark:bg-slate-900">
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  Downloadable Sign-Off Artifacts ({pairArtifacts.length})
                </h4>
                <div className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
                  {pairArtifacts.map((art) => (
                    <div key={art.artifact_id} className="flex items-center justify-between py-2">
                      <div>
                        <div className="font-mono font-medium">{art.file_name}</div>
                        <div className="text-[11px] text-slate-500">
                          {art.kind} &bull; {formatBytes(art.size_bytes)}
                        </div>
                      </div>
                      <a
                        href={art.download_url}
                        download={art.file_name}
                        className="inline-flex items-center gap-1 rounded bg-sky-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-sky-500"
                      >
                        <Download className="h-3.5 w-3.5" /> Download
                      </a>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
