import React, { useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  FolderOpen,
  Layers,
  Loader2,
  Play,
  Search,
  Sliders,
} from "lucide-react";
import type {
  FileInspection,
  FolderPairProposal,
  InspectResponse,
  RuleSettings,
  RunMode,
} from "../api/types";
import { FileBrowserModal } from "../components/FileBrowserModal";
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
}

const MODE_CARDS: { id: RunMode; label: string; sub: string }[] = [
  { id: "single", label: "Single File Pair", sub: "Compare one Source file against one Target file" },
  { id: "folder", label: "Bulk Folder Batch", sub: "Smart 5-pass pairing across Source & Target folders" },
  { id: "manifest", label: "Manifest File", sub: "CSV, YAML, or JSON multi-feed job specification" },
  { id: "shards", label: "Multi-Shard Merge", sub: "Union part_*.csv / directory shards by column name" },
];

const FileMetaCard: React.FC<{ title: string; meta: FileInspection }> = ({ title, meta }) => (
  <div className="rounded-lg border border-slate-200 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900">
    <div className="flex items-center justify-between border-b border-slate-100 pb-2 dark:border-slate-800">
      <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">{title}</span>
      <span className="font-mono text-xs text-slate-600 dark:text-slate-300 tabular-nums">
        {formatBytes(meta.size_bytes)} &bull; {meta.column_count} cols
      </span>
    </div>
    <div className="mt-2.5 grid grid-cols-2 gap-2 text-xs">
      <div>
        <span className="text-slate-500">Format / Compression:</span>{" "}
        <strong className="font-mono">{meta.detected_format}{meta.compression ? ` (${meta.compression})` : ""}</strong>
      </div>
      <div>
        <span className="text-slate-500">Encoding:</span>{" "}
        <strong className="font-mono">{meta.encoding}</strong>{" "}
        <span className="text-[11px] text-slate-400">({meta.encoding_method})</span>
      </div>
      <div>
        <span className="text-slate-500">Delimiter:</span>{" "}
        <strong className="font-mono">
          {meta.delimiter === "\t" ? "TAB (\\t)" : meta.delimiter ? `"${meta.delimiter}"` : "N/A"}
        </strong>
      </div>
      <div>
        <span className="text-slate-500">Header:</span>{" "}
        <strong>{meta.has_header ? "Detected" : "Headerless"}</strong>{" "}
        <span className="text-slate-400 tabular-nums">({Math.round(meta.header_confidence * 100)}% conf)</span>
      </div>
      <div>
        <span className="text-slate-500">Row Count:</span>{" "}
        <strong className="font-mono tabular-nums">
          {meta.row_count_exact !== null
            ? `${meta.row_count_exact.toLocaleString()} (exact)`
            : meta.row_count_estimate !== null
            ? `~${meta.row_count_estimate.toLocaleString()} (est)`
            : "Streamed on run"}
        </strong>
      </div>
      <div>
        <span className="text-slate-500">Schema Hash:</span>{" "}
        <code className="text-[11px]">{meta.schema_fingerprint}</code>
      </div>
    </div>

    {meta.warnings.length > 0 && (
      <div className="mt-2.5 rounded border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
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
                  {c.name}{" "}
                  <span className="font-normal text-slate-400">({c.inferred_type})</span>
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
}) => {
  const [browserTarget, setBrowserTarget] = useState<null | "src" | "tgt" | "manifest">(null);

  const pairValidationErrors = mode === "folder" && proposals.length > 0 ? validateOneToOnePairs(proposals) : [];

  // Pool of all candidate target paths for manual re-pairing in Folder mode
  const availableTargetPool = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const p of proposals) {
      if (p.target_path) map.set(p.target_path, p.target_name);
      for (const alt of p.alternatives ?? []) {
        map.set(alt.target_path, alt.target_name);
      }
    }
    for (const up of inspection?.unpaired_target ?? []) {
      const base = up.split(/[\\/]/).pop() ?? up;
      map.set(up, base);
    }
    return Array.from(map.entries()).map(([path, name]) => ({ path, name }));
  }, [proposals, inspection]);

  const handleAddOrphanAsPair = (orphanSrcPath: string) => {
    const srcName = orphanSrcPath.split(/[\\/]/).pop() ?? orphanSrcPath;
    const defaultTgt = availableTargetPool[0];
    setProposals((prev) => [
      ...prev,
      {
        pair_id: `manual_${prev.length + 1}`,
        feed_name: srcName.replace(/\.[^.]+$/, ""),
        source_path: orphanSrcPath,
        source_name: srcName,
        target_path: defaultTgt?.path ?? "",
        target_name: defaultTgt?.name ?? "",
        confidence: 1.0,
        rule: "MANUAL_OPERATOR_PAIR",
        reason: "Manually paired by operator",
        status: "AUTO_PAIRED",
        included: Boolean(defaultTgt),
        alternatives: [],
        key_override: [],
      },
    ]);
  };

  return (
    <div className="space-y-5">
      {/* Mode Selector */}
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        {MODE_CARDS.map((card) => {
          const active = mode === card.id;
          return (
            <button
              key={card.id}
              type="button"
              data-testid={`mode-${card.id}`}
              onClick={() => setMode(card.id)}
              className={`rounded-lg border p-3 text-left transition ${
                active
                  ? "border-sky-600 bg-sky-50/70 dark:border-sky-500 dark:bg-sky-950/40"
                  : "border-slate-200 bg-white hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-900 dark:text-slate-100">{card.label}</span>
                <Layers className={`h-3.5 w-3.5 ${active ? "text-sky-600 dark:text-sky-400" : "text-slate-400"}`} />
              </div>
              <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">{card.sub}</p>
            </button>
          );
        })}
      </div>

      {/* Input Specification Card */}
      <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3.5 dark:border-slate-800 dark:bg-slate-900">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
              Validation Run Label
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
            <div className="md:col-span-2">
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                Custom Filename Prefixes to Strip (optional, comma-separated)
              </label>
              <input
                type="text"
                placeholder="Default strips APT_, SRC_, TGT_, RAW_, STG_, ODS_, DW_ automatically"
                value={rules.pair_prefixes.join(", ")}
                onChange={(e) =>
                  setRules((prev) => ({ ...prev, pair_prefixes: parseCsvTokens(e.target.value) }))
                }
                className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
            </div>
          )}
        </div>

        {mode === "manifest" ? (
          <div>
            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
              Manifest Path (.csv, .yaml, .json)
            </label>
            <div className="mt-1 flex gap-2">
              <input
                type="text"
                data-testid="manifest-path-input"
                placeholder="Path to batch manifest file..."
                value={manifestPath}
                onChange={(e) => setManifestPath(e.target.value)}
                className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <button
                type="button"
                onClick={() => setBrowserTarget("manifest")}
                className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-slate-100 px-3 py-1.5 text-xs font-medium hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800"
              >
                <FolderOpen className="h-3.5 w-3.5" /> Browse
              </button>
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {mode === "folder"
                  ? "Source Directory (System A)"
                  : mode === "shards"
                  ? "Source Shard Directory or Glob (e.g. dir/part_*.csv)"
                  : "Source Dataset File (System A)"}
              </label>
              <div className="mt-1 flex gap-2">
                <input
                  type="text"
                  data-testid="source-path-input"
                  value={sourcePath}
                  onChange={(e) => setSourcePath(e.target.value)}
                  placeholder="Enter allowlisted local path..."
                  className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
                <button
                  type="button"
                  onClick={() => setBrowserTarget("src")}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800"
                >
                  <FolderOpen className="h-3.5 w-3.5" /> Browse
                </button>
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {mode === "folder"
                  ? "Target Directory (System B)"
                  : mode === "shards"
                  ? "Target Shard Directory or Glob (e.g. dir/part_*.csv)"
                  : "Target Dataset File (System B)"}
              </label>
              <div className="mt-1 flex gap-2">
                <input
                  type="text"
                  data-testid="target-path-input"
                  value={targetPath}
                  onChange={(e) => setTargetPath(e.target.value)}
                  placeholder="Enter allowlisted local path..."
                  className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
                <button
                  type="button"
                  onClick={() => setBrowserTarget("tgt")}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800"
                >
                  <FolderOpen className="h-3.5 w-3.5" /> Browse
                </button>
              </div>
            </div>
          </div>
        )}

        {error && (
          <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200">
            {error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <button
            type="button"
            data-testid="inspect-inputs-btn"
            disabled={inspecting}
            onClick={() => void onInspect()}
            className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white"
          >
            {inspecting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
            {inspecting ? "Inspecting Metadata & Schema..." : "Inspect Inputs & Discover Keys"}
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="open-rule-studio-btn"
              onClick={onOpenRuleStudio}
              className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
            >
              <Sliders className="h-3.5 w-3.5" />
              Configure Rules &amp; Tolerances
              <ArrowRight className="h-3.5 w-3.5" />
            </button>

            <button
              type="button"
              data-testid="launch-run-btn"
              disabled={launching || pairValidationErrors.length > 0}
              onClick={() => void onLaunchRun()}
              className="inline-flex items-center gap-1.5 rounded bg-sky-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {launching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              {launching ? "Enqueueing Run..." : "Start Validation Run"}
            </button>
          </div>
        </div>
      </div>

      {/* Single / Shard Inspection Results */}
      {inspection && (inspection.mode === "single" || inspection.mode === "shards") && inspection.source && inspection.target && (
        <div className="space-y-3" data-testid="single-inspection-panel">
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <FileMetaCard title="Source Dataset Inspection" meta={inspection.source} />
            <FileMetaCard title="Target Dataset Inspection" meta={inspection.target} />
          </div>

          {inspection.pk_review_required && (
            <div className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
              <strong>Primary Key Review Required:</strong> {inspection.pk_review_reason}
            </div>
          )}
        </div>
      )}

      {/* Folder Batch Interactive 1-to-1 Pair Mapping Table */}
      {mode === "folder" && proposals.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900" data-testid="folder-pairing-table">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                Proposed Feed Pair Mapping ({proposals.filter((p) => p.included).length} active of {proposals.length})
              </h3>
              <p className="text-xs text-slate-500">
                Fuzzy similarity never auto-pairs. Review ambiguous rows, adjust Target assignments, or set per-feed Primary Key overrides.
              </p>
            </div>
          </div>

          {pairValidationErrors.length > 0 && (
            <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
              {pairValidationErrors.map((err, idx) => (
                <div key={idx}>&bull; {err}</div>
              ))}
            </div>
          )}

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
                  <th className="px-2.5 py-2">Key Override (optional)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {proposals.map((prop, idx) => (
                  <tr key={prop.pair_id} className={!prop.included ? "opacity-60" : ""}>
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
                        className="w-28 rounded border border-slate-200 bg-transparent px-1.5 py-0.5 text-xs font-semibold dark:border-slate-700"
                      />
                    </td>
                    <td className="px-2.5 py-2 font-mono text-[11px]">{prop.source_name}</td>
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
                                    target_name: found?.name ?? newPath,
                                    rule: "MANUAL_REPAIR",
                                    reason: "Operator re-assigned target feed",
                                  }
                                : item
                            )
                          );
                        }}
                        className="rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-950"
                      >
                        {availableTargetPool.map((t) => (
                          <option key={t.path} value={t.path}>
                            {t.name}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="px-2.5 py-2 whitespace-nowrap">
                      <div className="flex items-center gap-1.5">
                        <StatusBadge status={prop.status} />
                        <span className="font-mono text-[11px] text-slate-500 tabular-nums">
                          {Math.round(prop.confidence * 100)}%
                        </span>
                      </div>
                    </td>
                    <td className="px-2.5 py-2 text-[11px] text-slate-600 dark:text-slate-400 max-w-xs">
                      <code className="text-[10px]">{prop.rule}</code>: {prop.reason}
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
                        className="w-32 rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-950"
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {((inspection?.unpaired_source?.length ?? 0) > 0 || (inspection?.unpaired_target?.length ?? 0) > 0) && (
            <div className="rounded border border-amber-300 bg-amber-50/80 p-3 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
              <div className="font-semibold">Unpaired / Orphan Files Detected:</div>
              <div className="mt-1 space-y-1">
                {(inspection?.unpaired_source ?? []).map((p) => {
                  const name = p.split(/[\\/]/).pop() ?? p;
                  const alreadyAdded = proposals.some((pr) => pr.source_path === p);
                  return (
                    <div key={p} className="flex items-center justify-between font-mono text-[11px]">
                      <span>Source Orphan: {name}</span>
                      {!alreadyAdded && availableTargetPool.length > 0 && (
                        <button
                          type="button"
                          onClick={() => handleAddOrphanAsPair(p)}
                          className="rounded border border-amber-700 px-2 py-0.5 font-sans text-[11px] font-medium hover:bg-amber-100 dark:hover:bg-amber-900"
                        >
                          Manual Pair...
                        </button>
                      )}
                    </div>
                  );
                })}
                {(inspection?.unpaired_target ?? []).map((p) => (
                  <div key={p} className="font-mono text-[11px]">
                    Target Orphan: {p.split(/[\\/]/).pop() ?? p}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Manifest Inspection Preview */}
      {inspection && inspection.mode === "manifest" && inspection.jobs && (
        <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold mb-2">
            Validated Manifest Jobs ({inspection.job_count})
          </h3>
          <div className="overflow-x-auto rounded border border-slate-200 dark:border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100 dark:bg-slate-800">
                <tr>
                  <th className="px-3 py-1.5">#</th>
                  <th className="px-3 py-1.5">Feed</th>
                  <th className="px-3 py-1.5">Keys</th>
                  <th className="px-3 py-1.5">Dup Policy</th>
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
        </div>
      )}

      <FileBrowserModal
        open={browserTarget !== null}
        selectKind={mode === "folder" && browserTarget !== "manifest" ? "directory" : "file"}
        title={
          browserTarget === "src"
            ? "Select Source Input"
            : browserTarget === "tgt"
            ? "Select Target Input"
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
