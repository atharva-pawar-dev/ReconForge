import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileCheck2,
  FolderOpen,
  Info,
  Layers,
  Loader2,
  Play,
  PlayCircle,
  RefreshCw,
  Search,
  Sliders,
} from "lucide-react";
import { apiClient, ApiError } from "../api/client";
import type {
  FileInspection,
  FolderPairProposal,
  InspectResponse,
  RuleSettings,
  RunMode,
} from "../api/types";
import { FileBrowserModal } from "../components/FileBrowserModal";
import { HelpContextLink } from "../components/HelpContextLink";
import { StatusBadge } from "../components/StatusBadge";
import { formatBytes, parseCsvTokens, validateOneToOnePairs } from "../utils/validation";

interface JobSetupPageProps {
  mode: RunMode;
  setMode: (m: RunMode) => void;
  runName: string;
  setRunName: (s: string) => void;
  sourcePath: string;
  setSourcePath: (s: string) => void;
  targetPath: string;
  setTargetPath: (s: string) => void;
  manifestPath: string;
  setManifestPath: (s: string) => void;
  rules: RuleSettings;
  setRules: React.Dispatch<React.SetStateAction<RuleSettings>>;
  inspection: InspectResponse | null;
  proposals: FolderPairProposal[];
  setProposals: React.Dispatch<React.SetStateAction<FolderPairProposal[]>>;
  inspecting: boolean;
  launching: boolean;
  error: string | null;
  onInspect: () => Promise<void>;
  onOpenRuleStudio: () => void;
  onLaunchRun: () => Promise<void>;
  draftId?: string;
  initialWizardStep?: number;
  rerunOfRunId?: string | null;
  onStartFreshDraft?: () => void;
  nativePickerAvailable?: boolean;
  onOpenTutorialChapter?: (chapterId: string) => void;
}

const MODE_CARDS: { id: RunMode; label: string; sub: string; useCase: string }[] = [
  {
    id: "single",
    label: "Single File Pair",
    sub: "Compare one Source file against one Target file",
    useCase: "Best for ad-hoc table sign-off or migrating a single export.",
  },
  {
    id: "folder",
    label: "Bulk Folder Batch",
    sub: "Compare multiple datasets across two folders",
    useCase: "Best for full schema drops with prefixes, UUIDs, or manual 1-to-1 mapping.",
  },
  {
    id: "manifest",
    label: "Manifest File",
    sub: "Execute a predefined collection of validation jobs",
    useCase: "Best for repeatable YAML, JSON, or CSV test schedules with per-feed rules.",
  },
  {
    id: "shards",
    label: "Multi-Shard Merge",
    sub: "Combine partitioned files before validation",
    useCase: "Best for Spark/Hive/partitioned directories or globs (part_*.csv).",
  },
];

const JOURNEY_STEPS = [
  { num: 1, label: "Choose Type" },
  { num: 2, label: "Select Inputs" },
  { num: 3, label: "Inspect & Pair" },
  { num: 4, label: "Configure Rules" },
  { num: 5, label: "Review & Start" },
] as const;

const WIZARD_STEP_STORAGE_KEY = "reconforge_wizard_step";

function readInitialWizardStep(): number {
  try {
    const raw = window.sessionStorage.getItem(WIZARD_STEP_STORAGE_KEY);
    if (!raw) return 1;
    const parsed = Number.parseInt(raw, 10);
    if (Number.isNaN(parsed)) return 1;
    return Math.min(5, Math.max(1, parsed));
  } catch {
    return 1;
  }
}

const FileMetaCard: React.FC<{ title: string; roleHint: string; meta: FileInspection }> = ({
  title,
  roleHint,
  meta,
}) => (
  <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
    <div className="flex items-start justify-between gap-2 border-b border-slate-100 pb-2.5 dark:border-slate-800">
      <div>
        <div className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200">{title}</div>
        <div className="text-[11px] text-slate-500 dark:text-slate-400">{roleHint}</div>
      </div>
      <span className="font-mono text-xs font-semibold text-slate-600 dark:text-slate-300 tabular-nums">
        {formatBytes(meta.size_bytes)} &bull; {meta.column_count} cols
      </span>
    </div>

    <div className="mt-3 grid grid-cols-2 gap-2.5 text-xs">
      <div>
        <span className="text-slate-500 dark:text-slate-400">Detected Format:</span>{" "}
        <strong className="font-mono">
          {meta.detected_format}
          {meta.compression ? ` (${meta.compression})` : ""}
        </strong>
      </div>
      <div>
        <span className="text-slate-500 dark:text-slate-400">Encoding:</span>{" "}
        <strong className="font-mono">{meta.encoding}</strong>{" "}
        <span className="text-[11px] text-slate-400">({meta.encoding_method})</span>
      </div>
      <div>
        <span className="text-slate-500 dark:text-slate-400">Delimiter:</span>{" "}
        <strong className="font-mono">
          {meta.delimiter === "\t" ? "TAB (\\t)" : meta.delimiter ? `"${meta.delimiter}"` : "N/A"}
        </strong>
      </div>
      <div>
        <span className="text-slate-500 dark:text-slate-400">Header Row:</span>{" "}
        <strong>{meta.has_header ? "Detected" : "Headerless"}</strong>{" "}
        <span className="text-slate-400 tabular-nums">({Math.round(meta.header_confidence * 100)}% conf)</span>
      </div>
      <div>
        <span className="text-slate-500 dark:text-slate-400">Row Count:</span>{" "}
        <strong className="font-mono tabular-nums">
          {meta.row_count_exact !== null
            ? `${meta.row_count_exact.toLocaleString()} (exact)`
            : meta.row_count_estimate !== null
            ? `~${meta.row_count_estimate.toLocaleString()} (est)`
            : "Streamed on run"}
        </strong>
      </div>
      <div>
        <span className="text-slate-500 dark:text-slate-400">Schema Fingerprint:</span>{" "}
        <code className="text-[11px]">{meta.schema_fingerprint}</code>
      </div>
    </div>

    {meta.warnings.length > 0 && (
      <div className="mt-3 rounded border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
        {meta.warnings.map((w, i) => (
          <div key={i} className="flex items-start gap-1.5">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{w}</span>
          </div>
        ))}
      </div>
    )}

    {meta.preview_rows.length > 0 && (
      <div className="mt-3 overflow-x-auto rounded border border-slate-200 dark:border-slate-800">
        <table className="w-full text-left text-[11px] font-mono">
          <thead className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
            <tr>
              {meta.columns.slice(0, 8).map((c) => (
                <th key={c.canonical_name} className="px-2 py-1 whitespace-nowrap">
                  {c.name} <span className="font-normal text-slate-400">({c.inferred_type})</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {meta.preview_rows.slice(0, 4).map((r, idx) => (
              <tr key={idx}>
                {meta.columns.slice(0, 8).map((c) => (
                  <td key={c.canonical_name} className="px-2 py-1 truncate max-w-[160px]">
                    {r[c.canonical_name] ?? ""}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )}
  </div>
);

export const JobSetupPage: React.FC<JobSetupPageProps> = ({
  mode,
  setMode,
  runName,
  setRunName,
  sourcePath,
  setSourcePath,
  targetPath,
  setTargetPath,
  manifestPath,
  setManifestPath,
  rules,
  setRules,
  inspection,
  proposals,
  setProposals,
  inspecting,
  launching,
  error,
  onInspect,
  onOpenRuleStudio,
  onLaunchRun,
  draftId,
  initialWizardStep,
  rerunOfRunId,
  onStartFreshDraft,
  nativePickerAvailable = true,
  onOpenTutorialChapter,
}) => {
  const [browserTarget, setBrowserTarget] = useState<null | "src" | "tgt" | "manifest">(null);
  const [pickerBusy, setPickerBusy] = useState<null | "src" | "tgt" | "manifest">(null);
  const [pickerNotice, setPickerNotice] = useState<string | null>(null);
  const [ackPartialExclusion, setAckPartialExclusion] = useState<boolean>(false);
  const [wizardStep, setWizardStep] = useState<number>(() =>
    initialWizardStep ? Math.min(5, Math.max(1, initialWizardStep)) : readInitialWizardStep()
  );
  const prevDraftIdRef = useRef<string | undefined>(draftId);

  useEffect(() => {
    if (!draftId || prevDraftIdRef.current === draftId) return;
    prevDraftIdRef.current = draftId;
    setBrowserTarget(null);
    setPickerBusy(null);
    setPickerNotice(null);
    setAckPartialExclusion(false);
    const targetStep = initialWizardStep ? Math.min(5, Math.max(1, initialWizardStep)) : 1;
    setWizardStep(targetStep);
    try {
      window.sessionStorage.setItem(WIZARD_STEP_STORAGE_KEY, String(targetStep));
    } catch {
      // Ignore storage errors
    }
  }, [draftId, initialWizardStep]);

  const updateWizardStep = (nextStep: number) => {
    const clamped = Math.min(5, Math.max(1, nextStep));
    setWizardStep(clamped);
    try {
      window.sessionStorage.setItem(WIZARD_STEP_STORAGE_KEY, String(clamped));
    } catch {
      // Ignore storage failures in restricted contexts
    }
    const targetEl = document.querySelector(`[data-testid="wizard-section-${clamped}"]`);
    if (targetEl && typeof targetEl.scrollIntoView === "function") {
      targetEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  };

  const handleBrowse = async (
    targetSlot: "src" | "tgt" | "manifest",
    overrideKind?: "file" | "directory"
  ) => {
    setPickerNotice(null);
    const kind: "file" | "directory" =
      overrideKind ?? (mode === "folder" || mode === "shards" ? "directory" : "file");
    const filterPreset = targetSlot === "manifest" ? "manifest" : kind === "directory" ? "any" : "data";
    const initialPath =
      targetSlot === "src" ? sourcePath : targetSlot === "tgt" ? targetPath : manifestPath;
    const dialogTitle =
      targetSlot === "manifest"
        ? "Select ReconForge Batch Manifest"
        : kind === "directory"
        ? targetSlot === "src"
          ? "Select Source Directory (System A)"
          : "Select Target Directory (System B)"
        : targetSlot === "src"
        ? "Select Source Dataset File (System A)"
        : "Select Target Dataset File (System B)";

    if (!nativePickerAvailable) {
      setBrowserTarget(targetSlot);
      return;
    }

    setPickerBusy(targetSlot);
    try {
      const res = await apiClient.pickNativePath({
        kind,
        filter_preset: filterPreset,
        initial_path: initialPath.trim() || undefined,
        title: dialogTitle,
      });
      if (!res.cancelled && res.path) {
        if (targetSlot === "src") setSourcePath(res.path);
        if (targetSlot === "tgt") setTargetPath(res.path);
        if (targetSlot === "manifest") setManifestPath(res.path);
      }
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === "PICKER_UNAVAILABLE") {
        setBrowserTarget(targetSlot);
      } else {
        setPickerNotice(err instanceof Error ? err.message : "Unable to open native Windows file picker.");
      }
    } finally {
      setPickerBusy(null);
    }
  };

  const inputsReady =
    mode === "manifest" ? Boolean(manifestPath.trim()) : Boolean(sourcePath.trim() && targetPath.trim());
  const sameInputWarning =
    mode !== "manifest" &&
    sourcePath.trim() &&
    targetPath.trim() &&
    sourcePath.trim().toLowerCase() === targetPath.trim().toLowerCase();

  const pairValidationErrors = useMemo(() => {
    if (mode !== "folder" || !inspection || inspection.mode !== "folder") return [];
    if (proposals.length === 0) {
      return ["No candidate pairs mapped. Check that both folders contain supported data files and map at least one pair."];
    }
    return validateOneToOnePairs(proposals);
  }, [mode, inspection, proposals]);

  // Complete Target file pool for manual 1-to-1 assignment even when auto-pairing returned zero pairs
  const availableTargetPool = useMemo(() => {
    const map = new Map<string, { path: string; name: string; size_bytes?: number }>();
    for (const tf of inspection?.target_files ?? []) {
      map.set(tf.path, tf);
    }
    for (const p of proposals) {
      if (p.target_path && !map.has(p.target_path)) {
        map.set(p.target_path, { path: p.target_path, name: p.target_name });
      }
      for (const alt of p.alternatives ?? []) {
        if (!map.has(alt.target_path)) {
          map.set(alt.target_path, { path: alt.target_path, name: alt.target_name });
        }
      }
    }
    for (const up of inspection?.unpaired_target ?? []) {
      if (!map.has(up)) {
        map.set(up, { path: up, name: up.split(/[\\/]/).pop() ?? up });
      }
    }
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name));
  }, [proposals, inspection]);

  const inputsCompleted = inputsReady;
  const inspectedOrNotRequired = Boolean(inspection);
  const activePairs = proposals.filter((p) => p.included);

  // Track target file ownership across active rows so users immediately see 1-to-1 conflicts
  const claimedTargetByPath = useMemo(() => {
    const owners = new Map<string, string[]>();
    for (const p of activePairs) {
      if (!p.target_path) continue;
      const key = p.target_path.trim().toLowerCase();
      owners.set(key, [...(owners.get(key) ?? []), p.feed_name || p.source_name]);
    }
    return owners;
  }, [activePairs]);

  const remainingUnpairedTargets = useMemo(() => {
    const activeTgtPaths = new Set(activePairs.map((p) => p.target_path.trim().toLowerCase()).filter(Boolean));
    return availableTargetPool.filter((t) => !activeTgtPaths.has(t.path.trim().toLowerCase()));
  }, [availableTargetPool, activePairs]);

  const remainingUnpairedSources = useMemo(() => {
    const activeSrcPaths = new Set(activePairs.map((p) => p.source_path.trim().toLowerCase()).filter(Boolean));
    const pool = inspection?.source_files ?? [];
    return pool.filter((s) => !activeSrcPaths.has(s.path.trim().toLowerCase()));
  }, [inspection?.source_files, activePairs]);

  const hasPendingSuggestions = proposals.some(
    (p) => p.status === "NEEDS_REVIEW" && !p.included && Boolean(p.target_path)
  );
  const unresolvedAmbiguousCount = proposals.filter(
    (p) => p.status === "NEEDS_REVIEW" && !p.included && p.rule === "AMBIGUOUS_STEM_COLLISION"
  ).length;
  const requiresPartialAck =
    mode === "folder" &&
    inspection?.mode === "folder" &&
    unresolvedAmbiguousCount > 0 &&
    !ackPartialExclusion;

  const handleConfirmAllSuggestions = () => {
    setProposals((prev) => {
      const usedTargets = new Set(
        prev.filter((p) => p.included && p.target_path).map((p) => p.target_path.trim().toLowerCase())
      );
      return prev.map((item) => {
        if (item.included) return item;
        if (item.status === "NEEDS_REVIEW" && item.target_path) {
          const tKey = item.target_path.trim().toLowerCase();
          if (!usedTargets.has(tKey)) {
            usedTargets.add(tKey);
            return { ...item, included: true };
          }
        }
        return item;
      });
    });
  };

  return (
    <div className="space-y-5" data-testid="job-setup-page">
      {rerunOfRunId && (
        <div
          data-testid="redo-draft-banner"
          className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50/80 px-4 py-2.5 text-xs text-emerald-950 dark:border-emerald-900/50 dark:bg-emerald-950/40 dark:text-emerald-200"
        >
          <span>
            Re-configuring fresh validation derived from prior run{" "}
            <strong className="font-mono">{rerunOfRunId}</strong>. The original run remains immutable.
          </span>
          {onStartFreshDraft && (
            <button
              type="button"
              data-testid="jobsetup-fresh-draft-btn"
              onClick={onStartFreshDraft}
              className="rounded-full border border-emerald-600/40 bg-white px-3 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 dark:bg-emerald-950 dark:text-emerald-200"
            >
              Discard &amp; Start Empty Draft
            </button>
          )}
        </div>
      )}

      {/* Guided 5-Step Journey Bar */}
      <div
        className="rf-ceramic rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-3"
        aria-label="Validation workflow steps"
        data-testid="validation-stepper"
      >
        <ol className="flex flex-wrap items-center gap-2 text-xs">
          {JOURNEY_STEPS.map((st, idx) => {
            const done =
              (st.num === 1 && Boolean(mode)) ||
              (st.num === 2 && inputsCompleted) ||
              (st.num === 3 && inspectedOrNotRequired) ||
              (st.num === 4 && wizardStep > 4);
            const current = st.num === wizardStep;
            return (
              <li key={st.num} className="flex items-center gap-2">
                <button
                  type="button"
                  data-testid={`wizard-step-${st.num}`}
                  aria-current={current ? "step" : undefined}
                  onClick={() => updateWizardStep(st.num)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-semibold transition-colors ${
                    current
                      ? "border-[var(--rf-accent)] bg-[var(--rf-surface-strong)] text-[var(--rf-text)] shadow-sm ring-1 ring-[var(--rf-accent)]/40"
                      : done
                      ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 hover:brightness-105"
                      : "border-[var(--rf-border)] bg-[var(--rf-pill)] text-[var(--rf-text-muted)] hover:text-[var(--rf-text)]"
                  }`}
                >
                  <span className="font-mono text-[10px]">{st.num}.</span>
                  <span>{st.label}</span>
                </button>
                {idx < JOURNEY_STEPS.length - 1 && <span className="text-[var(--rf-text-muted)]">&rsaquo;</span>}
              </li>
            );
          })}
        </ol>

        <div className="flex items-center gap-2 text-xs">
          <span
            data-testid="wizard-step-indicator"
            className="font-mono text-[11px] text-[var(--rf-text-muted)]"
          >
            Step {wizardStep} of 5
          </span>
          <button
            type="button"
            data-testid="wizard-prev-btn"
            disabled={wizardStep <= 1}
            onClick={() => updateWizardStep(wizardStep - 1)}
            className="rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-strong)] px-3 py-1 font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)] disabled:opacity-40"
          >
            Previous
          </button>
          {wizardStep < 5 ? (
            <button
              type="button"
              data-testid="wizard-next-btn"
              onClick={() => updateWizardStep(wizardStep + 1)}
              className="rounded-full border border-[var(--rf-accent)] bg-[var(--rf-accent)] px-3.5 py-1 font-semibold text-white hover:brightness-105"
            >
              Next
            </button>
          ) : (
            <button
              type="button"
              data-testid="wizard-next-btn"
              disabled
              className="rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-3 py-1 font-semibold text-[var(--rf-text-muted)] opacity-50"
            >
              Final Step
            </button>
          )}
        </div>
      </div>

      {/* STEP 1 — Choose Validation Type */}
      <section
        data-testid="wizard-section-1"
        className={`space-y-2.5 rounded-2xl transition-all ${
          wizardStep === 1 ? "ring-1 ring-[var(--rf-accent)]/40 p-2 -m-2" : ""
        }`}
        aria-labelledby="step1-heading"
      >
        <div className="flex items-center justify-between">
          <h2 id="step1-heading" className="text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
            Step 1 — Choose Validation Type
          </h2>
          <span className="text-[11px] text-[var(--rf-text-muted)]">
            Original files remain read-only on disk
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {MODE_CARDS.map((card) => {
            const active = mode === card.id;
            return (
              <button
                key={card.id}
                type="button"
                data-testid={`mode-${card.id}`}
                onClick={() => setMode(card.id)}
                className={`rounded-2xl border p-4 text-left transition-all duration-200 ${
                  active
                    ? "border-[var(--rf-accent)] bg-[var(--rf-surface-strong)] ring-2 ring-[var(--rf-accent)]/20 shadow-[var(--rf-shadow-ceramic)]"
                    : "border-[var(--rf-border)] bg-[var(--rf-surface)] hover:border-[var(--rf-border-strong)]"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-display text-xs font-bold text-[var(--rf-text)]">{card.label}</span>
                  <Layers className={`h-3.5 w-3.5 ${active ? "text-[var(--rf-accent)]" : "text-[var(--rf-text-muted)]"}`} />
                </div>
                <p className="mt-1 text-xs text-[var(--rf-text-secondary)]">{card.sub}</p>
                <p className="mt-1 text-[11px] text-[var(--rf-text-muted)]">{card.useCase}</p>
              </button>
            );
          })}
        </div>
      </section>

      {/* STEP 2 — Select Source & Target Inputs */}
      <section
        data-testid="wizard-section-2"
        className={`rf-ceramic rounded-2xl p-5 space-y-4 ${
          wizardStep === 2 ? "ring-2 ring-[var(--rf-accent)]/50" : ""
        }`}
        aria-labelledby="step2-heading"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5 dark:border-slate-800">
          <div>
            <h2 id="step2-heading" className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              Step 2 — Select Source &amp; Target Inputs
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              <strong>Source</strong> is your baseline / origin extract; <strong>Target</strong> is the migrated dataset
              being validated against it.
            </p>
          </div>
          {onOpenTutorialChapter && (
            <button
              type="button"
              onClick={() => onOpenTutorialChapter("select-inputs")}
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-sky-700 hover:underline dark:text-sky-400"
            >
              <PlayCircle className="h-3.5 w-3.5" />
              Watch: Selecting Source &amp; Target
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
              Validation Name (optional)
            </label>
            <input
              type="text"
              data-testid="run-name-input"
              placeholder="e.g. ERP Wave 2 UAT Reconciliation"
              value={runName}
              onChange={(e) => setRunName(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </div>

          {mode === "folder" && (
            <div className="md:col-span-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Custom Filename Prefixes to Strip (optional)
                  </label>
                  <HelpContextLink
                    moduleId="module-d"
                    searchHint="zero file pairs"
                    label="Pairing help"
                    testId="ctx-help-prefixes"
                  />
                </div>
                <input
                  type="text"
                  data-testid="pair-prefixes-input"
                  placeholder="e.g. McLiveboard_archives, PROD_EXT"
                  value={rules.pair_prefixes.join(", ")}
                  onChange={(e) =>
                    setRules((prev) => ({ ...prev, pair_prefixes: parseCsvTokens(e.target.value) }))
                  }
                  className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Environment Aliases (boundary-only, optional)
                </label>
                <input
                  type="text"
                  data-testid="environment-aliases-input"
                  placeholder="e.g. aws, gcp, s3, gcs"
                  value={(rules.environment_aliases ?? []).join(", ")}
                  onChange={(e) =>
                    setRules((prev) => ({ ...prev, environment_aliases: parseCsvTokens(e.target.value) }))
                  }
                  className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </div>
              <div
                data-testid="effective-normalization-preview"
                className="sm:col-span-2 rounded border border-[var(--rf-border)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 font-mono text-[10px] text-[var(--rf-text-muted)]"
              >
                Effective Normalization: Defaults [apt, src, tgt, source, target, raw, stg, stage, ods, dw]
                {rules.pair_prefixes.length > 0 ? ` • Custom Prefixes [${rules.pair_prefixes.join(", ")}]` : ""}
                {(rules.environment_aliases ?? []).length > 0
                  ? ` • Env Aliases [${rules.environment_aliases.join(", ")}]`
                  : inspection?.effective_normalization?.environment_aliases?.length
                  ? ` • Folder Env Hints [${inspection.effective_normalization.environment_aliases.join(", ")}]`
                  : ""}
              </div>
            </div>
          )}
        </div>

        {mode === "manifest" ? (
          <div>
            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
              Batch Manifest File (.csv, .yaml, .json)
            </label>
            <div className="mt-1 flex gap-2">
              <input
                type="text"
                data-testid="manifest-path-input"
                placeholder="Choose allowlisted manifest file containing feed pairs..."
                value={manifestPath}
                onChange={(e) => setManifestPath(e.target.value)}
                className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <button
                type="button"
                data-testid="browse-manifest-btn"
                disabled={pickerBusy === "manifest"}
                onClick={() => void handleBrowse("manifest", "file")}
                className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-200 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
              >
                <FolderOpen className="h-3.5 w-3.5" />{" "}
                {pickerBusy === "manifest" ? "Opening Windows..." : "Browse"}
              </button>
            </div>
            <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
              <span>Opens native Windows file picker (.yaml, .yml, .json, .csv).</span>
              <button
                type="button"
                onClick={() => setBrowserTarget("manifest")}
                className="text-sky-700 hover:underline dark:text-sky-400"
              >
                Workspace Browser
              </button>
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {mode === "folder"
                  ? "Source Directory (System A / Baseline)"
                  : mode === "shards"
                  ? "Source Shard Directory or Glob (e.g. dir/part_*.csv)"
                  : "Source Dataset File (System A / Baseline)"}
              </label>
              <div className="mt-1 flex gap-2">
                <input
                  type="text"
                  data-testid="source-path-input"
                  value={sourcePath}
                  onChange={(e) => setSourcePath(e.target.value)}
                  placeholder="Enter or browse allowlisted local path..."
                  className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
                <button
                  type="button"
                  data-testid="browse-source-btn"
                  disabled={pickerBusy === "src"}
                  onClick={() => void handleBrowse("src")}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-200 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
                >
                  <FolderOpen className="h-3.5 w-3.5" />
                  {pickerBusy === "src" ? "Opening..." : mode === "folder" ? "Browse Folder" : "Browse"}
                </button>
                {mode === "shards" && (
                  <button
                    type="button"
                    data-testid="browse-source-file-btn"
                    disabled={pickerBusy === "src"}
                    onClick={() => void handleBrowse("src", "file")}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
                  >
                    File
                  </button>
                )}
              </div>
              <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-slate-500">
                <span className="truncate">
                  {sourcePath.trim()
                    ? `Selected: ${sourcePath.split(/[\\/]/).pop()}`
                    : nativePickerAvailable
                    ? "Uses native Windows Explorer dialog."
                    : "Uses allowlisted workspace browser."}
                </span>
                <button
                  type="button"
                  onClick={() => setBrowserTarget("src")}
                  className="shrink-0 text-sky-700 hover:underline dark:text-sky-400"
                >
                  Workspace Browser
                </button>
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {mode === "folder"
                  ? "Target Directory (System B / Migrated)"
                  : mode === "shards"
                  ? "Target Shard Directory or Glob (e.g. dir/part_*.csv)"
                  : "Target Dataset File (System B / Migrated)"}
              </label>
              <div className="mt-1 flex gap-2">
                <input
                  type="text"
                  data-testid="target-path-input"
                  value={targetPath}
                  onChange={(e) => setTargetPath(e.target.value)}
                  placeholder="Enter or browse allowlisted local path..."
                  className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
                <button
                  type="button"
                  data-testid="browse-target-btn"
                  disabled={pickerBusy === "tgt"}
                  onClick={() => void handleBrowse("tgt")}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-200 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
                >
                  <FolderOpen className="h-3.5 w-3.5" />
                  {pickerBusy === "tgt" ? "Opening..." : mode === "folder" ? "Browse Folder" : "Browse"}
                </button>
                {mode === "shards" && (
                  <button
                    type="button"
                    data-testid="browse-target-file-btn"
                    disabled={pickerBusy === "tgt"}
                    onClick={() => void handleBrowse("tgt", "file")}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
                  >
                    File
                  </button>
                )}
              </div>
              <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-slate-500">
                <span className="truncate">
                  {targetPath.trim()
                    ? `Selected: ${targetPath.split(/[\\/]/).pop()}`
                    : nativePickerAvailable
                    ? "Uses native Windows Explorer dialog."
                    : "Uses allowlisted workspace browser."}
                </span>
                <button
                  type="button"
                  onClick={() => setBrowserTarget("tgt")}
                  className="shrink-0 text-sky-700 hover:underline dark:text-sky-400"
                >
                  Workspace Browser
                </button>
              </div>
            </div>
          </div>
        )}

        {sameInputWarning && (
          <div className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
            <strong>Notice:</strong> Source and Target currently point to the exact same path — verify you selected two
            distinct extracts to compare.
          </div>
        )}

        {(pickerNotice || error) && (
          <div
            data-testid="setup-error-banner"
            className="rounded border border-rose-300 bg-rose-50 px-3 py-2.5 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
          >
            <strong>Validation Setup Notice:</strong> {pickerNotice ?? error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <button
            type="button"
            data-testid="inspect-inputs-btn"
            disabled={inspecting || !inputsReady}
            onClick={async () => {
              await onInspect();
              updateWizardStep(3);
            }}
            className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white"
          >
            {inspecting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
            {inspecting ? "Inspecting Metadata & Schema..." : "Inspect Inputs & Discover Keys"}
          </button>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="open-rule-studio-btn"
              onClick={onOpenRuleStudio}
              className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
            >
              <Sliders className="h-3.5 w-3.5" />
              Configure Rules &amp; Tolerances
              <ArrowRight className="h-3.5 w-3.5" />
            </button>

            <button
              type="button"
              data-testid="launch-run-btn"
              disabled={launching || !inputsReady || pairValidationErrors.length > 0 || requiresPartialAck}
              onClick={() => void onLaunchRun()}
              className="rf-btn-primary inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-xs font-semibold disabled:opacity-50"
            >
              {launching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              {launching ? "Enqueueing Run..." : "Start Validation Run"}
            </button>
          </div>
        </div>
      </section>

      {/* STEP 3 — Placeholder Prompt Before Inspection */}
      {!inspection && (
        <section
          data-testid="wizard-section-3"
          className={`rf-ceramic rounded-2xl p-4 text-xs text-[var(--rf-text-secondary)] ${
            wizardStep === 3 ? "ring-2 ring-[var(--rf-accent)]/50" : ""
          }`}
        >
          <div className="font-bold uppercase tracking-wider text-[var(--rf-text)]">
            Step 3 — Inspect Inputs &amp; Discover Primary Keys
          </div>
          <p className="mt-1">
            Click <strong>Inspect Inputs &amp; Discover Keys</strong> above after choosing inputs to profile file formats, encodings, column schemas, primary-key uniqueness, or bulk folder file pairing.
          </p>
        </section>
      )}

      {/* STEP 3 — Inspect Inputs: Single / Shards */}
      {inspection && (inspection.mode === "single" || inspection.mode === "shards") && inspection.source && inspection.target && (
        <section className="space-y-3" data-testid="single-inspection-panel">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              Step 3 — Input Metadata, Schema &amp; Primary Key Analysis
            </h2>
            <span className="text-[11px] text-slate-500">
              ReconForge inspected formats, encodings, common columns, and unique keys before execution
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <FileMetaCard title="Source Dataset Inspection" roleHint="Baseline / Origin System (A)" meta={inspection.source} />
            <FileMetaCard title="Target Dataset Inspection" roleHint="Migrated / Verified System (B)" meta={inspection.target} />
          </div>

          {/* Schema Alignment & Primary Key Guidance */}
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2 text-xs dark:border-slate-800 dark:bg-slate-900">
              <div className="font-bold text-slate-900 dark:text-slate-100">
                Schema Comparison ({inspection.common_columns?.length ?? 0} Common Columns)
              </div>
              <div className="flex flex-wrap gap-1">
                {(inspection.common_columns ?? []).slice(0, 18).map((c) => (
                  <span key={c} className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                    {c}
                  </span>
                ))}
                {(inspection.common_columns?.length ?? 0) > 18 && (
                  <span className="text-[11px] text-slate-500">
                    +{(inspection.common_columns?.length ?? 0) - 18} more
                  </span>
                )}
              </div>
              {((inspection.only_in_source?.length ?? 0) > 0 || (inspection.only_in_target?.length ?? 0) > 0) && (
                <div className="rounded border border-amber-200 bg-amber-50/70 p-2.5 text-[11px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200 space-y-1">
                  {(inspection.only_in_source?.length ?? 0) > 0 && (
                    <div>
                      <strong>Only in Source:</strong> <code>{inspection.only_in_source?.join(", ")}</code>
                    </div>
                  )}
                  {(inspection.only_in_target?.length ?? 0) > 0 && (
                    <div>
                      <strong>Only in Target:</strong> <code>{inspection.only_in_target?.join(", ")}</code>
                    </div>
                  )}
                  <div className="text-[10px]">
                    If column names were renamed during migration, map them in Step 4 (Validation Rules).
                  </div>
                </div>
              )}
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2 text-xs dark:border-slate-800 dark:bg-slate-900">
              <div className="font-bold text-slate-900 dark:text-slate-100">
                Primary Key Candidates (Record Alignment)
              </div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                A <strong>Primary Key</strong> is the unique identifier column (e.g. <code>ORDER_ID</code>) ReconForge uses
                to match each Source record to its exact Target record regardless of row order.
              </p>
              {inspection.pk_candidates && inspection.pk_candidates.length > 0 ? (
                <div className="space-y-1.5">
                  {inspection.pk_candidates.slice(0, 3).map((c) => {
                    const keyStr = c.columns.join(", ");
                    const selected = rules.key_columns.join(",") === c.columns.join(",");
                    return (
                      <div
                        key={keyStr}
                        className="flex items-center justify-between rounded border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-950/60"
                      >
                        <div>
                          <code className="font-bold">{keyStr}</code>{" "}
                          <span className="text-[11px] text-slate-500">
                            &bull; Overlap {(c.overlap_rate * 100).toFixed(1)}% &bull;{" "}
                            {c.verified_full_data ? "Full-data unique" : "Sampled preview"}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => setRules((prev) => ({ ...prev, key_columns: c.columns }))}
                          className="rounded border border-sky-600 px-2 py-0.5 text-[11px] font-semibold text-sky-700 hover:bg-sky-50 dark:text-sky-300"
                        >
                          {selected ? "Selected" : "Use Key"}
                        </button>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="rounded border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                  <strong>Review Required:</strong> {inspection.pk_review_reason || "Specify primary key columns in Step 4."}
                </div>
              )}
            </div>
          </div>
        </section>
      )}

      {/* STEP 3 — Bulk Folder Pairing & Manual 1-to-1 Recovery Workspace (ALWAYS rendered when mode==="folder" inspected, even when 0 auto pairs exist!) */}
      {mode === "folder" && inspection?.mode === "folder" && (
        <section
          className="rf-ceramic rounded-2xl p-5 space-y-3.5"
          data-testid="folder-pairing-table"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                Proposed Feed Pair Mapping ({activePairs.length} active of{" "}
                {proposals.some((p) => p.status !== "UNPAIRED")
                  ? proposals.filter((p) => p.status !== "UNPAIRED").length
                  : proposals.length}
                )
              </h3>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Deterministic matching strips timestamps, extract UUIDs, and known prefixes. Ambiguous or differing
                prefixes never auto-pair silently — confirm suggestions or map files manually 1-to-1 below.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {hasPendingSuggestions && (
                <button
                  type="button"
                  data-testid="accept-all-suggestions-btn"
                  onClick={handleConfirmAllSuggestions}
                  className="inline-flex items-center gap-1.5 rounded border border-emerald-600 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-200"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Confirm Suggested Pairs
                </button>
              )}
              <button
                type="button"
                onClick={() => void onInspect()}
                disabled={inspecting}
                className="inline-flex items-center gap-1 rounded border border-slate-300 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${inspecting ? "animate-spin" : ""}`} />
                Re-Inspect Folders
              </button>
            </div>
          </div>

          {/* Pairing Diagnostic Feedback Banner */}
          {inspection.diagnostic_summary && (
            <div
              data-testid="folder-pairing-diagnostic"
              className={`rounded border px-3 py-2 text-xs flex items-start gap-2 ${
                (inspection.auto_paired_count ?? 0) === 0
                  ? "border-amber-300 bg-amber-50/80 text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200"
                  : "border-sky-200 bg-sky-50/60 text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200"
              }`}
            >
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <div className="space-y-0.5">
                <div>{inspection.diagnostic_summary}</div>
                <div className="text-[11px] font-mono opacity-80">
                  Source files: {inspection.source_files?.length ?? proposals.length} &bull; Target files:{" "}
                  {availableTargetPool.length} &bull; Matched: {inspection.auto_paired_count ?? 0} &bull; Suggestions:{" "}
                  {inspection.needs_review_count ?? 0} &bull; Ambiguous: {inspection.ambiguous_count ?? 0} &bull; Unmatched Src:{" "}
                  {remainingUnpairedSources.length} &bull; Unmatched Tgt: {remainingUnpairedTargets.length}
                </div>
              </div>
            </div>
          )}

          {pairValidationErrors.length > 0 && (
            <div
              data-testid="folder-pairing-errors"
              className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200"
            >
              {pairValidationErrors.map((err, idx) => (
                <div key={idx}>&bull; {err}</div>
              ))}
            </div>
          )}

          {proposals.length === 0 ? (
            <div className="rounded border border-dashed border-slate-300 p-6 text-center text-xs text-slate-500 dark:border-slate-700">
              No supported data files were found in the selected Source directory. Verify the folder path in Step 2.
            </div>
          ) : (
            <div className="overflow-x-auto rounded border border-slate-200 dark:border-slate-800">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  <tr>
                    <th className="px-2.5 py-2">Include</th>
                    <th className="px-2.5 py-2">Feed Name</th>
                    <th className="px-2.5 py-2">Source File</th>
                    <th className="px-2.5 py-2">Target File (1-to-1)</th>
                    <th className="px-2.5 py-2">State &amp; Confidence</th>
                    <th className="px-2.5 py-2">Matching Rule / Reason</th>
                    <th className="px-2.5 py-2">Key Override</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {proposals.map((prop, idx) => {
                    const targetKey = prop.target_path ? prop.target_path.trim().toLowerCase() : "";
                    const claimOwners = targetKey ? claimedTargetByPath.get(targetKey) ?? [] : [];
                    const hasDupConflict = prop.included && claimOwners.length > 1;
                    const srcSize = inspection.source_files?.find((f) => f.path === prop.source_path)?.size_bytes;

                    return (
                      <tr key={prop.pair_id} className={!prop.included ? "opacity-75" : ""}>
                        <td className="px-2.5 py-2">
                          <input
                            type="checkbox"
                            aria-label={`Include ${prop.feed_name}`}
                            checked={prop.included}
                            onChange={(e) => {
                              const checked = e.target.checked;
                              setProposals((prev) =>
                                prev.map((item, i) => (i === idx ? { ...item, included: checked } : item))
                              );
                            }}
                          />
                        </td>
                        <td className="px-2.5 py-2 font-semibold">
                          <input
                            type="text"
                            aria-label={`Feed name for ${prop.source_name}`}
                            value={prop.feed_name}
                            onChange={(e) => {
                              const val = e.target.value;
                              setProposals((prev) =>
                                prev.map((item, i) => (i === idx ? { ...item, feed_name: val } : item))
                              );
                            }}
                            className="w-32 rounded border border-slate-200 bg-transparent px-1.5 py-0.5 text-xs font-semibold dark:border-slate-700"
                          />
                        </td>
                        <td className="px-2.5 py-2 font-mono text-[11px]">
                          <div>{prop.source_name}</div>
                          {srcSize !== undefined && (
                            <div className="text-[10px] text-slate-400">{formatBytes(srcSize)}</div>
                          )}
                        </td>
                        <td className="px-2.5 py-2">
                          <select
                            aria-label={`Target file for ${prop.feed_name}`}
                            value={prop.target_path}
                            onChange={(e) => {
                              const newPath = e.target.value;
                              const found = availableTargetPool.find((t) => t.path === newPath);
                              setProposals((prev) =>
                                prev.map((item, i) =>
                                  i === idx
                                    ? {
                                        ...item,
                                        target_path: newPath,
                                        target_name: found?.name ?? "",
                                        status: newPath ? "MANUAL" : "UNPAIRED",
                                        included: Boolean(newPath),
                                        confidence: newPath ? 1.0 : 0,
                                        rule: newPath ? "MANUAL_OPERATOR_PAIR" : "UNMAPPED",
                                        reason: newPath
                                          ? "Manually assigned 1-to-1 by operator"
                                          : "No target file assigned",
                                      }
                                    : item
                                )
                              );
                            }}
                            className={`max-w-[260px] rounded border px-2 py-1 font-mono text-[11px] dark:bg-slate-950 ${
                              hasDupConflict
                                ? "border-rose-500 bg-rose-50 text-rose-900 dark:border-rose-600 dark:bg-rose-950/40 dark:text-rose-200"
                                : "border-slate-300 bg-slate-50 dark:border-slate-700"
                            }`}
                          >
                            <option value="">— Select Target File —</option>
                            {availableTargetPool.map((t) => {
                              const owners = claimedTargetByPath.get(t.path.trim().toLowerCase()) ?? [];
                              const takenByOther =
                                t.path !== prop.target_path && owners.length > 0;
                              return (
                                <option key={t.path} value={t.path}>
                                  {t.name}
                                  {t.size_bytes !== undefined ? ` (${formatBytes(t.size_bytes)})` : ""}
                                  {takenByOther ? ` [In use: ${owners[0]}]` : ""}
                                </option>
                              );
                            })}
                          </select>
                        </td>
                        <td className="px-2.5 py-2 whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <StatusBadge status={prop.status} />
                            <span className="font-mono text-[11px] text-slate-500 tabular-nums">
                              {prop.confidence > 0 ? `${Math.round(prop.confidence * 100)}%` : "—"}
                            </span>
                          </div>
                        </td>
                        <td className="px-2.5 py-2 text-[11px] text-slate-600 dark:text-slate-400 max-w-xs space-y-1">
                          <div>
                            <code className="text-[10px]">{prop.rule}</code>: {prop.reason}
                          </div>
                          {(prop.normalized_source_key || prop.normalized_target_key) && (
                            <div className="font-mono text-[10px] text-slate-500">
                              norm: <code>{prop.normalized_source_key || "—"}</code> ↔{" "}
                              <code>{prop.normalized_target_key || "—"}</code>
                              {prop.removed_prefixes && prop.removed_prefixes.length > 0
                                ? ` • pfx=[${prop.removed_prefixes.join(",")}]`
                                : ""}
                              {prop.removed_env_aliases && prop.removed_env_aliases.length > 0
                                ? ` • env=[${prop.removed_env_aliases.join(",")}]`
                                : ""}
                            </div>
                          )}
                          {prop.status === "NEEDS_REVIEW" && prop.target_path && (
                            <div className="flex items-center gap-1.5 pt-0.5">
                              <button
                                type="button"
                                data-testid={`confirm-suggestion-${prop.pair_id}`}
                                onClick={() =>
                                  setProposals((prev) =>
                                    prev.map((item, i) =>
                                      i === idx
                                        ? {
                                            ...item,
                                            status: "MANUAL",
                                            included: true,
                                            reason: "Suggestion confirmed 1-to-1 by operator",
                                          }
                                        : item
                                    )
                                  )
                                }
                                className="rounded border border-emerald-600/50 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300"
                              >
                                Confirm
                              </button>
                              <button
                                type="button"
                                data-testid={`reject-suggestion-${prop.pair_id}`}
                                onClick={() =>
                                  setProposals((prev) =>
                                    prev.map((item, i) =>
                                      i === idx
                                        ? {
                                            ...item,
                                            target_path: "",
                                            target_name: "",
                                            status: "UNPAIRED",
                                            included: false,
                                            confidence: 0,
                                            rule: "REJECTED_BY_OPERATOR",
                                            reason: "Suggestion rejected by operator; select target manually if needed",
                                          }
                                        : item
                                    )
                                  )
                                }
                                className="rounded border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[10px] font-semibold text-rose-700 hover:bg-rose-500/20 dark:text-rose-300"
                              >
                                Reject
                              </button>
                            </div>
                          )}
                        </td>
                        <td className="px-2.5 py-2">
                          <input
                            type="text"
                            aria-label={`Primary key override for ${prop.feed_name}`}
                            placeholder="Auto-PK"
                            value={prop.key_override.join(", ")}
                            onChange={(e) => {
                              const toks = parseCsvTokens(e.target.value).map((k) => k.toUpperCase());
                              setProposals((prev) =>
                                prev.map((item, i) => (i === idx ? { ...item, key_override: toks } : item))
                              );
                            }}
                            className="w-28 rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-950"
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {(remainingUnpairedSources.length > 0 ||
            remainingUnpairedTargets.length > 0 ||
            (inspection.unsupported_source?.length ?? 0) > 0 ||
            (inspection.unsupported_target?.length ?? 0) > 0) && (
            <div
              data-testid="partial-exclusion-disclosure"
              className="space-y-2 rounded border border-amber-300/60 bg-amber-50/60 p-3 text-xs text-slate-800 dark:border-amber-800 dark:bg-amber-950/30 dark:text-slate-200"
            >
              <div className="font-semibold">
                Batch Inclusion Summary: {activePairs.length} active pair(s) will execute;{" "}
                {remainingUnpairedSources.length} Source and {remainingUnpairedTargets.length} Target file(s) remain unmatched/excluded.
              </div>

              {remainingUnpairedSources.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[11px] font-semibold">Unmatched Source Files ({remainingUnpairedSources.length})</div>
                  <div className="space-y-1 font-mono text-[11px]">
                    {remainingUnpairedSources.map((sf) => (
                      <div key={sf.path} className="flex flex-wrap items-center gap-2">
                        <span className="rounded border border-slate-200 bg-white px-2 py-0.5 dark:border-slate-700 dark:bg-slate-900">
                          {sf.name}
                        </span>
                        <span className="font-sans text-[11px] text-[var(--rf-text-muted)]">
                          {sf.unmatched_reason ??
                            inspection.unmatched_reasons?.[sf.path] ??
                            "No matching target file or excluded by operator"}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {remainingUnpairedTargets.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[11px] font-semibold">Unassigned Target Files ({remainingUnpairedTargets.length})</div>
                  <div className="space-y-1 font-mono text-[11px]">
                    {remainingUnpairedTargets.map((t) => (
                      <div key={t.path} className="flex flex-wrap items-center gap-2">
                        <span className="rounded border border-slate-200 bg-white px-2 py-0.5 dark:border-slate-700 dark:bg-slate-900">
                          {t.name}
                        </span>
                        <span className="font-sans text-[11px] text-[var(--rf-text-muted)]">
                          {inspection.unmatched_reasons?.[t.path] ?? "No matching source file assigned"}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {((inspection.unsupported_source?.length ?? 0) > 0 ||
                (inspection.unsupported_target?.length ?? 0) > 0) && (
                <div className="text-[11px] text-amber-800 dark:text-amber-200">
                  Skipped unsupported files:{" "}
                  {[...(inspection.unsupported_source ?? []), ...(inspection.unsupported_target ?? [])]
                    .map((u) => `${u.name} (${u.extension})`)
                    .join(", ")}
                </div>
              )}

              {unresolvedAmbiguousCount > 0 && (
                <label className="flex items-center gap-2 pt-1 text-[11px] font-semibold">
                  <input
                    type="checkbox"
                    data-testid="confirm-partial-exclusion-checkbox"
                    checked={ackPartialExclusion}
                    onChange={(e) => setAckPartialExclusion(e.target.checked)}
                  />
                  <span>
                    I acknowledge {unresolvedAmbiguousCount} ambiguous pair(s) will be skipped unless confirmed or mapped above.
                  </span>
                </label>
              )}
            </div>
          )}
        </section>
      )}

      {/* STEP 3 — Manifest Preview */}
      {inspection && inspection.mode === "manifest" && inspection.jobs && (
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-2 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-bold">Validated Manifest Jobs ({inspection.job_count})</h3>
          <div className="overflow-x-auto rounded border border-slate-200 dark:border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100 dark:bg-slate-800">
                <tr>
                  <th className="px-3 py-1.5">#</th>
                  <th className="px-3 py-1.5">Feed</th>
                  <th className="px-3 py-1.5">Keys</th>
                  <th className="px-3 py-1.5">Duplicate Policy</th>
                  <th className="px-3 py-1.5">Tolerances</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {inspection.jobs.map((j) => (
                  <tr key={j.index}>
                    <td className="px-3 py-1.5 font-mono">{j.index}</td>
                    <td className="px-3 py-1.5 font-semibold">{j.feed_name}</td>
                    <td className="px-3 py-1.5 font-mono">{j.key_columns.join(", ") || "Auto-PK"}</td>
                    <td className="px-3 py-1.5 font-mono">{j.dup_mode}</td>
                    <td className="px-3 py-1.5 font-mono">
                      abs={j.abs_tol}, rel={j.rel_tol}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* STEP 4 — Configure Rules Summary (with direct Rule Studio link) */}
      <section
        data-testid="wizard-section-4"
        className={`rf-ceramic rounded-2xl p-4 space-y-3 ${
          wizardStep === 4 ? "ring-2 ring-[var(--rf-accent)]/50" : ""
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--rf-text-secondary)]">
              Step 4 — Configure Validation Rules &amp; Tolerances
            </h3>
            <p className="text-[11px] text-[var(--rf-text-muted)]">
              Sensible defaults apply automatically. Customize primary keys, numeric tolerances, date/boolean normalization, or duplicate policy as needed.
            </p>
          </div>
          <button
            type="button"
            onClick={onOpenRuleStudio}
            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-strong)] px-3.5 py-1.5 text-xs font-semibold text-[var(--rf-text)] hover:border-[var(--rf-accent)]"
          >
            <Sliders className="h-3.5 w-3.5 text-[var(--rf-accent)]" />
            Open Full Rule Studio
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 text-xs">
          <div>
            <div className="flex items-center justify-between gap-1">
              <label className="block text-[11px] font-semibold text-[var(--rf-text-secondary)]">
                Primary Key Columns (optional)
              </label>
              <HelpContextLink
                moduleId="module-c"
                searchHint="primary key"
                label="Key guide"
                testId="ctx-help-primary-key"
              />
            </div>
            <input
              type="text"
              data-testid="step4-key-input"
              placeholder="Auto-discover unique key"
              value={rules.key_columns.join(", ")}
              onChange={(e) =>
                setRules((prev) => ({
                  ...prev,
                  key_columns: parseCsvTokens(e.target.value),
                }))
              }
              className="mt-1 w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 font-mono text-xs text-[var(--rf-text)]"
            />
          </div>

          <div>
            <div className="flex items-center justify-between gap-1">
              <label className="block text-[11px] font-semibold text-[var(--rf-text-secondary)]">
                Numeric Tolerance (Abs / Rel)
              </label>
              <HelpContextLink
                moduleId="module-b"
                searchHint="tolerance"
                label="Tolerances"
                testId="ctx-help-tolerance"
              />
            </div>
            <div className="mt-1 flex items-center gap-2">
              <input
                type="number"
                step="0.0001"
                min="0"
                aria-label="Absolute numeric tolerance"
                value={rules.abs_tol}
                onChange={(e) =>
                  setRules((prev) => ({
                    ...prev,
                    abs_tol: Number.isNaN(Number(e.target.value)) ? 0 : Number(e.target.value),
                  }))
                }
                className="w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 font-mono text-xs text-[var(--rf-text)]"
              />
              <input
                type="number"
                step="0.0001"
                min="0"
                aria-label="Relative numeric tolerance"
                value={rules.rel_tol}
                onChange={(e) =>
                  setRules((prev) => ({
                    ...prev,
                    rel_tol: Number.isNaN(Number(e.target.value)) ? 0 : Number(e.target.value),
                  }))
                }
                className="w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 font-mono text-xs text-[var(--rf-text)]"
              />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-1">
              <label className="block text-[11px] font-semibold text-[var(--rf-text-secondary)]">
                Duplicate Key Handling
              </label>
              <HelpContextLink
                moduleId="module-c"
                searchHint="duplicate in source"
                label="Duplicates"
                testId="ctx-help-duplicates"
              />
            </div>
            <select
              aria-label="Duplicate key handling policy"
              value={rules.dup_mode}
              onChange={(e) =>
                setRules((prev) => ({
                  ...prev,
                  dup_mode: e.target.value as RuleSettings["dup_mode"],
                }))
              }
              className="mt-1 w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 text-xs text-[var(--rf-text)]"
            >
              <option value="first">first (Compare 1st, report extra dups)</option>
              <option value="multiset">multiset (1-to-1 deterministic pairing)</option>
              <option value="error">error (Fail pair immediately on dups)</option>
            </select>
          </div>
        </div>
      </section>

      {/* STEP 5 — Pre-Execution Review Summary */}
      <section
        data-testid="review-launch-card"
        className={`rf-ceramic rounded-2xl p-5 space-y-3 ${
          wizardStep === 5 ? "ring-2 ring-[var(--rf-accent)]/50" : ""
        }`}
      >
        <div
          data-testid="wizard-section-5"
          className="flex flex-wrap items-center justify-between gap-2"
        >
          <div className="flex items-center gap-2">
            <FileCheck2 className="h-4 w-4 text-sky-600" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              Step 5 — Pre-Launch Review &amp; Start Validation
            </h3>
          </div>

          <button
            type="button"
            data-testid="step5-launch-run-btn"
            disabled={launching || !inputsReady || pairValidationErrors.length > 0 || requiresPartialAck}
            onClick={() => void onLaunchRun()}
            className="rf-btn-primary inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-xs font-semibold disabled:opacity-50"
          >
            {launching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            {launching ? "Enqueueing Run..." : "Start Validation Run"}
          </button>
        </div>

        {!inputsReady && (
          <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-900 dark:text-amber-200">
            Select Source and Target inputs (or a Batch Manifest) in Step 2 to enable validation execution.
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
          <div className="rounded border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-[11px] text-slate-500">Validation Scope</div>
            <div className="mt-0.5 font-semibold">
              {runName.trim() || "Auto-named run"} &bull; {mode.toUpperCase()}
            </div>
          </div>
          <div className="rounded border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-[11px] text-slate-500">Feeds / Pairs</div>
            <div className="mt-0.5 font-semibold tabular-nums">
              {mode === "folder"
                ? `${activePairs.length} active pair(s)`
                : mode === "manifest"
                ? `${inspection?.job_count ?? "Manifest"} job(s)`
                : "1 dataset pair"}
            </div>
          </div>
          <div className="rounded border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-[11px] text-slate-500">Primary Key Policy</div>
            <div className="mt-0.5 font-mono font-semibold truncate">
              {rules.key_columns.length > 0 ? rules.key_columns.join(", ") : "Verified Auto-PK"}
            </div>
          </div>
          <div className="rounded border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-[11px] text-slate-500">Rules &amp; Tolerances</div>
            <div className="mt-0.5 font-mono text-[11px]">
              abs={rules.abs_tol}, rel={rules.rel_tol}, dup={rules.dup_mode}
              {rules.pii_mask_enabled ? ", PII masked" : ""}
            </div>
          </div>
        </div>
      </section>

      <FileBrowserModal
        open={browserTarget !== null}
        selectKind={mode === "folder" && browserTarget !== "manifest" ? "directory" : "file"}
        nativePickerAvailable={nativePickerAvailable}
        filterPreset={browserTarget === "manifest" ? "manifest" : "data"}
        title={
          browserTarget === "src"
            ? "Select Source Input (System A)"
            : browserTarget === "tgt"
            ? "Select Target Input (System B)"
            : "Select Batch Manifest"
        }
        onSelect={(selected) => {
          if (browserTarget === "src") setSourcePath(selected);
          if (browserTarget === "tgt") setTargetPath(selected);
          if (browserTarget === "manifest") setManifestPath(selected);
        }}
        onClose={() => setBrowserTarget(null)}
      />
    </div>
  );
};
