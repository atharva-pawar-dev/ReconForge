import React from "react";
import { ArrowRight, CheckCircle2, Database, FolderKanban, HelpCircle, Layers, PlayCircle, Sparkles, X } from "lucide-react";
import { ReconForgeLogo } from "./ReconForgeLogo";

interface OnboardingWelcomeProps {
  canOperate: boolean;
  generatingDemo: boolean;
  onStartValidation: () => void;
  onRunDemo: () => Promise<void>;
  onDismiss: () => void;
  onOpenHelp: () => void;
}

export const OnboardingWelcome: React.FC<OnboardingWelcomeProps> = ({
  canOperate,
  generatingDemo,
  onStartValidation,
  onRunDemo,
  onDismiss,
  onOpenHelp,
}) => {
  return (
    <section
      data-testid="onboarding-welcome"
      aria-label="Getting started with ReconForge"
      className="rf-ceramic rounded-2xl border-[var(--rf-accent)]/30 p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-3xl space-y-2">
          <div className="flex flex-wrap items-center gap-2.5">
            <ReconForgeLogo size="sm" showWordmark={false} />
            <div className="inline-flex items-center gap-1.5 rounded-full bg-[var(--rf-mint-surface)] px-2.5 py-0.5 text-[11px] font-semibold text-[#1B7A43] dark:text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              Getting Started Guide
            </div>
          </div>
          <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
            Welcome to ReconForge — Local-First Enterprise Data Validation
          </h2>
          <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
            ReconForge compares records, schemas, row counts, and numeric totals between two datasets locally using
            DuckDB without modifying your original files or uploading sensitive records externally.
          </p>
        </div>

        <button
          type="button"
          data-testid="dismiss-onboarding-btn"
          aria-label="Dismiss welcome guide"
          onClick={onDismiss}
          className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:border-slate-700 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
        >
          <X className="h-3.5 w-3.5" />
          Dismiss
        </button>
      </div>

      {/* Plain-English Source vs Target Explanation */}
      <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="rounded-md border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
          <div className="text-xs font-bold text-slate-900 dark:text-slate-100">What is Source? (System A)</div>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            Your authoritative baseline or legacy extract (the original truth dataset before migration or ETL
            transformation).
          </p>
        </div>
        <div className="rounded-md border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
          <div className="text-xs font-bold text-slate-900 dark:text-slate-100">What is Target? (System B)</div>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            The migrated or transformed dataset you want to certify matches Source within your primary key and numeric
            tolerance rules.
          </p>
        </div>
      </div>

      {/* Supported Validation Workflows */}
      <div className="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4 text-xs">
        <div className="rounded-2xl border border-[var(--rf-border)] p-3">
          <div className="flex items-center gap-1.5 font-semibold text-[var(--rf-text)]">
            <Database className="h-3.5 w-3.5 text-[#1B7A43] dark:text-emerald-400" aria-hidden="true" />
            Single File Pair
          </div>
          <p className="mt-1 text-[11px] text-[var(--rf-text-muted)]">
            Compare one Source file against one Target file (CSV, TSV, Excel, Parquet, JSONL).
          </p>
        </div>
        <div className="rounded-2xl border border-[var(--rf-border)] p-3">
          <div className="flex items-center gap-1.5 font-semibold text-[var(--rf-text)]">
            <FolderKanban className="h-3.5 w-3.5 text-[#1B7A43] dark:text-emerald-400" aria-hidden="true" />
            Bulk Folder Batch
          </div>
          <p className="mt-1 text-[11px] text-[var(--rf-text-muted)]">
            Match multiple tables across two folders automatically or manually map pairs 1-to-1.
          </p>
        </div>
        <div className="rounded-2xl border border-[var(--rf-border)] p-3">
          <div className="flex items-center gap-1.5 font-semibold text-[var(--rf-text)]">
            <Layers className="h-3.5 w-3.5 text-[#1B7A43] dark:text-emerald-400" aria-hidden="true" />
            Manifest &amp; Shards
          </div>
          <p className="mt-1 text-[11px] text-[var(--rf-text-muted)]">
            Run predefined multi-feed manifests or combine partitioned shard files cleanly.
          </p>
        </div>
        <div className="rounded-2xl border border-[var(--rf-border)] p-3">
          <div className="flex items-center gap-1.5 font-semibold text-[var(--rf-text)]">
            <HelpCircle className="h-3.5 w-3.5 text-[#1B7A43] dark:text-emerald-400" aria-hidden="true" />
            Guided Inspection
          </div>
          <p className="mt-1 text-[11px] text-[var(--rf-text-muted)]">
            Auto-detects delimiters, columns, primary keys, and drift root causes before exporting Excel/HTML.
          </p>
        </div>
      </div>

      {/* Prominent Actions */}
      <div className="mt-4 flex flex-wrap items-center gap-2.5 pt-1">
        {canOperate && (
          <button
            type="button"
            data-testid="onboarding-start-validation-btn"
            onClick={onStartValidation}
            className="inline-flex items-center gap-1.5 rounded bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-500"
          >
            Start First Validation
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}

        {canOperate && (
          <button
            type="button"
            data-testid="onboarding-guided-demo-btn"
            disabled={generatingDemo}
            onClick={() => void onRunDemo()}
            className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
          >
            <Sparkles className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" aria-hidden="true" />
            {generatingDemo ? "Generating Demo Datasets..." : "Try 8-Feed Guided Demo"}
          </button>
        )}

        <button
          type="button"
          onClick={onOpenHelp}
          className="inline-flex items-center gap-1 text-xs font-semibold text-sky-700 hover:underline dark:text-sky-400"
        >
          <PlayCircle className="h-3.5 w-3.5" />
          Open Help &amp; Learning Center (Video Tutorial)
        </button>
      </div>
    </section>
  );
};
