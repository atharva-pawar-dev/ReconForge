import React, { useState } from "react";
import { ArrowLeft, Check, ChevronDown, ChevronRight, Key, Play, PlayCircle, Plus, Save, ShieldAlert, Sliders, Trash2 } from "lucide-react";
import type { InspectResponse, RuleSettings, SavedProfile } from "../api/types";
import { parseCsvTokens, validateColumnMapCollisions } from "../utils/validation";

interface RuleStudioPageProps {
  rules: RuleSettings;
  setRules: React.Dispatch<React.SetStateAction<RuleSettings>>;
  inspection: InspectResponse | null;
  profiles: SavedProfile[];
  selectedProfileId: string | null;
  onApplyProfile: (prof: SavedProfile) => void;
  onSaveProfile: (name: string, description: string) => Promise<void>;
  onBackToSetup: () => void;
  onLaunchRun: () => Promise<void>;
  launching: boolean;
  onOpenTutorialChapter?: (chapterId: string) => void;
}

export const RuleStudioPage: React.FC<RuleStudioPageProps> = ({
  rules,
  setRules,
  inspection,
  profiles,
  selectedProfileId,
  onApplyProfile,
  onSaveProfile,
  onBackToSetup,
  onLaunchRun,
  launching,
  onOpenTutorialChapter,
}) => {
  const [mapSrcInput, setMapSrcInput] = useState("");
  const [mapTgtInput, setMapTgtInput] = useState("");
  const [tolColInput, setTolColInput] = useState("");
  const [tolAbsInput, setTolAbsInput] = useState("0.01");
  const [tolRelInput, setTolRelInput] = useState("0");
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [newProfName, setNewProfName] = useState("");
  const [newProfDesc, setNewProfDesc] = useState("");
  const [profSavedMsg, setProfSavedMsg] = useState<string | null>(null);

  const inspectedSrcCols = inspection?.source?.columns.map((c) => c.canonical_name) ?? [];
  const colMapErrors = validateColumnMapCollisions(rules.col_map, inspectedSrcCols);

  const handleAddColMap = () => {
    const s = mapSrcInput.trim().toUpperCase();
    const t = mapTgtInput.trim().toUpperCase();
    if (!s || !t) return;
    setRules((prev) => ({
      ...prev,
      col_map: { ...prev.col_map, [s]: t },
    }));
    setMapSrcInput("");
    setMapTgtInput("");
  };

  const handleAddColTol = () => {
    const c = tolColInput.trim().toUpperCase();
    const a = Number(tolAbsInput);
    const r = Number(tolRelInput);
    if (!c || Number.isNaN(a) || Number.isNaN(r) || a < 0 || r < 0) return;
    setRules((prev) => ({
      ...prev,
      col_tolerances: {
        ...prev.col_tolerances,
        [c]: { abs_tol: a, rel_tol: r },
      },
    }));
    setTolColInput("");
  };

  const advancedCount =
    Object.keys(rules.col_tolerances).length +
    rules.ignore_patterns.length +
    (rules.max_mismatch_pct > 0 ? 1 : 0) +
    (rules.memory_limit !== "2GB" ? 1 : 0) +
    (rules.parallel_jobs !== 2 ? 1 : 0) +
    (rules.short_row_policy !== "pad" ? 1 : 0);

  return (
    <div className="space-y-5" data-testid="rule-studio-page">
      <div className="rf-ceramic rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
            Step 4 — Configure Validation Rules
          </div>
          <p className="text-xs text-[var(--rf-text-secondary)]">
            Essential key, tolerance, normalization, and mapping settings first; expand Advanced Configuration when
            tuning resources or custom column tolerances.
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-[var(--rf-text-secondary)]">
            <span className="rounded-full bg-[var(--rf-pill)] px-2.5 py-0.5">
              PK: {rules.key_columns.length ? rules.key_columns.join(", ") : "Auto-PK"}
            </span>
            <span className="rounded-full bg-[var(--rf-pill)] px-2.5 py-0.5">
              abs={rules.abs_tol} / rel={rules.rel_tol}
            </span>
            <span className="rounded-full bg-[var(--rf-pill)] px-2.5 py-0.5">dup={rules.dup_mode}</span>
            <span className="rounded-full bg-[var(--rf-pill)] px-2.5 py-0.5">date={rules.date_order}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onBackToSetup}
            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-strong)] px-3.5 py-1.5 text-xs font-medium text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Input Setup
          </button>

          <select
            aria-label="Load saved rule profile"
            value={selectedProfileId ?? ""}
            onChange={(e) => {
              const found = profiles.find((p) => p.profile_id === e.target.value);
              if (found) onApplyProfile(found);
            }}
            className="rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-strong)] px-3 py-1.5 text-xs text-[var(--rf-text)]"
          >
            <option value="">Load Saved Profile...</option>
            {profiles.map((p) => (
              <option key={p.profile_id} value={p.profile_id}>
                {p.name} (v{p.version})
              </option>
            ))}
          </select>

          <button
            type="button"
            data-testid="rule-studio-launch-btn"
            disabled={launching || colMapErrors.length > 0}
            onClick={() => void onLaunchRun()}
            className="rf-btn-primary inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {launching ? "Starting..." : "Launch Reconciliation Run"}
          </button>
        </div>
      </div>

      {/* Essential 1: Primary Key Discovery & Selection */}
      <div className="rf-ceramic rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Key className="h-4 w-4 text-amber-600" />
            <h3 className="text-sm font-semibold">1. Primary Key / Composite Key Policy</h3>
          </div>
          {onOpenTutorialChapter && (
            <button
              type="button"
              onClick={() => onOpenTutorialChapter("inspect-keys")}
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-sky-700 hover:underline dark:text-sky-400"
            >
              <PlayCircle className="h-3.5 w-3.5" />
              Watch: Primary Keys &amp; Discovery
            </button>
          )}
        </div>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Primary keys match corresponding rows between Source and Target regardless of file ordering. Leave empty to let
          ReconForge automatically discover and verify 100%-unique keys per feed.
        </p>
        <div>
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-400">
            Explicit Primary Key Columns (comma-separated; empty = Auto-PK)
          </label>
          <input
            type="text"
            data-testid="rule-keys-input"
            placeholder="e.g. ORDER_ID, LINE_NUM (empty = Auto-PK with full-data uniqueness verification)"
            value={rules.key_columns.join(", ")}
            onChange={(e) =>
              setRules((prev) => ({
                ...prev,
                key_columns: parseCsvTokens(e.target.value).map((k) => k.toUpperCase()),
              }))
            }
            className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-mono dark:border-slate-700 dark:bg-slate-950"
          />
        </div>

        {inspection?.pk_candidates && inspection.pk_candidates.length > 0 && (
          <div className="overflow-x-auto rounded border border-slate-200 dark:border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100 dark:bg-slate-800">
                <tr>
                  <th className="px-2.5 py-1.5">Candidate Key(s)</th>
                  <th className="px-2.5 py-1.5 text-right">Uniqueness (Src / Tgt)</th>
                  <th className="px-2.5 py-1.5 text-right">Null Rate</th>
                  <th className="px-2.5 py-1.5 text-right">Key Overlap</th>
                  <th className="px-2.5 py-1.5">Verification</th>
                  <th className="px-2.5 py-1.5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {inspection.pk_candidates.slice(0, 5).map((cand) => {
                  const joined = cand.columns.join(", ");
                  const isSelected = rules.key_columns.join(",") === cand.columns.join(",");
                  return (
                    <tr key={joined}>
                      <td className="px-2.5 py-1.5 font-mono font-semibold">{joined}</td>
                      <td className="px-2.5 py-1.5 text-right font-mono tabular-nums">
                        {(cand.uniqueness_rate_src * 100).toFixed(2)}% / {(cand.uniqueness_rate_tgt * 100).toFixed(2)}%
                      </td>
                      <td className="px-2.5 py-1.5 text-right font-mono tabular-nums">
                        {(Math.max(cand.null_rate_src, cand.null_rate_tgt) * 100).toFixed(2)}%
                      </td>
                      <td className="px-2.5 py-1.5 text-right font-mono tabular-nums">
                        {cand.overlap_count.toLocaleString()} ({(cand.overlap_rate * 100).toFixed(1)}%)
                      </td>
                      <td className="px-2.5 py-1.5 text-[11px]">
                        {cand.verified_full_data ? "Full-Data Verified" : "Sampled Preview (verified on run)"}
                      </td>
                      <td className="px-2.5 py-1.5 text-right">
                        <button
                          type="button"
                          onClick={() => setRules((prev) => ({ ...prev, key_columns: cand.columns }))}
                          className="inline-flex items-center gap-1 rounded border border-sky-600 px-2 py-0.5 text-[11px] font-medium text-sky-700 hover:bg-sky-50 dark:text-sky-300"
                        >
                          {isSelected && <Check className="h-3 w-3" />}
                          {isSelected ? "Selected" : "Use Key"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Essential 2 & 3: Numeric Tolerances & Normalization/Duplicates */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rf-ceramic rounded-2xl p-4 space-y-3">
          <h3 className="text-sm font-semibold">2. Numeric Comparison Tolerances</h3>
          <p className="text-[11px] text-[var(--rf-text-secondary)]">
            Default <code>0</code> means exact equality. Allow small rounding differences using exact{" "}
            <code>DECIMAL(38,18)</code> arithmetic; unsigned leading-zero codes (<code>00123</code>) stay exact strings.
          </p>
          <div className="grid grid-cols-2 gap-3 text-xs">
            <div>
              <label className="block font-medium text-[var(--rf-text-secondary)]">
                Global Absolute Tolerance
              </label>
              <input
                type="number"
                step="any"
                min="0"
                data-testid="abs-tol-input"
                value={rules.abs_tol}
                onChange={(e) =>
                  setRules((p) => ({ ...p, abs_tol: Math.max(0, Number(e.target.value) || 0) }))
                }
                className="mt-1 w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 font-mono text-[var(--rf-text)]"
              />
              <span className="text-[10px] text-[var(--rf-text-muted)]">e.g. 0.01 allows $0.01 rounding delta</span>
            </div>
            <div>
              <label className="block font-medium text-[var(--rf-text-secondary)]">
                Global Relative Tolerance
              </label>
              <input
                type="number"
                step="any"
                min="0"
                data-testid="rel-tol-input"
                value={rules.rel_tol}
                onChange={(e) =>
                  setRules((p) => ({ ...p, rel_tol: Math.max(0, Number(e.target.value) || 0) }))
                }
                className="mt-1 w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 font-mono text-[var(--rf-text)]"
              />
              <span className="text-[10px] text-[var(--rf-text-muted)]">e.g. 0.001 allows 0.1% delta</span>
            </div>
          </div>
        </div>

        <div className="rf-ceramic rounded-2xl p-4 space-y-3">
          <h3 className="text-sm font-semibold">3. Normalization, Nulls &amp; Duplicate Keys</h3>
          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <div>
              <label className="block font-medium text-[var(--rf-text-secondary)]">Duplicate Key Policy</label>
              <select
                aria-label="Duplicate key policy"
                data-testid="dup-mode-select"
                value={rules.dup_mode}
                onChange={(e) => setRules((p) => ({ ...p, dup_mode: e.target.value as RuleSettings["dup_mode"] }))}
                className="mt-1 w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 text-[var(--rf-text)]"
              >
                <option value="first">first (Compare 1st, report extra dups)</option>
                <option value="multiset">multiset (1-to-1 deterministic pairing)</option>
                <option value="error">error (Fail pair immediately on dups)</option>
              </select>
            </div>

            <div>
              <label className="block font-medium text-[var(--rf-text-secondary)]">Ambiguous Date Order</label>
              <select
                aria-label="Ambiguous date policy"
                value={rules.date_order}
                onChange={(e) => setRules((p) => ({ ...p, date_order: e.target.value as RuleSettings["date_order"] }))}
                className="mt-1 w-full rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 text-[var(--rf-text)]"
              >
                <option value="MDY">Month-First (MM/DD/YYYY)</option>
                <option value="DMY">Day-First (DD-MM-YYYY)</option>
                <option value="ISO_ONLY">ISO Only (YYYY-MM-DD)</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 pt-1 text-xs">
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={rules.normalize_dates}
                onChange={(e) => setRules((p) => ({ ...p, normalize_dates: e.target.checked }))}
              />
              Normalize date formats
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={rules.normalize_booleans}
                onChange={(e) => setRules((p) => ({ ...p, normalize_booleans: e.target.checked }))}
              />
              Normalize booleans (Y/N, true/false)
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={rules.case_sensitive}
                onChange={(e) => setRules((p) => ({ ...p, case_sensitive: e.target.checked }))}
              />
              Case-sensitive text comparison
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={rules.treat_nan_as_null}
                onChange={(e) => setRules((p) => ({ ...p, treat_nan_as_null: e.target.checked }))}
              />
              Treat NaN / empty tokens as NULL
            </label>
          </div>
        </div>
      </div>

      {/* Essential 4 & 5: Column Mapping & Save Profile */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rf-ceramic rounded-2xl p-4 space-y-3">
          <h3 className="text-sm font-semibold">4. Column Mapping &amp; Exclusions</h3>
          <div className="flex gap-2">
            <input
              type="text"
              placeholder="SOURCE_COL"
              value={mapSrcInput}
              onChange={(e) => setMapSrcInput(e.target.value)}
              className="flex-1 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-mono dark:border-slate-700 dark:bg-slate-950"
            />
            <span className="self-center text-xs text-slate-400">&rarr;</span>
            <input
              type="text"
              placeholder="TARGET_COL"
              value={mapTgtInput}
              onChange={(e) => setMapTgtInput(e.target.value)}
              className="flex-1 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-mono dark:border-slate-700 dark:bg-slate-950"
            />
            <button
              type="button"
              onClick={handleAddColMap}
              className="rounded border border-slate-300 bg-slate-100 px-2.5 py-1 text-xs font-medium hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800"
            >
              Add
            </button>
          </div>

          {colMapErrors.length > 0 && (
            <div className="rounded border border-rose-300 bg-rose-50 p-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200">
              {colMapErrors.map((e, i) => (
                <div key={i}>&bull; {e}</div>
              ))}
            </div>
          )}

          {Object.entries(rules.col_map).length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(rules.col_map).map(([s, t]) => (
                <span
                  key={s}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-800"
                >
                  {s} &rarr; {t}
                  <button
                    type="button"
                    aria-label={`Delete mapping ${s}`}
                    onClick={() =>
                      setRules((p) => {
                        const next = { ...p.col_map };
                        delete next[s];
                        return { ...p, col_map: next };
                      })
                    }
                  >
                    <Trash2 className="h-3 w-3 text-rose-500" />
                  </button>
                </span>
              ))}
            </div>
          )}

          <div className="text-xs">
            <label className="block font-medium text-slate-600 dark:text-slate-400">
              Ignored Columns (comma-separated; Primary Keys remain protected)
            </label>
            <input
              type="text"
              placeholder="e.g. ETL_BATCH_ID, UPDATED_BY"
              value={rules.ignore_columns.join(", ")}
              onChange={(e) =>
                setRules((p) => ({
                  ...p,
                  ignore_columns: parseCsvTokens(e.target.value).map((c) => c.toUpperCase()),
                }))
              }
              className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
            />
          </div>
        </div>

        <div className="rf-ceramic rounded-2xl p-4 space-y-3">
          <div className="flex items-center gap-1.5">
            <ShieldAlert className="h-4 w-4 text-[var(--rf-accent)]" />
            <h3 className="text-sm font-semibold">5. PII Masking &amp; Reusable Profile</h3>
          </div>
          <label className="inline-flex items-center gap-2 text-xs font-medium">
            <input
              type="checkbox"
              checked={rules.pii_mask_enabled}
              onChange={(e) => setRules((p) => ({ ...p, pii_mask_enabled: e.target.checked }))}
            />
            Mask PII values in UI Diff Explorer, Excel, and HTML Audit Exports
          </label>
          <p className="text-[11px] text-slate-500">
            Comparisons still verify exact underlying values inside DuckDB; presentation masking redacts non-key
            values in outputs without modifying original input files.
          </p>
          {rules.pii_mask_enabled && (
            <input
              type="text"
              placeholder="Columns to mask (empty = auto-detect NAME, ADDR, EMAIL, SSN, PHONE...)"
              value={rules.pii_mask_columns.join(", ")}
              onChange={(e) =>
                setRules((p) => ({
                  ...p,
                  pii_mask_columns: parseCsvTokens(e.target.value).map((c) => c.toUpperCase()),
                }))
              }
              className="w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-mono dark:border-slate-700 dark:bg-slate-950"
            />
          )}

          <div className="border-t border-slate-200 pt-3 space-y-2 dark:border-slate-800">
            <div className="text-xs font-semibold">Save Current Rules as Versioned Profile (.recon.json)</div>
            <div className="flex gap-2">
              <input
                type="text"
                data-testid="quick-profile-name"
                placeholder="Profile name..."
                value={newProfName}
                onChange={(e) => setNewProfName(e.target.value)}
                className="flex-1 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                type="text"
                placeholder="Short description..."
                value={newProfDesc}
                onChange={(e) => setNewProfDesc(e.target.value)}
                className="flex-1 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
              />
              <button
                type="button"
                data-testid="quick-save-profile-btn"
                disabled={!newProfName.trim()}
                onClick={async () => {
                  await onSaveProfile(newProfName.trim(), newProfDesc.trim());
                  setProfSavedMsg(`Saved profile "${newProfName.trim()}"`);
                  setNewProfName("");
                  setNewProfDesc("");
                }}
                className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-3 py-1 text-xs font-semibold hover:bg-slate-200 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800"
              >
                <Save className="h-3.5 w-3.5" /> Save
              </button>
            </div>
            {profSavedMsg && <div className="text-xs text-emerald-600 dark:text-emerald-400">{profSavedMsg}</div>}
          </div>
        </div>
      </div>

      {/* Expandable Advanced Configuration */}
      <div className="rf-ceramic rounded-2xl overflow-hidden">
        <button
          type="button"
          data-testid="toggle-advanced-rules-btn"
          aria-expanded={showAdvanced}
          onClick={() => setShowAdvanced((s) => !s)}
          className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800/40"
        >
          <span className="inline-flex items-center gap-2">
            <Sliders className="h-3.5 w-3.5 text-sky-600" />
            Advanced Configuration (Per-Column Tolerances, Whitespace, Workers, Memory &amp; Patterns)
            {advancedCount > 0 && (
              <span className="rounded bg-sky-100 px-1.5 py-0.5 font-mono text-[10px] text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                {advancedCount} customized
              </span>
            )}
          </span>
          {showAdvanced ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        </button>

        {showAdvanced && (
          <div className="border-t border-slate-200 p-4 space-y-4 text-xs dark:border-slate-800">
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <div className="space-y-2">
                <label className="block font-semibold text-slate-700 dark:text-slate-300">
                  Per-Column Tolerance Override
                </label>
                <div className="flex gap-1.5">
                  <input
                    type="text"
                    placeholder="COLUMN_NAME"
                    value={tolColInput}
                    onChange={(e) => setTolColInput(e.target.value)}
                    className="flex-1 rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                  />
                  <input
                    type="number"
                    step="any"
                    min="0"
                    placeholder="abs"
                    value={tolAbsInput}
                    onChange={(e) => setTolAbsInput(e.target.value)}
                    className="w-20 rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                  />
                  <input
                    type="number"
                    step="any"
                    min="0"
                    placeholder="rel"
                    value={tolRelInput}
                    onChange={(e) => setTolRelInput(e.target.value)}
                    className="w-20 rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                  />
                  <button
                    type="button"
                    onClick={handleAddColTol}
                    className="rounded border border-slate-300 bg-slate-100 px-2.5 py-1 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800"
                  >
                    <Plus className="h-3.5 w-3.5" />
                  </button>
                </div>

                {Object.entries(rules.col_tolerances).length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {Object.entries(rules.col_tolerances).map(([col, spec]) => (
                      <span
                        key={col}
                        className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-800"
                      >
                        {col}: abs={spec.abs_tol}, rel={spec.rel_tol}
                        <button
                          type="button"
                          aria-label={`Remove tolerance for ${col}`}
                          onClick={() =>
                            setRules((p) => {
                              const next = { ...p.col_tolerances };
                              delete next[col];
                              return { ...p, col_tolerances: next };
                            })
                          }
                        >
                          <Trash2 className="h-3 w-3 text-rose-500" />
                        </button>
                      </span>
                    ))}
                  </div>
                )}

                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-400">
                    Wildcard Ignore Patterns (e.g. *_TS, LOAD_*)
                  </label>
                  <input
                    type="text"
                    placeholder="*_TS, LOAD_*"
                    value={rules.ignore_patterns.join(", ")}
                    onChange={(e) =>
                      setRules((p) => ({
                        ...p,
                        ignore_patterns: parseCsvTokens(e.target.value).map((c) => c.toUpperCase()),
                      }))
                    }
                    className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="block font-medium text-slate-600 dark:text-slate-400">
                      Bulk Pairing Prefixes (comma-separated)
                    </label>
                    <input
                      type="text"
                      data-testid="rule-pair-prefixes-input"
                      placeholder="e.g. McLiveboard_archives, PROD_EXT"
                      value={rules.pair_prefixes.join(", ")}
                      onChange={(e) =>
                        setRules((p) => ({
                          ...p,
                          pair_prefixes: parseCsvTokens(e.target.value),
                        }))
                      }
                      className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-600 dark:text-slate-400">
                      Environment Aliases (boundary-only, e.g. aws, gcp)
                    </label>
                    <input
                      type="text"
                      data-testid="rule-env-aliases-input"
                      placeholder="e.g. aws, gcp, s3, gcs"
                      value={(rules.environment_aliases ?? []).join(", ")}
                      onChange={(e) =>
                        setRules((p) => ({
                          ...p,
                          environment_aliases: parseCsvTokens(e.target.value),
                        }))
                      }
                      className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-400">Parallel Workers</label>
                  <input
                    type="number"
                    min="1"
                    max="16"
                    value={rules.parallel_jobs}
                    onChange={(e) =>
                      setRules((p) => ({ ...p, parallel_jobs: Math.max(1, Number(e.target.value) || 1) }))
                    }
                    className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-400">DuckDB Worker Memory</label>
                  <input
                    type="text"
                    value={rules.memory_limit}
                    onChange={(e) => setRules((p) => ({ ...p, memory_limit: e.target.value }))}
                    className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-400">Max Mismatch %</label>
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    max="100"
                    value={rules.max_mismatch_pct}
                    onChange={(e) =>
                      setRules((p) => ({
                        ...p,
                        max_mismatch_pct: Math.min(100, Math.max(0, Number(e.target.value) || 0)),
                      }))
                    }
                    className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-400">Short Row Policy</label>
                  <select
                    value={rules.short_row_policy}
                    onChange={(e) =>
                      setRules((p) => ({
                        ...p,
                        short_row_policy: e.target.value as RuleSettings["short_row_policy"],
                      }))
                    }
                    className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="pad">pad (Repair missing tail cells)</option>
                    <option value="quarantine">quarantine (Isolate malformed rows)</option>
                    <option value="error">error (Fail on malformed CSV row)</option>
                  </select>
                </div>
                <label className="col-span-2 inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={rules.no_trim}
                    onChange={(e) => setRules((p) => ({ ...p, no_trim: e.target.checked }))}
                  />
                  Preserve leading/trailing whitespace (disable trim normalization)
                </label>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
