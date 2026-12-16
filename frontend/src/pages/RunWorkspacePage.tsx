import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  ChevronDown,
  Clock,
  Database,
  Download,
  ExternalLink,
  FileSpreadsheet,
  FolderOpen,
  Layers,
  Radio,
  RotateCcw,
  ShieldCheck,
  Sliders,
  Square,
  WifiOff,
} from "lucide-react";
import { apiClient } from "../api/client";
import type { PairSummary, RunArtifact, RunInputManifestFile, RunRecord } from "../api/types";
import { GlidingSegmented } from "../components/GlidingSegmented";
import { PairExcelPreview } from "../components/PairExcelPreview";
import { StatusBadge } from "../components/StatusBadge";
import { useRunTelemetry } from "../hooks/useRunTelemetry";
import { formatBytes } from "../utils/validation";

interface RunWorkspacePageProps {
  activeRunId: string | null;
  recentRuns: RunRecord[];
  onSelectRun: (runId: string) => void;
  onStartNewValidation: () => void;
  onRedoRun?: (runId: string) => void;
  refreshToken?: number;
  onConfigureRules?: () => void;
}

type DetailTab = "excel" | "diagnostics" | "totals" | "schema_artifacts";
type DiagSeverity = "critical" | "warning" | "pass";
type DiagFilter = "all" | DiagSeverity;

interface DiagnosticFinding {
  id: string;
  sev: DiagSeverity;
  tag: string;
  title: string;
  summary: string;
  detail: string;
  classifierId?: string;
  confidencePct?: number;
  isInsufficientEvidence?: boolean;
  column?: string;
  diffStatusFilter?: string;
  evidence?: string;
  proposedActionLabel?: string;
  proposedActionNote?: string;
}

function formatTs(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function formatRunLifecycleLabel(status: string, outcome: string | null): string {
  if (status === "QUEUED") return "Queued";
  if (status === "RUNNING") return "Running";
  if (status === "CANCEL_REQUESTED") return "Cancelling";
  if (status === "CANCELLED") return "Cancelled";
  if (status === "INTERRUPTED") return "Interrupted";
  if (status === "FAILED" || outcome === "ERROR") return "Failed (Error)";
  if (status === "SUCCEEDED") {
    if (outcome === "PASS") return "Succeeded (Pass)";
    if (outcome === "FAIL") return "Succeeded (Discrepancies Found)";
    return "Succeeded";
  }
  return outcome || status;
}

function buildPairFindings(pair: PairSummary): DiagnosticFinding[] {
  const items: DiagnosticFinding[] = [];

  for (let i = 0; i < (pair.diagnostics ?? []).length; i++) {
    const d = pair.diagnostics[i];
    const colCount = pair.column_mismatches?.[d.column] ?? d.matched_pattern_count;
    const isInsufficient = d.classifier_id === "INSUFFICIENT_EVIDENCE";
    const isCritical = !isInsufficient && (!d.is_advisory || colCount >= 25 || d.confidence_pct >= 85);

    items.push({
      id: `drift-${d.classifier_id}-${d.column}-${i}`,
      sev: isInsufficient ? "warning" : isCritical ? "critical" : "warning",
      tag: isInsufficient ? `${d.sample_count} sample` : `${colCount.toLocaleString()} diff(s)`,
      title: isInsufficient
        ? `${d.column}: Insufficient Evidence`
        : `${d.column}: ${d.classifier_id.replace(/_/g, " ")}`,
      summary: d.evidence_summary,
      detail: isInsufficient
        ? d.explanation || "Small sample size (< 5 mismatched rows); no statistical drift pattern asserted."
        : `${d.explanation} Sampled ${d.matched_pattern_count.toLocaleString()} / ${d.sample_count.toLocaleString()} mismatches (${d.confidence_pct.toFixed(1)}% pattern confidence).`,
      classifierId: d.classifier_id,
      confidencePct: isInsufficient ? undefined : d.confidence_pct,
      isInsufficientEvidence: isInsufficient,
      column: d.column,
      diffStatusFilter: "VALUE_MISMATCH",
      evidence: d.example_transform,
      proposedActionLabel: isInsufficient ? undefined : "Inspect Rule Option",
      proposedActionNote:
        "Review numeric tolerances or normalization policies in Rule Studio without modifying Source or Target files.",
    });
  }

  if (pair.value_mismatch > 0 && (pair.diagnostics?.length ?? 0) === 0) {
    const topCols = Object.entries(pair.column_mismatches ?? {})
      .sort((a, b) => b[1] - a[1])
      .slice(0, 3);
    items.push({
      id: "summary-value-mismatch",
      sev: "critical",
      tag: `${pair.value_mismatch.toLocaleString()} ROWS`,
      title: "Row-Level Value Mismatches Detected",
      summary: `${pair.value_mismatch.toLocaleString()} paired record(s) differ across ${Object.keys(pair.column_mismatches ?? {}).length} compared column(s).`,
      detail: topCols.length
        ? `Top failing columns: ${topCols.map(([c, n]) => `${c} (${n.toLocaleString()})`).join(", ")}.`
        : "Open Excel Preview to inspect exact Source vs Target values.",
      column: topCols[0]?.[0],
      diffStatusFilter: "VALUE_MISMATCH",
    });
  }

  if (pair.only_in_src > 0 || pair.only_in_tgt > 0) {
    items.push({
      id: "orphans-unmatched",
      sev: "warning",
      tag: `${(pair.only_in_src + pair.only_in_tgt).toLocaleString()} KEYS`,
      title: "Unmatched Source / Target Orphan Keys",
      summary: `${pair.only_in_src.toLocaleString()} key(s) present only in Source and ${pair.only_in_tgt.toLocaleString()} only in Target.`,
      detail: "Inspect primary-key completeness or extraction filters between Source and Target snapshots.",
      diffStatusFilter: pair.only_in_src >= pair.only_in_tgt ? "ONLY_IN_SRC" : "ONLY_IN_TGT",
    });
  }

  if (pair.duplicates_src > 0 || pair.duplicates_tgt > 0) {
    items.push({
      id: "dup-keys-isolated",
      sev: "warning",
      tag: `${(pair.duplicates_src + pair.duplicates_tgt).toLocaleString()} DUPS`,
      title: "Duplicate Primary Keys Isolated",
      summary: `${pair.duplicates_src.toLocaleString()} duplicate row(s) in Source; ${pair.duplicates_tgt.toLocaleString()} in Target.`,
      detail: "Confirm composite key uniqueness in Rule Studio or adjust duplicate handling explicitly.",
      diffStatusFilter: pair.duplicates_src >= pair.duplicates_tgt ? "DUPLICATE_IN_SOURCE_A" : "DUPLICATE_IN_TARGET_B",
      proposedActionLabel: "Inspect Key Policy",
      proposedActionNote: "Composite keys or duplicate policies can be reviewed in Rule Studio before re-running.",
    });
  }

  if (pair.invalid_keys_src > 0 || pair.invalid_keys_tgt > 0) {
    items.push({
      id: "null-invalid-keys",
      sev: "warning",
      tag: `${(pair.invalid_keys_src + pair.invalid_keys_tgt).toLocaleString()} NULL PK`,
      title: "Null / Empty Primary Key Rows",
      summary: `${pair.invalid_keys_src.toLocaleString()} Source row(s) and ${pair.invalid_keys_tgt.toLocaleString()} Target row(s) had null keys.`,
      detail: "Rows without valid primary keys cannot be aligned deterministically and are isolated separately.",
      diffStatusFilter: pair.invalid_keys_src >= pair.invalid_keys_tgt ? "INVALID_KEY_IN_SOURCE_A" : "INVALID_KEY_IN_TARGET_B",
    });
  }

  if (pair.schema_drift_count > 0) {
    items.push({
      id: "schema-drift",
      sev: "warning",
      tag: `${pair.schema_drift_count} COLS`,
      title: "Source / Target Schema Differences",
      summary: `${pair.schema_drift?.only_in_source?.length ?? 0} Source-only column(s), ${pair.schema_drift?.only_in_target?.length ?? 0} Target-only column(s).`,
      detail: "Verify whether renamed columns require an explicit Source-to-Target column mapping.",
      proposedActionLabel: "Inspect Column Map",
      proposedActionNote: "Review column mappings in Rule Studio if renamed fields should be compared directly.",
    });
  }

  if (pair.status === "PASS" && pair.total_discrepancies === 0 && items.length === 0) {
    items.push({
      id: "clean-verification",
      sev: "pass",
      tag: "100% VERIFIED",
      title: "Zero Discrepancies Across Verified Keys",
      summary: `All ${pair.matched.toLocaleString()} of ${pair.unique_keys_evaluated.toLocaleString()} evaluated unique keys matched within active rules.`,
      detail: "Source and Target passed deterministic alignment, numeric precision, and schema checks.",
    });
  } else if (pair.matched > 0) {
    items.push({
      id: "matched-records-pass",
      sev: "pass",
      tag: `${pair.matched.toLocaleString()} MATCHED`,
      title: "Verified Matching Key Subset",
      summary: `${pair.matched.toLocaleString()} unique keys matched cleanly across all ${pair.compared_columns.length} compared column(s).`,
      detail: `Unique-Key Match Rate: ${pair.overall_match_rate_pct.toFixed(2)}% • Key Alignment Rate: ${pair.key_match_rate_pct.toFixed(2)}%.`,
    });
  }

  return items;
}

export const RunWorkspacePage: React.FC<RunWorkspacePageProps> = ({
  activeRunId,
  recentRuns,
  onSelectRun,
  onStartNewValidation,
  onRedoRun,
  refreshToken = 0,
  onConfigureRules,
}) => {
  const { run, latestEvent, wsConnected, reconnecting, loading, error, refreshRun } =
    useRunTelemetry(activeRunId);

  const [selectedPairIndex, setSelectedPairIndex] = useState<number>(1);
  const [detailTab, setDetailTab] = useState<DetailTab>("excel");
  const [cancelling, setCancelling] = useState(false);

  // Drift Diagnostics filter & expand state (located strictly in Tab 2)
  const [diagFilter, setDiagFilter] = useState<DiagFilter>("all");
  const [openDiagIds, setOpenDiagIds] = useState<Record<string, boolean>>({});
  const [proposalConfirmId, setProposalConfirmId] = useState<string | null>(null);
  const [excelReqOnlyFailures, setExcelReqOnlyFailures] = useState<boolean>(false);
  const [excelReqStatus, setExcelReqStatus] = useState<string>("");
  const [excelReqSearch, setExcelReqSearch] = useState<string>("");
  const [excelReqCol, setExcelReqCol] = useState<string>("");
  const [excelFilterToken, setExcelFilterToken] = useState<number>(0);

  const tabButtonRefs = useRef<Partial<Record<DetailTab, HTMLButtonElement | null>>>({});

  useEffect(() => {
    setSelectedPairIndex(1);
    setDetailTab("excel");
    setDiagFilter("all");
    setOpenDiagIds({});
    setProposalConfirmId(null);
  }, [activeRunId]);

  useEffect(() => {
    if (!refreshToken || !activeRunId) return;
    void refreshRun();
  }, [refreshToken, activeRunId, refreshRun]);

  const pairs: PairSummary[] = useMemo(() => run?.pairs ?? [], [run?.pairs]);
  const selectedPair: PairSummary | undefined = useMemo(
    () => pairs.find((p) => p.index === selectedPairIndex) ?? pairs[0],
    [pairs, selectedPairIndex]
  );

  const findings = useMemo(
    () => (selectedPair ? buildPairFindings(selectedPair) : []),
    [selectedPair]
  );

  const diagCounts = useMemo(() => {
    let critical = 0;
    let warning = 0;
    let pass = 0;
    for (const f of findings) {
      if (f.sev === "critical") critical += 1;
      else if (f.sev === "warning") warning += 1;
      else pass += 1;
    }
    return { all: findings.length, critical, warning, pass };
  }, [findings]);

  const filteredFindings = useMemo(() => {
    if (diagFilter === "all") return findings;
    return findings.filter((f) => f.sev === diagFilter);
  }, [findings, diagFilter]);

  if (!activeRunId) {
    return (
      <div className="rf-ceramic rounded-2xl p-8 space-y-4" data-testid="run-workspace-page">
        <div className="text-center space-y-1.5">
          <h2 className="text-base font-bold text-[var(--rf-text)]">Validation Runs Index</h2>
          <p className="text-xs text-[var(--rf-text-secondary)]">
            Every validation run opens in its own dedicated browser tab so concurrent comparisons stay isolated.
          </p>
        </div>

        {recentRuns.length > 0 && (
          <div className="mx-auto max-w-2xl divide-y divide-[var(--rf-border)] rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-strong)] overflow-hidden">
            {recentRuns.slice(0, 10).map((r) => (
              <div
                key={r.run_id}
                className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs hover:bg-[var(--rf-pill)]"
              >
                <div className="min-w-0">
                  <div className="font-semibold text-[var(--rf-text)] truncate">{r.name}</div>
                  <code className="text-[10px] text-[var(--rf-text-muted)]">{r.run_id}</code>
                </div>
                <div className="flex items-center gap-2.5">
                  <span className="font-mono tabular-nums text-[var(--rf-text-secondary)]">
                    {r.overall_match_rate_pct.toFixed(2)}% match
                  </span>
                  <StatusBadge status={r.outcome ?? r.status} />
                  <button
                    type="button"
                    data-testid={`open-run-btn-${r.run_id}`}
                    onClick={() => onSelectRun(r.run_id)}
                    className="inline-flex items-center gap-1 rounded-full border border-[#1B7A43] px-3 py-1 text-[11px] font-semibold text-[#1B7A43] hover:bg-[var(--rf-mint-surface)] dark:text-emerald-300"
                  >
                    Open Run <ExternalLink className="h-3 w-3" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        <div className="text-center">
          <button
            type="button"
            onClick={onStartNewValidation}
            className="rf-btn-primary rounded-full px-5 py-2 text-xs font-semibold"
          >
            Start New Validation
          </button>
        </div>
      </div>
    );
  }

  if (loading && !run) {
    return (
      <div className="rf-ceramic rounded-2xl p-10 text-center text-xs text-[var(--rf-text-muted)]" data-testid="run-workspace-loading">
        Loading durable run state ({activeRunId})...
      </div>
    );
  }

  if (error && !run) {
    return (
      <div className="rf-ceramic rounded-2xl border-rose-500/40 bg-rose-500/10 p-6 text-xs text-rose-700 dark:text-rose-200" data-testid="run-workspace-error">
        {error}
      </div>
    );
  }

  if (!run) return null;

  const isTerminal = ["SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"].includes(run.status);
  const pct = isTerminal ? 100 : latestEvent?.payload?.percent ?? (run.status === "RUNNING" ? 15 : 0);
  const currentPhase = isTerminal ? run.outcome ?? run.status : latestEvent?.payload?.phase ?? run.status;

  const artifacts: RunArtifact[] = run.artifacts ?? [];
  const batchArtifacts = artifacts.filter((a) => a.pair_index === null);
  const pairArtifacts = selectedPair ? artifacts.filter((a) => a.pair_index === selectedPair.index) : [];
  const seenArtIds = new Set<string>();
  const relevantArtifacts: RunArtifact[] = [];
  for (const a of [...pairArtifacts, ...batchArtifacts]) {
    if (!seenArtIds.has(a.artifact_id)) {
      seenArtIds.add(a.artifact_id);
      relevantArtifacts.push(a);
    }
  }

  const handleCancel = async () => {
    setCancelling(true);
    try {
      await apiClient.cancelRun(run.run_id);
      await refreshRun();
    } finally {
      setCancelling(false);
    }
  };

  const navigateToExcelFinding = (statusVal = "", colName = "", onlyFail = true) => {
    setExcelReqOnlyFailures(onlyFail);
    setExcelReqStatus(statusVal);
    setExcelReqSearch("");
    setExcelReqCol(colName);
    setExcelFilterToken((n) => n + 1);
    setDetailTab("excel");
  };

  const toggleDiagCard = (id: string) => {
    setOpenDiagIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const runRulesCfg = (run.config?.rules ?? run.config ?? {}) as Record<string, unknown>;
  const absTol = Number(runRulesCfg.abs_tol ?? 0);
  const relTol = Number(runRulesCfg.rel_tol ?? 0);
  const colMapCfg = (runRulesCfg.col_map ?? {}) as Record<string, string>;
  const inputManifest = run.input_manifest;
  const manifestFiles: RunInputManifestFile[] = inputManifest?.files ?? [];
  const anyUnavailableInput = manifestFiles.some((f) => f.currently_available === false);

  const tabOrder: DetailTab[] = ["excel", "diagnostics", "totals", "schema_artifacts"];
  const handleTabKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>, currentIdx: number) => {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = tabOrder[(currentIdx + 1) % tabOrder.length];
      setDetailTab(next);
      tabButtonRefs.current[next]?.focus();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = tabOrder[(currentIdx - 1 + tabOrder.length) % tabOrder.length];
      setDetailTab(prev);
      tabButtonRefs.current[prev]?.focus();
    }
  };

  // Compute dynamic Drift Diagnostics count: active pair findings when a pair is selected, else error/run diagnostic count
  const driftCount = selectedPair ? findings.length : run.error_message ? 1 : 0;
  // Dynamic Schema & Exports count: actual artifacts + detected schema drift items for current run/pair view
  const schemaExportCount = relevantArtifacts.length;

  return (
    <div className="space-y-4" data-testid="run-workspace-page">
      {/* ==================================================================
          SECTION A: PROMINENT RUN SUMMARY
         ================================================================== */}
      <section
        className="rf-ceramic rounded-2xl p-4 sm:p-5 space-y-3.5"
        data-testid="run-summary-section"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-display text-base font-bold text-[var(--rf-text)]" data-testid="run-summary-name">
                {run.name}
              </h2>
              <StatusBadge status={run.outcome ?? run.status} />
              <span
                data-testid="run-lifecycle-label"
                className="rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--rf-text-secondary)]"
              >
                {formatRunLifecycleLabel(run.status, run.outcome)}
              </span>
              <code
                data-testid="run-summary-id"
                className="rounded-full bg-[var(--rf-surface-code)] border border-[var(--rf-border)] px-2.5 py-0.5 text-[11px] text-[var(--rf-text-muted)] font-mono"
              >
                {run.run_id}
              </code>
            </div>

            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--rf-text-secondary)]">
              <span>
                Mode: <strong className="font-mono uppercase">{run.mode}</strong>
              </span>
              <span>
                Config Hash: <code className="font-mono">{run.config_fingerprint.slice(0, 12)}</code>
              </span>
              {run.rerun_of_run_id && (
                <button
                  type="button"
                  data-testid="lineage-parent-link"
                  onClick={() => onSelectRun(run.rerun_of_run_id!)}
                  className="inline-flex items-center gap-1 rounded-full bg-[var(--rf-mint-surface)] px-2.5 py-0.5 text-[11px] font-mono font-semibold text-[#14532D] hover:underline dark:text-emerald-300"
                >
                  Parent Run: {run.rerun_of_run_id} <ExternalLink className="h-2.5 w-2.5" />
                </button>
              )}
              {run.child_reruns && run.child_reruns.length > 0 && (
                <button
                  type="button"
                  data-testid="lineage-child-link"
                  onClick={() => onSelectRun(run.child_reruns![0].run_id)}
                  className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-2.5 py-0.5 text-[11px] font-mono font-semibold text-[var(--rf-text)] hover:border-[var(--rf-accent)]"
                >
                  {run.child_reruns.length} rerun{run.child_reruns.length > 1 ? "s" : ""} (latest:{" "}
                  {run.child_reruns[0].run_id}) <ExternalLink className="h-2.5 w-2.5" />
                </button>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {!isTerminal && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-3 py-1 text-[11px] font-mono">
                {wsConnected ? (
                  <>
                    <Radio className="h-3 w-3 text-emerald-500 animate-pulse" /> WS LIVE
                  </>
                ) : reconnecting ? (
                  <>
                    <WifiOff className="h-3 w-3 text-amber-500" /> RECONNECTING
                  </>
                ) : (
                  <span>POLLING</span>
                )}
              </span>
            )}

            {isTerminal && onRedoRun && (
              <button
                type="button"
                data-testid="redo-validation-btn"
                onClick={() => onRedoRun(run.run_id)}
                className="inline-flex items-center gap-1.5 rounded-full bg-emerald-700 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-800"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Redo Validation
              </button>
            )}

            {batchArtifacts
              .filter((art) => art.kind === "master_excel")
              .map((art) => (
                <a
                  key={art.artifact_id}
                  href={art.download_url}
                  download={art.file_name}
                  data-testid={`download-${art.kind}`}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-strong)] px-3 py-1.5 text-xs font-semibold text-[var(--rf-text)] hover:border-[var(--rf-accent)]"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-500" />
                  Master Batch Excel
                </a>
              ))}

            {onConfigureRules && (
              <button
                type="button"
                onClick={onConfigureRules}
                className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-strong)] px-3 py-1.5 text-xs font-semibold text-[var(--rf-text)] hover:border-[var(--rf-accent)]"
              >
                <Sliders className="h-3.5 w-3.5 text-[var(--rf-accent)]" />
                Rule Studio
              </button>
            )}

            {!isTerminal && (
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void handleCancel()}
                className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-500/20 dark:text-rose-200"
              >
                <Square className="h-3 w-3" /> Cancel Run
              </button>
            )}
          </div>
        </div>

        {/* Metrics & Timestamps Matrix */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6 text-xs">
          <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Unique-Key Match Rate
            </div>
            <div className="mt-0.5 font-mono text-sm font-bold text-[var(--rf-text)] tabular-nums" data-testid="run-summary-match-rate">
              {run.overall_match_rate_pct.toFixed(2)}%
            </div>
          </div>

          <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Discrepancies
            </div>
            <div
              className={`mt-0.5 font-mono text-sm font-bold tabular-nums ${
                run.total_discrepancies > 0 ? "text-rose-600 dark:text-rose-300" : "text-emerald-600 dark:text-emerald-300"
              }`}
              data-testid="run-summary-discrepancies"
            >
              {run.total_discrepancies.toLocaleString()}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Pairs (Completed / Failed)
            </div>
            <div className="mt-0.5 font-mono text-sm font-bold text-[var(--rf-text)] tabular-nums" data-testid="run-summary-pairs">
              {run.completed_pairs} / {run.total_pairs}{" "}
              <span className="text-[11px] font-normal text-[var(--rf-text-muted)]">
                ({run.failed_pairs + run.error_pairs} failed)
              </span>
            </div>
          </div>

          <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
            <div className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--rf-text-muted)]">
              <Clock className="h-3 w-3" /> Duration
            </div>
            <div className="mt-0.5 font-mono text-sm font-bold text-[var(--rf-text)] tabular-nums">
              {(latestEvent?.payload?.elapsed_seconds ?? run.elapsed_seconds).toFixed(2)}s
            </div>
          </div>

          <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Started
            </div>
            <div className="mt-0.5 font-mono text-[11px] font-semibold text-[var(--rf-text)] truncate" title={run.started_at ?? run.created_at}>
              {formatTs(run.started_at ?? run.created_at)}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Completed
            </div>
            <div className="mt-0.5 font-mono text-[11px] font-semibold text-[var(--rf-text)] truncate" title={run.ended_at ?? "In progress"}>
              {run.ended_at ? formatTs(run.ended_at) : isTerminal ? "—" : "In progress..."}
            </div>
          </div>
        </div>

        {/* Live Progress Strip (only animated while active, subtle completion bar when finished) */}
        {!isTerminal && (
          <div>
            <div className="flex items-center justify-between text-xs text-[var(--rf-text-secondary)] mb-1">
              <span>
                Phase: <strong data-testid="run-phase-label">{currentPhase}</strong>
                {latestEvent?.payload?.note ? ` — ${latestEvent.payload.note}` : ""}
              </span>
              <span className="font-mono tabular-nums">
                {pct.toFixed(0)}%
                {latestEvent?.payload?.rows_per_sec
                  ? ` • ${Math.round(latestEvent.payload.rows_per_sec).toLocaleString()} rows/s`
                  : ""}
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--rf-pill)]">
              <div
                className="h-full rounded-full transition-all duration-300 bg-[var(--rf-accent)]"
                style={{ width: `${Math.min(100, Math.max(4, pct))}%` }}
              />
            </div>
          </div>
        )}

        {run.error_message && (
          <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-700 dark:text-rose-200">
            <strong>Execution Notice:</strong> {run.error_message}
          </div>
        )}
      </section>

      {/* ==================================================================
          SECTION B: PROMINENT INPUT SUMMARY (Run-Scoped Recorded Inputs)
         ================================================================== */}
      <section
        className="rf-ceramic rounded-2xl p-4 space-y-3"
        data-testid="input-summary-section"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-[var(--rf-accent)]" />
            <h3 className="font-display text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Input Summary ({run.mode.toUpperCase()} &bull; {manifestFiles.length} recorded file
              {manifestFiles.length === 1 ? "" : "s"})
            </h3>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            {inputManifest?.source_label && inputManifest?.target_label && (
              <span className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-2.5 py-0.5 font-mono text-[var(--rf-text-secondary)]">
                <FolderOpen className="h-3 w-3" />
                {inputManifest.source_label} ↔ {inputManifest.target_label}
              </span>
            )}
            {inputManifest?.manifest_name && (
              <span className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-2.5 py-0.5 font-mono text-[var(--rf-text-secondary)]">
                <Layers className="h-3 w-3" />
                Manifest: {inputManifest.manifest_name}
              </span>
            )}
            {anyUnavailableInput ? (
              <span
                data-testid="input-availability-warning"
                className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 font-semibold text-amber-800 dark:text-amber-200"
              >
                <AlertTriangle className="h-3 w-3" />
                Historical input file(s) moved/removed since run (recorded metadata preserved)
              </span>
            ) : (
              manifestFiles.length > 0 && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 font-semibold text-emerald-700 dark:text-emerald-300">
                  <ShieldCheck className="h-3 w-3" />
                  Recorded inputs verified on disk
                </span>
              )
            )}
          </div>
        </div>

        {/* Recorded Inputs Matrix */}
        {manifestFiles.length > 0 ? (
          <div className="overflow-x-auto rounded-xl border border-[var(--rf-border)]">
            <table className="w-full text-left text-xs" data-testid="input-summary-table">
              <thead className="bg-[var(--rf-surface-muted)] text-[var(--rf-text-secondary)]">
                <tr>
                  <th className="px-3 py-2">Role</th>
                  <th className="px-3 py-2">Pair / Feed</th>
                  <th className="px-3 py-2">Filename</th>
                  <th className="px-3 py-2">Format</th>
                  <th className="px-3 py-2 text-right">Size</th>
                  <th className="px-3 py-2 text-right">Recorded Rows</th>
                  <th className="px-3 py-2">SHA-256 Fingerprint</th>
                  <th className="px-3 py-2">Disk Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--rf-border)] bg-[var(--rf-surface-strong)]">
                {manifestFiles.map((f, idx) => {
                  const matchedPair = f.pair_index
                    ? pairs.find((p) => p.index === f.pair_index)
                    : selectedPair;
                  const rowCount =
                    f.role === "source"
                      ? matchedPair?.source_rows
                      : f.role === "target"
                      ? matchedPair?.target_rows
                      : undefined;
                  return (
                    <tr key={`${f.role}-${f.name}-${idx}`}>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded-md px-2 py-0.5 text-[10px] font-bold uppercase ${
                            f.role === "target"
                              ? "bg-emerald-500/15 text-emerald-800 dark:text-emerald-200"
                              : "bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-200"
                          }`}
                        >
                          {f.role}
                        </span>
                      </td>
                      <td className="px-3 py-2 font-medium text-[var(--rf-text)]">
                        {f.feed_name || (f.pair_index ? `Pair #${f.pair_index}` : "Run Input")}
                      </td>
                      <td className="px-3 py-2 font-mono text-[var(--rf-text)]">{f.name}</td>
                      <td className="px-3 py-2 font-mono text-[11px]">{f.file_format ?? "DATA"}</td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">
                        {formatBytes(f.size_bytes)}
                      </td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">
                        {rowCount !== undefined ? rowCount.toLocaleString() : "—"}
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px] text-[var(--rf-text-muted)]">
                        {f.sha256.slice(0, 14)}
                      </td>
                      <td className="px-3 py-2">
                        {f.currently_available === false ? (
                          <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-800 dark:text-amber-300">
                            Unavailable now
                          </span>
                        ) : (
                          <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                            Available
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          selectedPair && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
              <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3">
                <div className="text-[10px] font-bold uppercase text-[var(--rf-text-muted)]">Source Input</div>
                <div className="mt-1 font-mono font-semibold text-[var(--rf-text)]">
                  {selectedPair.source_file_name}
                </div>
                <div className="mt-1 font-mono text-[11px] text-[var(--rf-text-secondary)]">
                  {selectedPair.source_rows.toLocaleString()} rows &bull; SHA{" "}
                  {selectedPair.source_sha256?.slice(0, 12) || "—"}
                </div>
              </div>
              <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3">
                <div className="text-[10px] font-bold uppercase text-[var(--rf-text-muted)]">Target Input</div>
                <div className="mt-1 font-mono font-semibold text-[var(--rf-text)]">
                  {selectedPair.target_file_name}
                </div>
                <div className="mt-1 font-mono text-[11px] text-[var(--rf-text-secondary)]">
                  {selectedPair.target_rows.toLocaleString()} rows &bull; SHA{" "}
                  {selectedPair.target_sha256?.slice(0, 12) || "—"}
                </div>
              </div>
            </div>
          )
        )}
      </section>

      {/* ==================================================================
          BATCH PAIR SELECTOR (All pairs stay inside this single run tab!)
         ================================================================== */}
      {pairs.length > 0 && (
        <div className="rf-ceramic rounded-2xl p-4">
          <div className="flex items-center justify-between mb-2.5">
            <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
              Feed / Pair Scope ({pairs.length} Pair{pairs.length > 1 ? "s" : ""} &bull; Click any pair to inspect below)
            </h3>
            {run.unpaired_count > 0 && (
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-amber-600 dark:text-amber-300">
                <AlertTriangle className="h-3.5 w-3.5" />
                {run.unpaired_count} Unpaired Orphan File(s)
              </span>
            )}
          </div>
          <div className="overflow-x-auto rounded-xl border border-[var(--rf-border)]">
            <table className="w-full text-left text-xs" data-testid="batch-scorecard-table">
              <thead className="bg-[var(--rf-surface-muted)] text-[var(--rf-text-secondary)]">
                <tr>
                  <th className="px-3 py-2">#</th>
                  <th className="px-3 py-2">Feed</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Primary Key(s)</th>
                  <th className="px-3 py-2 text-right">Rows (Src / Tgt)</th>
                  <th className="px-3 py-2 text-right">Unique-Key Match %</th>
                  <th className="px-3 py-2 text-right">Discrepancies</th>
                  <th className="px-3 py-2">Top Pattern</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--rf-border)] bg-[var(--rf-surface-strong)]">
                {pairs.map((p) => {
                  const isSel = selectedPair?.index === p.index;
                  const topDiag = p.diagnostics?.[0];
                  return (
                    <tr
                      key={p.index}
                      data-testid={`scorecard-feed-${p.feed_name}`}
                      onClick={() => setSelectedPairIndex(p.index)}
                      className={`cursor-pointer transition-colors ${
                        isSel ? "bg-[var(--rf-mint-surface)]/80 font-medium" : "hover:bg-[var(--rf-pill)]/60"
                      }`}
                    >
                      <td className="px-3 py-2 font-mono">{p.index}</td>
                      <td className="px-3 py-2 font-semibold text-[var(--rf-text)]">{p.feed_name}</td>
                      <td className="px-3 py-2">
                        <StatusBadge status={p.status} />
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px]">{p.keys.join(", ") || "—"}</td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">
                        {p.source_rows.toLocaleString()} / {p.target_rows.toLocaleString()}
                      </td>
                      <td className="px-3 py-2 text-right font-mono font-semibold tabular-nums">
                        {p.overall_match_rate_pct.toFixed(2)}%
                      </td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">
                        {p.total_discrepancies.toLocaleString()}
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px] text-[var(--rf-text-secondary)]">
                        {topDiag
                          ? topDiag.classifier_id === "INSUFFICIENT_EVIDENCE"
                            ? `${topDiag.column}: INSUFFICIENT_EVIDENCE`
                            : `${topDiag.column}: ${topDiag.classifier_id} (${topDiag.confidence_pct.toFixed(1)}%)`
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

      {/* ==================================================================
          SEGMENTED 4-TAB RESULTS NAVIGATION
          Excel Preview | Drift Diagnostics (N) | Control Totals | Schema & Exports (N)
         ================================================================== */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--rf-border)] pb-3">
          <div
            role="tablist"
            aria-label="Validation result investigation tabs"
            data-testid="results-segmented-tabs"
            className="inline-flex max-w-full overflow-x-auto items-center gap-1 rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-pill)] p-1"
          >
            {(
              [
                { id: "excel", label: "Excel Preview", count: null, icon: FileSpreadsheet },
                { id: "diagnostics", label: "Drift Diagnostics", count: driftCount, icon: Activity },
                { id: "totals", label: "Control Totals", count: null, icon: BarChart3 },
                { id: "schema_artifacts", label: "Schema & Exports", count: schemaExportCount, icon: Download },
              ] as const
            ).map((t, idx) => {
              const Icon = t.icon;
              const active = detailTab === t.id;
              return (
                <button
                  key={t.id}
                  ref={(el) => {
                    tabButtonRefs.current[t.id] = el;
                  }}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  tabIndex={active ? 0 : -1}
                  data-testid={`pair-tab-${t.id}`}
                  onClick={() => setDetailTab(t.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition-all duration-150 ${
                    active
                      ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                      : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
                  }`}
                >
                  <Icon className={`h-3.5 w-3.5 ${active ? "text-[var(--rf-accent)]" : ""}`} />
                  <span>{t.label}</span>
                  {t.count !== null && (
                    <span
                      data-testid={`pair-tab-count-${t.id}`}
                      className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-bold tabular-nums ${
                        active
                          ? "bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-300"
                          : "bg-[var(--rf-surface)] text-[var(--rf-text-muted)]"
                      }`}
                    >
                      ({t.count})
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {selectedPair && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs text-[var(--rf-text-secondary)]">
              <span className="font-mono">
                Active Pair: <strong>{selectedPair.feed_name}</strong> ({selectedPair.matched.toLocaleString()} matched /{" "}
                {selectedPair.total_discrepancies.toLocaleString()} diff)
              </span>
            </div>
          )}
        </div>

        {/* TAB 1: EXCEL PREVIEW */}
        {detailTab === "excel" && (
          selectedPair ? (
            <PairExcelPreview
              runId={run.run_id}
              pairIndex={selectedPair.index}
              feedName={selectedPair.feed_name}
              sourceFileName={selectedPair.source_file_name}
              targetFileName={selectedPair.target_file_name}
              isTerminalRun={isTerminal}
              requestedSheet="Reconciliation Report"
              requestedOnlyFailures={excelReqOnlyFailures}
              requestedStatus={excelReqStatus}
              requestedSearch={excelReqSearch}
              requestedHighlightCol={excelReqCol}
              filterToken={excelFilterToken}
              refreshToken={refreshToken}
            />
          ) : (
            <div className="rf-ceramic rounded-2xl p-8 text-center text-xs text-[var(--rf-text-muted)]">
              {isTerminal
                ? "No validated source-target pair results are available for Excel preview in this run."
                : "Pair Excel preview will populate as pairs complete execution."}
            </div>
          )
        )}

        {/* TAB 2: DRIFT DIAGNOSTICS (N) */}
        {detailTab === "diagnostics" && (
          <div className="space-y-4" data-testid="diagnostics-panel">
            {!selectedPair ? (
              <div className="rf-ceramic rounded-2xl p-8 text-center text-xs text-[var(--rf-text-muted)]">
                {run.error_message || "No pair diagnostic records were generated for this run."}
              </div>
            ) : (
              <>
                <div className="rf-ceramic rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs text-[var(--rf-text-secondary)]">
                    Root-cause findings &amp; alignment diagnostics for{" "}
                    <strong className="text-[var(--rf-text)]">{selectedPair.feed_name}</strong>
                  </div>
                  <GlidingSegmented<DiagFilter>
                    ariaLabel="Filter diagnostics by severity"
                    value={diagFilter}
                    onChange={setDiagFilter}
                    options={[
                      { id: "all", label: "All", count: diagCounts.all, testId: "diag-filter-all" },
                      {
                        id: "critical",
                        label: "Critical",
                        dotColor: "var(--rf-vermilion)",
                        count: diagCounts.critical,
                        testId: "diag-filter-critical",
                      },
                      {
                        id: "warning",
                        label: "Warning",
                        dotColor: "var(--rf-marigold)",
                        count: diagCounts.warning,
                        testId: "diag-filter-warning",
                      },
                      {
                        id: "pass",
                        label: "Passed",
                        dotColor: "var(--rf-emerald)",
                        count: diagCounts.pass,
                        testId: "diag-filter-pass",
                      },
                    ]}
                  />
                </div>

                {filteredFindings.length === 0 ? (
                  <div className="rf-ceramic rounded-2xl p-8 text-center text-xs text-[var(--rf-text-muted)]">
                    No diagnostics match this severity category for {selectedPair.feed_name}.
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {filteredFindings.map((f) => {
                      const isOpen = openDiagIds[f.id] ?? true;
                      const showProposalConfirm = proposalConfirmId === f.id;
                      const sevCls =
                        f.sev === "critical"
                          ? "bg-rose-500/15 text-rose-600 dark:text-rose-300"
                          : f.sev === "warning"
                          ? "bg-amber-500/15 text-amber-600 dark:text-amber-300"
                          : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300";

                      return (
                        <div
                          key={f.id}
                          data-testid={`diag-card-${f.id}`}
                          className="rf-ceramic rounded-2xl p-4 space-y-2.5"
                        >
                          <button
                            type="button"
                            aria-expanded={isOpen}
                            onClick={() => toggleDiagCard(f.id)}
                            className="flex w-full items-center justify-between gap-2 text-left"
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${sevCls}`}>
                                {f.sev === "critical" ? (
                                  <AlertCircle className="h-3.5 w-3.5" />
                                ) : f.sev === "warning" ? (
                                  <AlertTriangle className="h-3.5 w-3.5" />
                                ) : (
                                  <CheckCircle2 className="h-3.5 w-3.5" />
                                )}
                              </span>
                              <div className="min-w-0">
                                <span className="block truncate text-xs font-bold text-[var(--rf-text)]">
                                  {f.title}
                                </span>
                                {f.classifierId && (
                                  <span className="font-mono text-[10px] text-[var(--rf-text-muted)]">
                                    {f.classifierId}
                                    {f.confidencePct !== undefined ? ` • ${f.confidencePct.toFixed(1)}% confidence` : ""}
                                  </span>
                                )}
                              </div>
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <span className="rounded-md bg-[var(--rf-pill)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[var(--rf-text-secondary)]">
                                {f.tag}
                              </span>
                              <ChevronDown
                                className={`h-3.5 w-3.5 text-[var(--rf-text-muted)] transition-transform duration-200 ${
                                  isOpen ? "rotate-180" : ""
                                }`}
                              />
                            </div>
                          </button>

                          <p className="text-xs leading-snug text-[var(--rf-text-secondary)]">{f.summary}</p>

                          {isOpen && (
                            <div className="pt-2.5 border-t border-[var(--rf-border)] space-y-2 text-[11px]">
                              <p className="text-[var(--rf-text-secondary)]">{f.detail}</p>
                              {f.evidence && (
                                <div className="rounded-lg bg-[var(--rf-surface-code)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--rf-text)]">
                                  Example: {f.evidence}
                                </div>
                              )}

                              <div className="flex flex-wrap items-center gap-2 pt-1">
                                {(f.column || f.diffStatusFilter) && (
                                  <button
                                    type="button"
                                    data-testid={`diag-inspect-diff-${f.id}`}
                                    onClick={() =>
                                      navigateToExcelFinding(
                                        f.diffStatusFilter ?? "",
                                        f.column ?? "",
                                        true
                                      )
                                    }
                                    className="inline-flex items-center gap-1 rounded-full bg-[var(--rf-accent)] px-3 py-1 text-[11px] font-semibold text-white hover:brightness-105"
                                  >
                                    Inspect in Excel Preview <ArrowRight className="h-3 w-3" />
                                  </button>
                                )}

                                {f.proposedActionLabel && onConfigureRules && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setProposalConfirmId((cur) => (cur === f.id ? null : f.id))
                                    }
                                    className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-pill)] px-3 py-1 text-[11px] font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill-hover)]"
                                  >
                                    {f.proposedActionLabel}
                                  </button>
                                )}
                              </div>

                              {showProposalConfirm && onConfigureRules && (
                                <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 space-y-1.5 text-[11px]">
                                  <div className="font-semibold text-[var(--rf-text)]">
                                    Explicit Configuration Review Required
                                  </div>
                                  <p className="text-[var(--rf-text-secondary)]">{f.proposedActionNote}</p>
                                  <div className="flex items-center gap-2">
                                    <button
                                      type="button"
                                      onClick={onConfigureRules}
                                      className="rounded-full bg-[var(--rf-accent)] px-3 py-1 text-[11px] font-semibold text-white"
                                    >
                                      Open Rule Studio to Review
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setProposalConfirmId(null)}
                                      className="text-[11px] font-semibold text-[var(--rf-text-muted)] hover:underline"
                                    >
                                      Dismiss
                                    </button>
                                  </div>
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {/* TAB 3: CONTROL TOTALS */}
        {detailTab === "totals" && (
          selectedPair ? (
            <div className="space-y-4" data-testid="control-totals-panel">
              {/* Record & Key Completeness Control Cards */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                <div className="rf-ceramic rounded-2xl p-3.5">
                  <div className="text-[10px] font-semibold uppercase text-[var(--rf-text-muted)]">
                    Total Rows (Src vs Tgt)
                  </div>
                  <div className="mt-1 font-mono text-sm font-bold tabular-nums">
                    {selectedPair.source_rows.toLocaleString()} vs {selectedPair.target_rows.toLocaleString()}
                  </div>
                  <div className="mt-0.5 text-[11px] font-mono text-[var(--rf-text-secondary)]">
                    Diff: {(selectedPair.target_rows - selectedPair.source_rows).toLocaleString()}
                  </div>
                </div>

                <div className="rf-ceramic rounded-2xl p-3.5">
                  <div className="text-[10px] font-semibold uppercase text-[var(--rf-text-muted)]">
                    Distinct / Evaluated Keys
                  </div>
                  <div className="mt-1 font-mono text-sm font-bold tabular-nums">
                    {selectedPair.unique_keys_evaluated.toLocaleString()}
                  </div>
                  <div className="mt-0.5 text-[11px] font-mono text-[var(--rf-text-secondary)]">
                    Matched: {selectedPair.matched.toLocaleString()} ({selectedPair.overall_match_rate_pct.toFixed(2)}%)
                  </div>
                </div>

                <div className="rf-ceramic rounded-2xl p-3.5">
                  <div className="text-[10px] font-semibold uppercase text-[var(--rf-text-muted)]">
                    Duplicate Keys (Src / Tgt)
                  </div>
                  <div className="mt-1 font-mono text-sm font-bold tabular-nums">
                    {selectedPair.duplicates_src.toLocaleString()} / {selectedPair.duplicates_tgt.toLocaleString()}
                  </div>
                  <div className="mt-0.5 text-[11px] text-[var(--rf-text-secondary)]">
                    Policy: <span className="font-mono">{String(runRulesCfg.dup_mode ?? "first")}</span>
                  </div>
                </div>

                <div className="rf-ceramic rounded-2xl p-3.5">
                  <div className="text-[10px] font-semibold uppercase text-[var(--rf-text-muted)]">
                    Invalid / Null Keys (Src / Tgt)
                  </div>
                  <div className="mt-1 font-mono text-sm font-bold tabular-nums">
                    {selectedPair.invalid_keys_src.toLocaleString()} / {selectedPair.invalid_keys_tgt.toLocaleString()}
                  </div>
                  <div className="mt-0.5 text-[11px] text-[var(--rf-text-secondary)]">
                    Unmatched: {selectedPair.only_in_src} / {selectedPair.only_in_tgt}
                  </div>
                </div>
              </div>

              {/* Per-Column Aggregates & Tolerance Result */}
              <div className="rf-ceramic overflow-x-auto rounded-2xl">
                {(selectedPair.aggregates ?? []).length === 0 ? (
                  <div className="p-8 text-center text-xs text-[var(--rf-text-muted)]">
                    No column aggregate metrics were recorded for {selectedPair.feed_name}.
                  </div>
                ) : (
                  <table className="w-full text-left text-xs">
                    <thead className="bg-[var(--rf-surface-muted)] text-[var(--rf-text-secondary)]">
                      <tr>
                        <th className="px-3 py-2">Column</th>
                        <th className="px-3 py-2">Type</th>
                        <th className="px-3 py-2 text-right">Nulls (Src / Tgt)</th>
                        <th className="px-3 py-2 text-right">Distinct (Src / Tgt)</th>
                        <th className="px-3 py-2 text-right">Source Sum</th>
                        <th className="px-3 py-2 text-right">Target Sum</th>
                        <th className="px-3 py-2 text-right">Difference</th>
                        <th className="px-3 py-2 text-right">Min .. Max (Src)</th>
                        <th className="px-3 py-2 text-right">Min .. Max (Tgt)</th>
                        <th className="px-3 py-2">Tolerance / Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--rf-border)]">
                      {(selectedPair.aggregates ?? []).map((a) => {
                        const diffNum = a.sum_diff !== null && a.sum_diff !== undefined ? Number(a.sum_diff) : null;
                        const hasNumericVar =
                          a.is_numeric && diffNum !== null && !Number.isNaN(diffNum) && Math.abs(diffNum) > 0;
                        const rowColMismatches = selectedPair.column_mismatches?.[a.column] ?? 0;

                        let tolResultLabel = "Pass (0 diffs)";
                        let tolBadgeCls = "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
                        if (rowColMismatches > 0 || (hasNumericVar && Math.abs(diffNum!) > absTol)) {
                          tolResultLabel = `Fail (${rowColMismatches} row diff${rowColMismatches === 1 ? "" : "s"})`;
                          tolBadgeCls = "bg-rose-500/15 text-rose-700 dark:text-rose-300";
                        } else if (!a.is_numeric && a.src_distinct === a.tgt_distinct && a.src_nulls === a.tgt_nulls) {
                          tolResultLabel = "Pass (Completeness)";
                        } else if (hasNumericVar && Math.abs(diffNum!) <= absTol) {
                          tolResultLabel = `Within abs tol (${absTol})`;
                          tolBadgeCls = "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
                        }

                        return (
                          <tr key={a.column} className="hover:bg-[var(--rf-pill)]/50">
                            <td className="px-3 py-2 font-mono font-semibold">{a.column}</td>
                            <td className="px-3 py-2 text-[11px] font-mono text-[var(--rf-text-muted)]">
                              {a.is_numeric ? "NUMERIC" : "TEXT / NON-NUM"}
                            </td>
                            <td className="px-3 py-2 text-right font-mono tabular-nums">
                              {a.src_nulls.toLocaleString()} / {a.tgt_nulls.toLocaleString()}
                            </td>
                            <td className="px-3 py-2 text-right font-mono tabular-nums">
                              {a.src_distinct.toLocaleString()} / {a.tgt_distinct.toLocaleString()}
                              {a.distinct_is_approximate ? " (approx)" : ""}
                            </td>
                            <td className="px-3 py-2 text-right font-mono tabular-nums">
                              {a.is_numeric ? a.src_sum ?? "—" : "N/A"}
                            </td>
                            <td className="px-3 py-2 text-right font-mono tabular-nums">
                              {a.is_numeric ? a.tgt_sum ?? "—" : "N/A"}
                            </td>
                            <td
                              className={`px-3 py-2 text-right font-mono tabular-nums ${
                                hasNumericVar
                                  ? "font-bold text-rose-600 bg-rose-500/10 dark:text-rose-300"
                                  : "text-emerald-600 dark:text-emerald-400"
                              }`}
                            >
                              {a.is_numeric ? a.sum_diff ?? "—" : "—"}
                            </td>
                            <td className="px-3 py-2 text-right font-mono text-[11px] tabular-nums">
                              {a.src_min ?? "—"} .. {a.src_max ?? "—"}
                            </td>
                            <td className="px-3 py-2 text-right font-mono text-[11px] tabular-nums">
                              {a.tgt_min ?? "—"} .. {a.tgt_max ?? "—"}
                            </td>
                            <td className="px-3 py-2">
                              <span
                                className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${tolBadgeCls}`}
                                title={`Rule tol: abs=${absTol}, rel=${relTol}`}
                              >
                                {tolResultLabel}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          ) : (
            <div className="rf-ceramic rounded-2xl p-8 text-center text-xs text-[var(--rf-text-muted)]" data-testid="control-totals-panel">
              Control totals will appear once a source-target pair completes evaluation.
            </div>
          )
        )}

        {/* TAB 4: SCHEMA & EXPORTS (N) */}
        {detailTab === "schema_artifacts" && (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2" data-testid="schema-exports-panel">
            {/* Schema Drift & Compatibility */}
            <div className="rf-ceramic rounded-2xl p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
                  Schema Compatibility &amp; Column Mapping
                </h4>
                {selectedPair && (
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                      selectedPair.schema_drift_count > 0
                        ? "bg-amber-500/15 text-amber-800 dark:text-amber-300"
                        : "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                    }`}
                  >
                    {selectedPair.schema_drift_count > 0
                      ? `${selectedPair.schema_drift_count} Schema Difference(s)`
                      : "Schema Compatible"}
                  </span>
                )}
              </div>

              {selectedPair ? (
                <div className="text-xs space-y-2.5">
                  <div>
                    <div className="text-[11px] font-semibold text-[var(--rf-text-secondary)]">
                      Aligned Compared Columns ({selectedPair.compared_columns.length}):
                    </div>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {selectedPair.compared_columns.map((c) => (
                        <code
                          key={c}
                          className="rounded border border-[var(--rf-border)] bg-[var(--rf-surface-code)] px-2 py-0.5 text-[11px]"
                        >
                          {c}
                        </code>
                      ))}
                    </div>
                  </div>

                  {Object.keys(colMapCfg).length > 0 && (
                    <div>
                      <div className="text-[11px] font-semibold text-[var(--rf-text-secondary)]">
                        Explicit Column Mappings:
                      </div>
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {Object.entries(colMapCfg).map(([srcCol, tgtCol]) => (
                          <code
                            key={srcCol}
                            className="rounded bg-[var(--rf-mint-surface)] px-2 py-0.5 text-[11px] text-[#14532D] dark:text-emerald-300"
                          >
                            {srcCol} → {tgtCol}
                          </code>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
                      <div className="font-semibold text-[11px]">
                        Missing in Target / Only in Source ({selectedPair.schema_drift?.only_in_source?.length ?? 0})
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-[var(--rf-text-secondary)]">
                        {selectedPair.schema_drift?.only_in_source?.join(", ") || "None"}
                      </div>
                    </div>
                    <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2.5">
                      <div className="font-semibold text-[11px]">
                        Additional in Target / Only in Target ({selectedPair.schema_drift?.only_in_target?.length ?? 0})
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-[var(--rf-text-secondary)]">
                        {selectedPair.schema_drift?.only_in_target?.join(", ") || "None"}
                      </div>
                    </div>
                  </div>

                  <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-code)] p-2.5 space-y-1 font-mono text-[11px]">
                    <div>
                      <strong>Source SHA-256:</strong>{" "}
                      <span className="break-all">{selectedPair.source_sha256 || "—"}</span>
                    </div>
                    <div>
                      <strong>Target SHA-256:</strong>{" "}
                      <span className="break-all">{selectedPair.target_sha256 || "—"}</span>
                    </div>
                  </div>
                </div>
              ) : (
                <p className="text-xs text-[var(--rf-text-muted)]">No pair schema metadata recorded yet.</p>
              )}
            </div>

            {/* Available Output Artifacts & Sign-Off Downloads */}
            <div className="rf-ceramic rounded-2xl p-4 space-y-3">
              <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
                Available Exports &amp; Artifacts ({relevantArtifacts.length})
              </h4>
              {relevantArtifacts.length === 0 ? (
                <div className="py-8 text-center text-xs text-[var(--rf-text-muted)]">
                  {isTerminal
                    ? "No downloadable artifacts were generated for this run."
                    : "Artifacts will appear once execution completes."}
                </div>
              ) : (
                <div className="divide-y divide-[var(--rf-border)] text-xs">
                  {relevantArtifacts.map((art) => (
                    <div key={art.artifact_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                      <div className="min-w-0">
                        <div className="font-mono font-semibold text-[var(--rf-text)] truncate">{art.file_name}</div>
                        <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--rf-text-muted)]">
                          <span>{art.pair_index ? `Pair #${art.pair_index} (${art.feed_name ?? ""})` : "Batch-wide"}</span>
                          <span>&bull;</span>
                          <span className="font-mono">{art.kind}</span>
                          <span>&bull;</span>
                          <span>{formatBytes(art.size_bytes)}</span>
                          <span>&bull;</span>
                          <span className="text-emerald-700 dark:text-emerald-300 font-semibold">
                            {art.size_bytes > 0 ? "Generated" : "Empty"}
                          </span>
                        </div>
                      </div>
                      <a
                        href={art.download_url}
                        download={art.file_name}
                        data-testid={`pair-download-${art.kind}`}
                        className="rf-btn-primary inline-flex shrink-0 items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold"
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
    </div>
  );
};
