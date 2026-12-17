import React, { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  FileCode2,
  FileSpreadsheet,
  FolderGit2,
  GitMerge,
  Layers,
  Loader2,
  Play,
  PlusSquare,
  Sparkles,
  Square,
  Upload,
} from "lucide-react";
import type { FolderPairProposal, InspectResponse, RunMode, RunRecord } from "../api/types";
import { OnboardingWelcome } from "../components/OnboardingWelcome";
import { StatusBadge } from "../components/StatusBadge";

interface OverviewPageProps {
  runs: RunRecord[];
  totalRuns: number;
  loadingRuns: boolean;
  showOnboarding: boolean;
  canOperate: boolean;
  generatingDemo: boolean;
  proposals?: FolderPairProposal[];
  inspection?: InspectResponse | null;
  onDismissOnboarding: () => void;
  onStartValidation: () => void;
  onImportManifest: () => void;
  onReviewPairing: () => void;
  onRunDemo: () => Promise<void>;
  onOpenRun: (runId: string) => void;
  onCancelRun?: (runId: string) => Promise<void>;
  onNavigateRunsFilter: (filter: { outcome?: string; status?: string }) => void;
  onNavigateHelp: () => void;
}

function formatDurationSeconds(sec: number): string {
  const safe = Math.max(0, Math.floor(sec));
  const hrs = Math.floor(safe / 3600);
  const mins = Math.floor((safe % 3600) / 60);
  const rem = safe % 60;
  if (hrs > 0) {
    return `${String(hrs).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }
  return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

function renderModeIcon(mode: RunMode) {
  if (mode === "folder") return <FolderGit2 className="h-4 w-4 text-[#1B7A43] dark:text-emerald-400" />;
  if (mode === "manifest") return <FileCode2 className="h-4 w-4 text-[#14532D] dark:text-emerald-300" />;
  if (mode === "shards") return <Layers className="h-4 w-4 text-[#5AC48B]" />;
  return <FileSpreadsheet className="h-4 w-4 text-[#1B7A43] dark:text-emerald-400" />;
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  runs,
  totalRuns,
  loadingRuns,
  showOnboarding,
  canOperate,
  generatingDemo,
  proposals = [],
  inspection = null,
  onDismissOnboarding,
  onStartValidation,
  onImportManifest,
  onReviewPairing,
  onRunDemo,
  onOpenRun,
  onCancelRun,
  onNavigateRunsFilter,
  onNavigateHelp,
}) => {
  const [hoveredDayIdx, setHoveredDayIdx] = useState<number | null>(null);
  const [hoveredGaugeSeg, setHoveredGaugeSeg] = useState<"passed" | "failed" | "active" | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  const passedRuns = useMemo(
    () => runs.filter((r) => r.status === "SUCCEEDED" && r.outcome === "PASS"),
    [runs]
  );
  const failedRuns = useMemo(
    () => runs.filter((r) => r.outcome === "FAIL" || r.outcome === "ERROR" || r.status === "FAILED"),
    [runs]
  );
  const activeRuns = useMemo(
    () => runs.filter((r) => r.status === "RUNNING" || r.status === "QUEUED" || r.status === "CANCEL_REQUESTED"),
    [runs]
  );
  const otherCompletedOrInterrupted = useMemo(
    () => runs.filter((r) => r.status === "INTERRUPTED" || r.status === "CANCELLED"),
    [runs]
  );

  const activeRun = activeRuns[0] ?? null;

  // Tick real backend elapsed time once per second only while an execution is actively running
  useEffect(() => {
    if (!activeRun) return undefined;
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [activeRun]);

  const activeElapsedSec = useMemo(() => {
    if (!activeRun) return 0;
    const refIso = activeRun.started_at || activeRun.created_at;
    const started = Date.parse(refIso);
    if (Number.isNaN(started)) return activeRun.elapsed_seconds || 0;
    return Math.max(activeRun.elapsed_seconds || 0, Math.floor((nowMs - started) / 1000));
  }, [activeRun, nowMs]);

  // Current Sunday..Saturday (`S M T W T F S`) weekly validation activity mapped from persisted runs
  const weeklyBars = useMemo(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const sunday = new Date(today);
    sunday.setDate(today.getDate() - today.getDay());
    const days = Array.from({ length: 7 }, (_, i) => {
      const d = new Date(sunday);
      d.setDate(sunday.getDate() + i);
      const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      const dow = ["S", "M", "T", "W", "T", "F", "S"][i];
      return {
        key,
        dow,
        dateLabel: d.toLocaleDateString(undefined, { month: "short", day: "numeric" }),
        total: 0,
        passed: 0,
        failed: 0,
        matchSum: 0,
        matchCount: 0,
      };
    });
    const byKey = new Map(days.map((d) => [d.key, d]));
    for (const r of runs) {
      const ts = Date.parse(r.created_at);
      if (Number.isNaN(ts)) continue;
      const dt = new Date(ts);
      const k = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
      const bucket = byKey.get(k);
      if (!bucket) continue;
      bucket.total += 1;
      if (r.status === "SUCCEEDED" && r.outcome === "PASS") bucket.passed += 1;
      else if (r.outcome === "FAIL" || r.outcome === "ERROR" || r.status === "FAILED") bucket.failed += 1;
      if (r.status === "SUCCEEDED") {
        bucket.matchSum += r.overall_match_rate_pct;
        bucket.matchCount += 1;
      }
    }
    const maxTotal = Math.max(1, ...days.map((d) => d.total));
    return { days, maxTotal };
  }, [runs]);

  // Genuine weekly volume summary (no fabricated historical comparison)
  const weeklyTrendText = useMemo(() => {
    if (runs.length === 0) return "No persisted runs yet";
    const now = Date.now();
    const weekMs = 7 * 24 * 60 * 60 * 1000;
    let curWeek = 0;
    let prevWeek = 0;
    for (const r of runs) {
      const ts = Date.parse(r.created_at);
      if (Number.isNaN(ts)) continue;
      const age = now - ts;
      if (age <= weekMs) curWeek += 1;
      else if (age <= weekMs * 2) prevWeek += 1;
    }
    if (prevWeek > 0) {
      const delta = Math.round(((curWeek - prevWeek) / prevWeek) * 100);
      return `${delta >= 0 ? "+" : ""}${delta}% vs prior 7 days (${curWeek} runs)`;
    }
    return `${curWeek} validation(s) in last 7 days`;
  }, [runs]);

  // Genuine Attention Required alerts (real pairing review + run failures/interruptions)
  const attentionItems = useMemo(() => {
    const items: {
      id: string;
      severity: "error" | "warning";
      title: string;
      detail: string;
      actionLabel: string;
      onClick: () => void;
    }[] = [];

    const reviewPairs = proposals.filter((p) => p.status === "NEEDS_REVIEW");
    const unpairedPairs = proposals.filter((p) => p.status === "UNPAIRED");
    if (reviewPairs.length > 0 || unpairedPairs.length > 0) {
      items.push({
        id: "att-bulk-review",
        severity: "warning",
        title: `Folder batch — ${reviewPairs.length + unpairedPairs.length} pair(s) need attention`,
        detail: `${reviewPairs.length} suggested/ambiguous, ${unpairedPairs.length} unassigned source file(s)`,
        actionLabel: "Review Pairing",
        onClick: onReviewPairing,
      });
    }

    if ((inspection?.unpaired_target?.length ?? 0) > 0 && proposals.length === 0) {
      items.push({
        id: "att-orphan-targets",
        severity: "warning",
        title: `${inspection!.unpaired_target!.length} unmatched Target file(s)`,
        detail: "Assign missing pairs manually in Bulk Folder Batch setup.",
        actionLabel: "Review Pairing",
        onClick: onReviewPairing,
      });
    }

    for (const r of runs.slice(0, 12)) {
      if (r.status === "INTERRUPTED" || r.status === "FAILED" || r.outcome === "ERROR") {
        items.push({
          id: `att-err-${r.run_id}`,
          severity: "error",
          title: `${r.name} — ${r.outcome ?? r.status}`,
          detail: r.error_message || `${r.error_pairs} execution error(s)`,
          actionLabel: "Inspect Error",
          onClick: () => onOpenRun(r.run_id),
        });
      } else if (r.outcome === "FAIL" || r.total_discrepancies > 0) {
        items.push({
          id: `att-fail-${r.run_id}`,
          severity: "warning",
          title: `${r.name} — ${r.total_discrepancies.toLocaleString()} discrepancies`,
          detail: `${r.overall_match_rate_pct.toFixed(2)}% match rate • ${r.failed_pairs} failing pair(s)`,
          actionLabel: "Open Workbook",
          onClick: () => onOpenRun(r.run_id),
        });
      }
      if (items.length >= 4) break;
    }
    return items;
  }, [proposals, inspection, runs, onReviewPairing, onOpenRun]);

  // Genuine Pair Review Queue rows (from active inspection/proposals or recent runs with unpaired items)
  const queueRows = useMemo(() => {
    if (proposals.length > 0) {
      const sorted = [...proposals].sort((a, b) => {
        const rank = (s: FolderPairProposal["status"]) =>
          s === "NEEDS_REVIEW" ? 0 : s === "UNPAIRED" ? 1 : s === "MANUAL" ? 2 : 3;
        return rank(a.status) - rank(b.status);
      });
      return sorted.slice(0, 5);
    }
    return [];
  }, [proposals]);

  // Validation Outcomes 180-degree semicircular gauge math
  const completedDenominator = passedRuns.length + failedRuns.length;
  const successRatePct =
    completedDenominator > 0 ? Math.round((passedRuns.length / completedDenominator) * 100) : null;
  const activeOrOtherCount = activeRuns.length + otherCompletedOrInterrupted.length;
  const totalGaugeRuns = Math.max(1, completedDenominator + activeOrOtherCount);

  const arcLength = Math.PI * 86; // r=86 semicircle length
  const passedLen = completedDenominator + activeOrOtherCount > 0 ? (passedRuns.length / totalGaugeRuns) * arcLength : 0;
  const failedLen = completedDenominator + activeOrOtherCount > 0 ? (failedRuns.length / totalGaugeRuns) * arcLength : 0;
  const activeLen = completedDenominator + activeOrOtherCount > 0 ? (activeOrOtherCount / totalGaugeRuns) * arcLength : 0;

  return (
    <div className="space-y-5" data-testid="overview-page">
      {showOnboarding && (
        <OnboardingWelcome
          canOperate={canOperate}
          generatingDemo={generatingDemo}
          onStartValidation={onStartValidation}
          onRunDemo={onRunDemo}
          onDismiss={onDismissOnboarding}
          onOpenHelp={onNavigateHelp}
        />
      )}

      {/* Overview Header Row */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-display text-2xl font-bold tracking-tight text-[var(--rf-text)]">
            Overview
          </h2>
          <p className="text-xs text-[var(--rf-text-muted)]">
            Monitor reconciliation runs, migration quality and validation activity.
          </p>
        </div>

        {canOperate && (
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              data-testid="overview-import-manifest-btn"
              onClick={onImportManifest}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-4 py-2 text-xs font-semibold text-[var(--rf-text)] hover:border-[#1B7A43] transition-colors"
            >
              <Upload className="h-3.5 w-3.5 text-[#1B7A43] dark:text-emerald-400" aria-hidden="true" />
              Import Manifest
            </button>

            <button
              type="button"
              data-testid="overview-new-validation-btn"
              onClick={onStartValidation}
              className="rf-btn-primary inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold"
            >
              <PlusSquare className="h-3.5 w-3.5" aria-hidden="true" />
              + New Validation
            </button>
          </div>
        )}
      </div>

      {/* ROW 1 — Four Equal-Width Clickable KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {/* Card 1 — Featured Deep-Pine Hero Gradient */}
        <button
          type="button"
          data-testid="overview-kpi-total"
          onClick={() => onNavigateRunsFilter({})}
          className="rf-hero-gradient rf-card-interactive group rounded-[20px] p-5 text-left shadow-[0_14px_30px_-14px_rgba(20,83,45,0.55)]"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-emerald-100/90">Total Validations</span>
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-white text-[#14532D] transition-transform duration-200 group-hover:scale-105">
              <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
            </span>
          </div>
          <div
            className="font-display mt-3 text-3xl font-bold tabular-nums text-white"
            data-testid="overview-total-runs"
          >
            {loadingRuns && runs.length === 0 ? (
              <span className="inline-block h-8 w-14 animate-pulse rounded-lg bg-white/20" />
            ) : (
              totalRuns.toLocaleString()
            )}
          </div>
          <div className="mt-2 inline-flex items-center gap-1.5 rounded-full bg-white/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-50">
            {weeklyTrendText}
          </div>
        </button>

        {/* Card 2 — Successful Runs (Strict PASS) */}
        <button
          type="button"
          data-testid="overview-kpi-succeeded"
          onClick={() => onNavigateRunsFilter({ outcome: "PASS" })}
          className="rf-ceramic rf-card-interactive group rounded-[20px] p-5 text-left"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[var(--rf-text-secondary)]">Successful Runs</span>
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-[var(--rf-border)] bg-[var(--rf-mint-surface)] text-[#1B7A43] dark:text-emerald-300">
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
            </span>
          </div>
          <div className="font-display mt-3 text-3xl font-bold tabular-nums text-[var(--rf-text)]">
            {loadingRuns && runs.length === 0 ? (
              <span className="inline-block h-8 w-14 animate-pulse rounded-lg bg-[var(--rf-pill)]" />
            ) : (
              passedRuns.length.toLocaleString()
            )}
          </div>
          <div className="mt-2 text-[11px] text-[var(--rf-text-muted)]">
            {completedDenominator > 0
              ? `${Math.round((passedRuns.length / completedDenominator) * 100)}% pass rate across completed runs`
              : "Zero-discrepancy PASS runs"}
          </div>
        </button>

        {/* Card 3 — Failed Runs */}
        <button
          type="button"
          data-testid="overview-kpi-failed"
          onClick={() => onNavigateRunsFilter({ outcome: "FAIL" })}
          className="rf-ceramic rf-card-interactive group rounded-[20px] p-5 text-left"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[var(--rf-text-secondary)]">Failed Runs</span>
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-rose-200/80 bg-rose-50 text-[#B91C1C] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300">
              <AlertTriangle className="h-4 w-4" aria-hidden="true" />
            </span>
          </div>
          <div className="font-display mt-3 text-3xl font-bold tabular-nums text-[#B91C1C] dark:text-rose-400">
            {loadingRuns && runs.length === 0 ? (
              <span className="inline-block h-8 w-14 animate-pulse rounded-lg bg-[var(--rf-pill)]" />
            ) : (
              failedRuns.length.toLocaleString()
            )}
          </div>
          <div className="mt-2 text-[11px] text-[var(--rf-text-muted)]">
            {failedRuns.length > 0
              ? "Click to inspect failing runs"
              : "No failing runs in history"}
          </div>
        </button>

        {/* Card 4 — Active Validations */}
        <button
          type="button"
          data-testid="overview-kpi-active"
          onClick={() => onNavigateRunsFilter({ status: "RUNNING" })}
          className="rf-ceramic rf-card-interactive group rounded-[20px] p-5 text-left"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[var(--rf-text-secondary)]">Active Validations</span>
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] text-[#1B7A43] dark:text-emerald-300">
              {activeRuns.length > 0 ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Play className="h-4 w-4" aria-hidden="true" />
              )}
            </span>
          </div>
          <div className="font-display mt-3 text-3xl font-bold tabular-nums text-[var(--rf-text)]">
            {loadingRuns && runs.length === 0 ? (
              <span className="inline-block h-8 w-14 animate-pulse rounded-lg bg-[var(--rf-pill)]" />
            ) : (
              activeRuns.length.toLocaleString()
            )}
          </div>
          <div className="mt-2 text-[11px] text-[var(--rf-text-muted)]">
            Queued or executing in DuckDB pool
          </div>
        </button>
      </div>

      {/* Empty State Banner When Zero Persisted Runs Exist */}
      {!loadingRuns && totalRuns === 0 && (
        <div
          data-testid="overview-empty-state"
          className="rf-ceramic rounded-[20px] border-dashed p-7 text-center"
        >
          <Sparkles className="mx-auto h-7 w-7 text-[#1B7A43] dark:text-emerald-400" aria-hidden="true" />
          <h3 className="font-display mt-2.5 text-sm font-bold text-[var(--rf-text)]">
            No Validation Runs Recorded Yet
          </h3>
          <p className="mx-auto mt-1 max-w-lg text-xs text-[var(--rf-text-secondary)]">
            Compare your first Source and Target extracts, or load the built-in 8-feed demo to explore automatic
            pairing, drift diagnostics, and Excel reports.
          </p>
          {canOperate && (
            <div className="mt-4 flex flex-wrap justify-center gap-2.5">
              <button
                type="button"
                onClick={onStartValidation}
                className="rf-btn-primary inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold"
              >
                <PlusSquare className="h-3.5 w-3.5" />
                Start New Validation
              </button>
              <button
                type="button"
                disabled={generatingDemo}
                onClick={() => void onRunDemo()}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-4 py-2 text-xs font-semibold text-[var(--rf-text)] hover:border-[#1B7A43]"
              >
                <Sparkles className="h-3.5 w-3.5 text-[#1B7A43]" />
                Load 8-Feed Demo
              </button>
            </div>
          )}
        </div>
      )}

      {/* ROW 2+ — Asymmetric 12-Column Bento Grid (9 Cols Left / 3 Cols Right) */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 items-start">
        {/* LEFT 9-COLUMN BENTO */}
        <div className="lg:col-span-9 space-y-5">
          {/* A. Validation Analytics (7 Daily Columns: S M T W T F S) */}
          <section
            data-testid="validation-analytics-card"
            className="rf-ceramic rounded-[20px] p-5 space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-display text-sm font-bold text-[var(--rf-text)]">Validation Analytics</h3>
                <p className="text-[11px] text-[var(--rf-text-muted)]">
                  Track validation activity and reconciliation quality (last 7 days).
                </p>
              </div>
              <div className="flex items-center gap-3 text-[11px] text-[var(--rf-text-secondary)]">
                <span className="inline-flex items-center gap-1">
                  <span className="h-2.5 w-2.5 rounded-full bg-[#1B7A43] dark:bg-emerald-400" />
                  Passed
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-2.5 w-2.5 rounded-full bg-[#14532D] dark:bg-rose-500/80" />
                  Failed
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-2.5 w-2.5 rounded-full border border-[var(--rf-border-strong)] rf-hatch" />
                  Idle Day
                </span>
              </div>
            </div>

            <div className="relative grid grid-cols-7 gap-3 pt-2">
              {weeklyBars.days.map((day, idx) => {
                const barHeightPct =
                  day.total > 0 ? Math.max(20, Math.round((day.total / weeklyBars.maxTotal) * 100)) : 82;
                const passShare = day.total > 0 ? Math.round((day.passed / day.total) * 100) : 0;
                const failShare = day.total > 0 ? Math.round((day.failed / day.total) * 100) : 0;
                const isHovered = hoveredDayIdx === idx;
                const avgMatch =
                  day.matchCount > 0 ? `${(day.matchSum / day.matchCount).toFixed(1)}%` : "N/A";

                return (
                  <div
                    key={day.key}
                    className="relative flex flex-col items-center gap-2"
                    onMouseEnter={() => setHoveredDayIdx(idx)}
                    onMouseLeave={() => setHoveredDayIdx(null)}
                  >
                    {isHovered && (
                      <div
                        data-testid={`analytics-tooltip-${idx}`}
                        className="pointer-events-none absolute -top-2 z-20 -translate-y-full whitespace-nowrap rounded-xl border border-[var(--rf-border-strong)] bg-[#071D11] px-2.5 py-1.5 text-[10px] text-white shadow-lg"
                      >
                        <div className="font-semibold text-[#5AC48B]">{day.dateLabel}</div>
                        <div className="tabular-nums">
                          {day.total} run(s) • {day.passed} pass / {day.failed} fail
                        </div>
                        <div className="tabular-nums text-emerald-100/80">Avg match: {avgMatch}</div>
                      </div>
                    )}

                    <div className="flex h-36 w-full max-w-[44px] items-end justify-center">
                      {day.total === 0 ? (
                        <div
                          aria-label={`${day.dateLabel}: 0 runs`}
                          className="rf-hatch w-full rounded-[14px] border border-[var(--rf-border)]"
                          style={{ height: `${barHeightPct}%` }}
                        />
                      ) : (
                        <div
                          aria-label={`${day.dateLabel}: ${day.total} run(s)`}
                          className="flex w-full flex-col justify-end overflow-hidden rounded-[14px] bg-[#5AC48B]/40 transition-all duration-300"
                          style={{ height: `${barHeightPct}%` }}
                        >
                          {failShare > 0 && (
                            <div
                              className="w-full bg-[#14532D] dark:bg-rose-500/80"
                              style={{ height: `${failShare}%` }}
                            />
                          )}
                          {passShare > 0 && (
                            <div
                              className="w-full bg-[#1B7A43] dark:bg-emerald-400"
                              style={{ height: `${passShare}%` }}
                            />
                          )}
                        </div>
                      )}
                    </div>

                    <div className="text-center">
                      <div className="text-xs font-bold text-[var(--rf-text-secondary)]">{day.dow}</div>
                      <div className="font-mono text-[10px] tabular-nums text-[var(--rf-text-muted)]">
                        {day.total > 0 ? day.total : "0"}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* MIDDLE SPLIT: Attention Required & Validation Outcomes Semicircular Gauge */}
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            {/* B. Attention Required */}
            <section
              data-testid="attention-required-card"
              className="rf-ceramic rounded-[20px] p-5 flex flex-col justify-between space-y-3"
            >
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="font-display text-sm font-bold text-[var(--rf-text)]">Attention Required</h3>
                  <p className="text-[11px] text-[var(--rf-text-muted)]">
                    Active anomalies, review pairs, and execution alerts
                  </p>
                </div>
                <span className="rounded-full border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-2.5 py-0.5 font-mono text-[11px] font-semibold tabular-nums text-[var(--rf-text-secondary)]">
                  {attentionItems.length}
                </span>
              </div>

              {attentionItems.length === 0 ? (
                <div className="flex flex-1 items-center justify-center rounded-2xl border border-dashed border-[var(--rf-border-strong)] bg-[var(--rf-surface-muted)]/60 p-5 text-center text-xs text-[var(--rf-text-secondary)]">
                  All caught up. No pending validation issues.
                </div>
              ) : (
                <ul className="space-y-2">
                  {attentionItems.map((item) => (
                    <li
                      key={item.id}
                      className="flex items-start justify-between gap-2.5 rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3 text-xs"
                    >
                      <div className="flex items-start gap-2 min-w-0">
                        <AlertTriangle
                          className={`mt-0.5 h-4 w-4 shrink-0 ${
                            item.severity === "error" ? "text-[#B91C1C]" : "text-[#B45309]"
                          }`}
                          aria-hidden="true"
                        />
                        <div className="min-w-0">
                          <div className="font-semibold text-[var(--rf-text)] truncate">{item.title}</div>
                          <div className="text-[11px] text-[var(--rf-text-muted)] truncate">{item.detail}</div>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={item.onClick}
                        className="shrink-0 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-3 py-1 text-[11px] font-semibold text-[#1B7A43] dark:text-emerald-300 hover:bg-[var(--rf-mint-surface)] transition-colors"
                      >
                        {item.actionLabel}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* D. Validation Outcomes — 180° Semicircular Gauge */}
            <section
              data-testid="validation-outcomes-gauge"
              className="rf-ceramic rounded-[20px] p-5 flex flex-col justify-between space-y-3"
            >
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="font-display text-sm font-bold text-[var(--rf-text)]">Validation Outcomes</h3>
                  <p className="text-[11px] text-[var(--rf-text-muted)]">
                    Succeeded &divide; (Succeeded + Failed) completed runs
                  </p>
                </div>
              </div>

              <div className="relative mx-auto flex w-full max-w-[240px] flex-col items-center pt-1">
                <svg viewBox="0 0 210 120" className="w-full overflow-visible" aria-hidden="true">
                  <defs>
                    <pattern id="rfGaugeHatch" width="8" height="8" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
                      <line x1="0" y1="0" x2="0" y2="8" stroke="var(--rf-border-strong)" strokeWidth="3" />
                    </pattern>
                  </defs>
                  {/* Base Background Semicircle Track */}
                  <path
                    d="M 19 102 A 86 86 0 0 1 191 102"
                    fill="none"
                    stroke="var(--rf-pill)"
                    strokeWidth="20"
                    strokeLinecap="round"
                  />

                  {/* Segment 1: Passed */}
                  {passedLen > 0 && (
                    <path
                      d="M 19 102 A 86 86 0 0 1 191 102"
                      fill="none"
                      stroke="#1B7A43"
                      strokeWidth={hoveredGaugeSeg === "passed" ? "23" : "20"}
                      strokeLinecap="butt"
                      strokeDasharray={`${passedLen} ${arcLength * 2}`}
                      strokeDashoffset={0}
                      className="transition-all duration-300"
                    />
                  )}

                  {/* Segment 2: Failed */}
                  {failedLen > 0 && (
                    <path
                      d="M 19 102 A 86 86 0 0 1 191 102"
                      fill="none"
                      stroke="#14532D"
                      strokeWidth={hoveredGaugeSeg === "failed" ? "23" : "20"}
                      strokeLinecap="butt"
                      strokeDasharray={`${failedLen} ${arcLength * 2}`}
                      strokeDashoffset={-passedLen}
                      className="transition-all duration-300"
                    />
                  )}

                  {/* Segment 3: Active / Interrupted (Hatched Neutral) */}
                  {activeLen > 0 && (
                    <path
                      d="M 19 102 A 86 86 0 0 1 191 102"
                      fill="none"
                      stroke="url(#rfGaugeHatch)"
                      strokeWidth={hoveredGaugeSeg === "active" ? "23" : "20"}
                      strokeLinecap="butt"
                      strokeDasharray={`${activeLen} ${arcLength * 2}`}
                      strokeDashoffset={-(passedLen + failedLen)}
                      className="transition-all duration-300"
                    />
                  )}
                </svg>

                <div className="absolute bottom-1 flex flex-col items-center text-center">
                  <div
                    className="font-display text-3xl font-bold tabular-nums text-[var(--rf-text)]"
                    data-testid="validation-outcomes-rate"
                  >
                    {successRatePct !== null ? `${successRatePct}%` : "—"}
                  </div>
                  <div className="text-[11px] font-semibold text-[#1B7A43] dark:text-emerald-400">
                    Success Rate
                  </div>
                  <div className="text-[10px] tabular-nums text-[var(--rf-text-muted)]">
                    {completedDenominator} completed run(s)
                  </div>
                </div>
              </div>

              {/* Interactive Gauge Legend */}
              <div className="grid grid-cols-3 gap-1.5 pt-1 text-[11px]">
                <button
                  type="button"
                  onMouseEnter={() => setHoveredGaugeSeg("passed")}
                  onMouseLeave={() => setHoveredGaugeSeg(null)}
                  onClick={() => onNavigateRunsFilter({ outcome: "PASS" })}
                  className="flex items-center justify-center gap-1 rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-2 py-1 hover:border-[#1B7A43] transition-colors"
                >
                  <span className="h-2 w-2 rounded-full bg-[#1B7A43]" />
                  <span className="font-medium">Passed ({passedRuns.length})</span>
                </button>
                <button
                  type="button"
                  onMouseEnter={() => setHoveredGaugeSeg("failed")}
                  onMouseLeave={() => setHoveredGaugeSeg(null)}
                  onClick={() => onNavigateRunsFilter({ outcome: "FAIL" })}
                  className="flex items-center justify-center gap-1 rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-2 py-1 hover:border-[#14532D] transition-colors"
                >
                  <span className="h-2 w-2 rounded-full bg-[#14532D]" />
                  <span className="font-medium">Failed ({failedRuns.length})</span>
                </button>
                <button
                  type="button"
                  onMouseEnter={() => setHoveredGaugeSeg("active")}
                  onMouseLeave={() => setHoveredGaugeSeg(null)}
                  onClick={() => onNavigateRunsFilter({ status: "RUNNING" })}
                  className="flex items-center justify-center gap-1 rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-2 py-1 hover:border-[var(--rf-border-strong)] transition-colors"
                >
                  <span className="h-2 w-2 rounded-full border border-[var(--rf-border-strong)] rf-hatch" />
                  <span className="font-medium">Active ({activeOrOtherCount})</span>
                </button>
              </div>
            </section>
          </div>

          {/* C. Pair Review Queue */}
          <section
            data-testid="pair-review-queue-card"
            className="rf-ceramic rounded-[20px] p-5 space-y-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-display text-sm font-bold text-[var(--rf-text)]">Pair Review Queue</h3>
                <p className="text-[11px] text-[var(--rf-text-muted)]">
                  Source–target file associations requiring inspection or manual confirmation
                </p>
              </div>
              <button
                type="button"
                onClick={onReviewPairing}
                className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-muted)] px-3 py-1 text-xs font-semibold text-[#1B7A43] dark:text-emerald-300 hover:bg-[var(--rf-mint-surface)] transition-colors"
              >
                <GitMerge className="h-3.5 w-3.5" />
                Open Pair Inspector
              </button>
            </div>

            {queueRows.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[var(--rf-border-strong)] bg-[var(--rf-surface-muted)]/60 p-5 text-center text-xs text-[var(--rf-text-muted)]">
                No file pairs currently queued for manual review. Inspect a Bulk Folder Batch in New Validation to
                preview or override source–target mappings.
              </div>
            ) : (
              <div className="divide-y divide-[var(--rf-border)] rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-surface)] overflow-hidden">
                {queueRows.map((row) => (
                  <button
                    key={row.pair_id}
                    type="button"
                    onClick={onReviewPairing}
                    className="flex w-full flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-left text-xs hover:bg-[var(--rf-surface-muted)] transition-colors"
                  >
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px] font-semibold text-[var(--rf-text)]">
                        <span className="truncate">{row.source_name}</span>
                        <span className="text-[var(--rf-text-muted)]">&rarr;</span>
                        <span className={`truncate ${!row.target_name ? "italic text-[#B45309]" : ""}`}>
                          {row.target_name || "Not Assigned"}
                        </span>
                      </div>
                      <div className="text-[11px] text-[var(--rf-text-muted)] truncate">
                        {row.feed_name} &bull; {row.reason}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      <StatusBadge
                        status={
                          row.status === "AUTO_PAIRED"
                            ? "MATCH"
                            : row.status === "MANUAL"
                            ? "MANUAL"
                            : row.status
                        }
                      />
                      <span className="text-[11px] font-semibold text-[#1B7A43] dark:text-emerald-300">
                        Review
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* RIGHT 3-COLUMN BENTO */}
        <div className="lg:col-span-3 space-y-5">
          {/* A. Recent Validation Runs (Top 5 Persisted) */}
          <section
            data-testid="recent-runs-card"
            className="rf-ceramic rounded-[20px] p-4 space-y-3"
          >
            <div className="flex items-center justify-between">
              <h3 className="font-display text-sm font-bold text-[var(--rf-text)]">Recent Validation Runs</h3>
              <button
                type="button"
                data-testid="overview-view-all-runs-btn"
                onClick={() => onNavigateRunsFilter({})}
                className="text-[11px] font-semibold text-[#1B7A43] dark:text-emerald-400 hover:underline"
              >
                View All
              </button>
            </div>

            {runs.length === 0 ? (
              <p className="py-4 text-center text-xs text-[var(--rf-text-muted)]">
                No runs executed yet. Start a validation to track history here.
              </p>
            ) : (
              <ul className="space-y-2">
                {runs.slice(0, 5).map((r) => (
                  <li key={r.run_id}>
                    <button
                      type="button"
                      onClick={() => onOpenRun(r.run_id)}
                      className="flex w-full items-start gap-2.5 rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)]/60 p-2.5 text-left hover:border-[#1B7A43]/40 hover:bg-[var(--rf-mint-surface)]/40 transition-colors"
                    >
                      <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[var(--rf-surface)] border border-[var(--rf-border)]">
                        {renderModeIcon(r.mode)}
                      </div>
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex items-center justify-between gap-1">
                          <span className="truncate text-xs font-semibold text-[var(--rf-text)]">{r.name}</span>
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-1 text-[10px] text-[var(--rf-text-muted)]">
                          <span className="font-mono tabular-nums">
                            {r.total_pairs} pair(s) &bull; {r.overall_match_rate_pct.toFixed(1)}%
                          </span>
                          <StatusBadge status={r.outcome ?? r.status} />
                        </div>
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* B. Active Validation — Dark Deep-Forest Sculptural Card (#071D11) */}
          <section
            data-testid="active-validation-card"
            className="rf-forest-card relative overflow-hidden rounded-[22px] p-5 space-y-4"
          >
            {/* Restrained static emerald topographic curve backdrop */}
            <svg
              viewBox="0 0 280 180"
              aria-hidden="true"
              className="pointer-events-none absolute -right-8 -top-6 h-44 w-56 opacity-25"
            >
              <path
                d="M10 150 C 70 40, 160 150, 270 30"
                stroke="#5AC48B"
                strokeWidth="12"
                fill="none"
                strokeLinecap="round"
              />
              <path
                d="M40 175 C 110 80, 190 165, 285 60"
                stroke="#1B7A43"
                strokeWidth="7"
                fill="none"
                strokeLinecap="round"
              />
            </svg>

            <div className="relative flex items-center justify-between">
              <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-200">
                <Activity className="h-4 w-4 text-[#5AC48B]" aria-hidden="true" />
                <span>Active Validation</span>
              </div>
              {activeRun && (
                <span className="rounded-full bg-[#1B7A43]/60 px-2 py-0.5 font-mono text-[10px] font-semibold text-emerald-100">
                  {activeRun.status}
                </span>
              )}
            </div>

            {activeRun ? (
              <div className="relative space-y-3">
                <div>
                  <div className="truncate text-sm font-bold text-white">{activeRun.name}</div>
                  <div className="mt-0.5 font-mono text-[11px] text-emerald-100/75 tabular-nums">
                    Pair {Math.min(activeRun.completed_pairs + 1, Math.max(1, activeRun.total_pairs))} /{" "}
                    {activeRun.total_pairs} &bull; {activeRun.mode.toUpperCase()}
                  </div>
                </div>

                <div className="font-display text-3xl font-bold tabular-nums tracking-tight text-white">
                  {formatDurationSeconds(activeElapsedSec)}
                </div>

                {activeRun.total_pairs > 0 && (
                  <div className="space-y-1">
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/15">
                      <div
                        className="h-full rounded-full bg-[#5AC48B] transition-all duration-300"
                        style={{
                          width: `${Math.min(
                            100,
                            Math.round((activeRun.completed_pairs / activeRun.total_pairs) * 100)
                          )}%`,
                        }}
                      />
                    </div>
                    <div className="text-right font-mono text-[10px] text-emerald-100/75 tabular-nums">
                      {Math.round((activeRun.completed_pairs / activeRun.total_pairs) * 100)}% completed
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => onOpenRun(activeRun.run_id)}
                    className="inline-flex flex-1 items-center justify-center gap-1 rounded-full bg-[#1B7A43] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1F7A46]"
                  >
                    Open Run
                  </button>
                  {canOperate && onCancelRun && (
                    <button
                      type="button"
                      disabled={cancellingId === activeRun.run_id}
                      onClick={async () => {
                        setCancellingId(activeRun.run_id);
                        try {
                          await onCancelRun(activeRun.run_id);
                        } finally {
                          setCancellingId(null);
                        }
                      }}
                      aria-label="Cancel active run"
                      className="inline-flex items-center justify-center rounded-full bg-rose-600/90 p-2 text-white hover:bg-rose-600 disabled:opacity-50"
                    >
                      <Square className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <div className="relative space-y-3">
                <p className="text-xs text-emerald-100/80">No validation currently running.</p>
                <div className="font-display text-2xl font-bold tabular-nums text-emerald-100/40">00:00</div>
                {canOperate && (
                  <button
                    type="button"
                    onClick={onStartValidation}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-full bg-[#1B7A43] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1F7A46] transition-colors"
                  >
                    <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    Start New Validation
                  </button>
                )}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
};
