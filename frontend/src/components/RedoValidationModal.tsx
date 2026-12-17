import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, FileEdit, Loader2, RotateCcw, SlidersHorizontal, X } from "lucide-react";
import { HelpContextLink } from "./HelpContextLink";
import { apiClient, ApiError } from "../api/client";
import type { RerunPreflightResponse, RunRecord } from "../api/types";

interface RedoValidationModalProps {
  runId: string | null;
  onClose: () => void;
  onStartedFresh: (run: RunRecord, reservedTab?: Window | null) => void;
  onReviewConfig: (preflight: RerunPreflightResponse, proposedName: string) => void;
}

export const RedoValidationModal: React.FC<RedoValidationModalProps> = ({
  runId,
  onClose,
  onStartedFresh,
  onReviewConfig,
}) => {
  const [loading, setLoading] = useState(false);
  const [preflight, setPreflight] = useState<RerunPreflightResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [customName, setCustomName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [idemKey, setIdemKey] = useState("");

  useEffect(() => {
    if (!runId) {
      setPreflight(null);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setPreflight(null);
    setIdemKey(`redo-${runId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);

    apiClient
      .getRerunPreflight(runId)
      .then((res) => {
        if (cancelled) return;
        setPreflight(res);
        setCustomName(`${res.original_run.name} (Rerun)`);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.message : "Failed to inspect inputs for re-validation.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [runId]);

  if (!runId) return null;

  const handleStartFresh = async () => {
    if (!preflight || !preflight.can_start_directly || submitting) return;
    setSubmitting(true);
    setError(null);
    let reservedTab: Window | null = null;
    try {
      reservedTab = window.open("", "_blank");
      if (reservedTab) {
        try {
          reservedTab.opener = null;
          reservedTab.document.title = "Starting Fresh Validation — ReconForge";
          reservedTab.document.body.innerHTML =
            '<p style="font-family:system-ui,sans-serif;padding:32px;color:#17251D;">Starting ReconForge fresh validation run...</p>';
        } catch {
          // Ignore storage/opener sandbox restrictions
        }
      }
    } catch {
      reservedTab = null;
    }

    try {
      const res = await apiClient.rerunValidation(preflight.original_run.run_id, {
        name: customName.trim() || `${preflight.original_run.name} (Rerun)`,
        idempotency_key: idemKey,
      });
      onStartedFresh(res.run, reservedTab);
    } catch (err) {
      if (reservedTab && !reservedTab.closed) {
        try {
          reservedTab.close();
        } catch {
          // Ignore close failures
        }
      }
      setError(err instanceof ApiError ? err.message : "Could not start fresh validation.");
    } finally {
      setSubmitting(false);
    }
  };

  const snapRules = preflight?.config_snapshot.rules;
  const changeList: string[] = preflight
    ? [
        ...preflight.changes.modified_inputs.map((f) => `Modified file content: ${f}`),
        ...preflight.changes.added_files.map((f) => `New file added: ${f}`),
        ...preflight.changes.removed_files.map((f) => `File no longer paired/included: ${f}`),
        ...preflight.changes.missing_inputs.map((f) => `Missing input file: ${f}`),
      ]
    : [];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="redo-modal-title"
      data-testid="redo-validation-modal"
    >
      <div className="w-full max-w-2xl rounded-[22px] border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] text-[var(--rf-text)] shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-[var(--rf-border)] px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-300">
              <RotateCcw className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 id="redo-modal-title" className="text-lg font-semibold text-[var(--rf-text)]">
                  Redo this validation?
                </h2>
                <HelpContextLink
                  moduleId="module-e"
                  searchHint="redo validation"
                  compact
                  testId="ctx-help-redo-modal"
                />
              </div>
              <p className="text-xs text-[var(--rf-text-secondary)]">
                Executes a brand-new isolated validation run. Original run{" "}
                <span className="font-mono">{runId}</span> stays immutable.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close redo dialog"
            className="rounded-lg p-1.5 text-[var(--rf-text-secondary)] hover:bg-[var(--rf-pill)] hover:text-[var(--rf-text)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[70vh] overflow-y-auto px-6 py-5 space-y-4">
          {loading && (
            <div className="flex items-center gap-3 rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-4 py-6 text-sm text-[var(--rf-text-secondary)]">
              <Loader2 className="h-5 w-5 animate-spin text-[#1B7A43]" />
              Checking source/target accessibility, SHA-256 input checksums, and current folder pairings...
            </div>
          )}

          {error && (
            <div
              className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900/50 dark:bg-rose-950/40 dark:text-rose-200"
              data-testid="redo-modal-error"
            >
              {error}
            </div>
          )}

          {preflight && !loading && (
            <>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3.5">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--rf-text-secondary)]">
                    Original Run & Mode
                  </div>
                  <div className="mt-1 text-sm font-semibold text-[var(--rf-text)]">
                    {preflight.original_run.name}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-2 text-xs text-[var(--rf-text-secondary)]">
                    <span className="rounded bg-[var(--rf-surface)] px-2 py-0.5 font-mono uppercase border border-[var(--rf-border)]">
                      {preflight.config_snapshot.mode}
                    </span>
                    <span className="rounded bg-[var(--rf-surface)] px-2 py-0.5 font-mono border border-[var(--rf-border)]">
                      Pairs: {preflight.original_run.total_pairs}
                    </span>
                    <span
                      className="truncate max-w-[180px]"
                      title={`${preflight.original_run.source_desc} vs ${preflight.original_run.target_desc}`}
                    >
                      {preflight.original_run.source_desc} ↔ {preflight.original_run.target_desc}
                    </span>
                  </div>
                </div>

                <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3.5">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--rf-text-secondary)]">
                    Frozen Configuration Snapshot
                  </div>
                  <div className="mt-1 text-xs text-[var(--rf-text)] space-y-1">
                    <div>
                      Keys:{" "}
                      <span className="font-mono">
                        {snapRules?.key_columns?.length
                          ? snapRules.key_columns.join(", ")
                          : "Auto-discover"}
                      </span>
                    </div>
                    <div>
                      Abs tol: <span className="font-mono">{snapRules?.abs_tol ?? 0}</span> · Duplicates:{" "}
                      <span className="font-mono">{snapRules?.dup_mode ?? "first"}</span>
                    </div>
                  </div>
                </div>
              </div>

              <div>
                <label
                  htmlFor="redo-run-name-input"
                  className="block text-xs font-medium text-[var(--rf-text-secondary)] mb-1.5"
                >
                  New Validation Run Name
                </label>
                <input
                  id="redo-run-name-input"
                  data-testid="redo-run-name-input"
                  type="text"
                  value={customName}
                  onChange={(e) => setCustomName(e.target.value)}
                  className="w-full rounded-xl border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-3.5 py-2 text-sm text-[var(--rf-text)] focus:border-[#1B7A43] focus:outline-none"
                />
              </div>

              {preflight.blockers.length > 0 && (
                <div
                  className="rounded-xl border border-rose-200 bg-rose-50 p-4 dark:border-rose-900/50 dark:bg-rose-950/40"
                  data-testid="redo-blockers-alert"
                >
                  <div className="flex items-center gap-2 text-sm font-semibold text-rose-800 dark:text-rose-200">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    Direct re-run blocked
                  </div>
                  <ul className="mt-2 list-disc pl-5 space-y-1 text-xs text-rose-700 dark:text-rose-300">
                    {preflight.blockers.map((b, i) => (
                      <li key={i}>{b}</li>
                    ))}
                  </ul>
                </div>
              )}

              {preflight.blockers.length === 0 && !preflight.inputs_changed && (
                <div
                  className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 text-emerald-950 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200"
                  data-testid="redo-identical-inputs-banner"
                >
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-600" />
                  <div className="text-xs leading-relaxed">
                    <strong>Identical inputs verified:</strong> Current input file checksums and pairings match{" "}
                    <span className="font-mono">{preflight.original_run.run_id}</span>. Starting fresh will recompute
                    everything from scratch with new artifact outputs.
                  </div>
                </div>
              )}

              {(preflight.inputs_changed || preflight.requires_review) && (
                <div
                  className="rounded-xl border border-amber-200 bg-amber-50/80 p-4 text-amber-950 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200"
                  data-testid="redo-changes-banner"
                >
                  <div className="flex items-center gap-2 text-sm font-semibold">
                    <FileEdit className="h-4 w-4 shrink-0 text-amber-700 dark:text-amber-300" />
                    {preflight.pairing_changed || preflight.requires_review
                      ? "Folder pairing or structure changed — review recommended"
                      : "Input file changes detected since original run"}
                  </div>
                  {changeList.length > 0 && (
                    <ul className="mt-2 space-y-1 text-xs">
                      {changeList.map((desc, idx) => (
                        <li key={idx} className="flex items-start gap-2">
                          <span className="mt-1 h-1.5 w-1.5 rounded-full bg-amber-600 shrink-0" />
                          <span>{desc}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {preflight.requires_review && preflight.blockers.length === 0 && (
                    <p className="mt-2 text-xs opacity-90">
                      Click <strong>Review Configuration</strong> below to verify discovered pairings and rules before running.
                    </p>
                  )}
                </div>
              )}
            </>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2.5 border-t border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            data-testid="redo-cancel-btn"
            className="rounded-xl border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-4 py-2 text-xs font-medium text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
          >
            Cancel
          </button>

          {preflight && (
            <button
              type="button"
              onClick={() => onReviewConfig(preflight, customName.trim() || `${preflight.original_run.name} (Rerun)`)}
              disabled={loading || submitting}
              data-testid="redo-review-config-btn"
              className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-4 py-2 text-xs font-medium text-[var(--rf-text)] hover:bg-[var(--rf-pill)] disabled:opacity-50"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              Review Configuration
            </button>
          )}

          <button
            type="button"
            onClick={handleStartFresh}
            disabled={loading || submitting || !preflight?.can_start_directly}
            data-testid="redo-start-fresh-btn"
            className="rf-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold shadow-sm disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />}
            Start Fresh Validation
          </button>
        </div>
      </div>
    </div>
  );
};
