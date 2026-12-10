import React, { useState } from "react";
import { ArrowLeft, Check, Key, Play, Plus, Save, ShieldAlert, Trash2 } from "lucide-react";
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
}) => {
  const [mapSrcInput, setMapSrcInput] = useState("");
  const [mapTgtInput, setMapTgtInput] = useState("");
  const [tolColInput, setTolColInput] = useState("");
  const [tolAbsInput, setTolAbsInput] = useState("0.01");
  const [tolRelInput, setTolRelInput] = useState("0");

  const [newProfName, setNewProfName] = useState("");
  const [newProfDesc, setNewProfDesc] = useState("");
  const [profSavedMsg, setProfSavedMsg] = useState<string | null>(null);

  const inspectedSrcCols =
    inspection?.source?.columns.map((c) => c.canonical_name) ?? [];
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

  return (
    <div className="space-y-5" data-testid="rule-studio-page">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={onBackToSetup}
          className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Input &amp; Pair Setup
        </button>

        <div className="flex items-center gap-2">
          <select
            aria-label="Load saved rule profile"
            value={selectedProfileId ?? ""}
            onChange={(e) => {
              const found = profiles.find((p) => p.profile_id === e.target.value);
              if (found) onApplyProfile(found);
            }}
            className="rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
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
            className="inline-flex items-center gap-1.5 rounded bg-sky-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {launching ? "Starting..." : "Launch Reconciliation Run"}
          </button>
        </div>
      </div>

      {/* 1. Primary Key Discovery & Selection */}
      <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <Key className="h-4 w-4 text-amber-600" />
          <h3 className="text-sm font-semibold">1. Primary Key / Composite Key Policy</h3>
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-400">
            Explicit Primary Key Columns (comma-separated; leave empty for verified Auto-PK per feed)
          </label>
          <input
            type="text"
            data-testid="rule-keys-input"
            placeholder="e.g. ORDER_ID, LINE_NUM (empty = Auto-PK with full-data uniqueness check)"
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

      {/* 2. Numeric Tolerances & Normalization Semantics */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold">2. Decimal-Safe Numeric Tolerances</h3>
          <p className="text-[11px] text-slate-500">
            Formula: <code>|src - tgt| &le; max(abs_tol, rel_tol &times; max(|src|, |tgt|))</code> evaluated via{" "}
            <code>DECIMAL(38,18)</code> exact arithmetic. Never equates leading-zero string codes (e.g. <code>00123</code>).
          </p>
          <div className="grid grid-cols-3 gap-2.5 text-xs">
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-400">Global Abs Tol</label>
              <input
                type="number"
                step="any"
                min="0"
                data-testid="abs-tol-input"
                value={rules.abs_tol}
                onChange={(e) =>
                  setRules((p) => ({ ...p, abs_tol: Math.max(0, Number(e.target.value) || 0) }))
                }
                className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-400">Global Rel Tol</label>
              <input
                type="number"
                step="any"
                min="0"
                data-testid="rel-tol-input"
                value={rules.rel_tol}
                onChange={(e) =>
                  setRules((p) => ({ ...p, rel_tol: Math.max(0, Number(e.target.value) || 0) }))
                }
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
          </div>

          <div className="pt-1">
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-400">
              Per-Column Tolerance Override
            </label>
            <div className="mt-1 flex gap-1.5">
              <input
                type="text"
                placeholder="COLUMN_NAME"
                value={tolColInput}
                onChange={(e) => setTolColInput(e.target.value)}
                className="flex-1 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-mono dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                type="number"
                step="any"
                min="0"
                placeholder="abs"
                value={tolAbsInput}
                onChange={(e) => setTolAbsInput(e.target.value)}
                className="w-20 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-mono dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                type="number"
                step="any"
                min="0"
                placeholder="rel"
                value={tolRelInput}
                onChange={(e) => setTolRelInput(e.target.value)}
                className="w-20 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-mono dark:border-slate-700 dark:bg-slate-950"
              />
              <button
                type="button"
                onClick={handleAddColTol}
                className="rounded border border-slate-300 bg-slate-100 px-2.5 py-1 text-xs font-medium hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800"
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>
            {Object.entries(rules.col_tolerances).length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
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
          </div>
        </div>

        {/* 3. Normalization, Duplicate, Date & Execution Policies */}
        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold">3. Normalization, Dates &amp; Duplicate Policies</h3>
          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-400">Duplicate Key Policy</label>
              <select
                aria-label="Duplicate key policy"
                data-testid="dup-mode-select"
                value={rules.dup_mode}
                onChange={(e) => setRules((p) => ({ ...p, dup_mode: e.target.value as any }))}
                className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1.5 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="first">first (Compare 1st, isolate extra dups)</option>
                <option value="multiset">multiset (1-to-1 deterministic pairing)</option>
                <option value="error">error (Fail pair immediately on dups)</option>
              </select>
            </div>

            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-400">
                Ambiguous Date Policy
              </label>
              <select
                aria-label="Ambiguous date policy"
                value={rules.date_order}
                onChange={(e) => setRules((p) => ({ ...p, date_order: e.target.value as any }))}
                className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1.5 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="MDY">Month-First (MM/DD/YYYY)</option>
                <option value="DMY">Day-First (DD-MM-YYYY)</option>
                <option value="ISO_ONLY">ISO Only (YYYY-MM-DD)</option>
              </select>
            </div>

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
          </div>

          <div className="grid grid-cols-2 gap-2 pt-1 text-xs">
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={rules.normalize_dates}
                onChange={(e) => setRules((p) => ({ ...p, normalize_dates: e.target.checked }))}
              />
              Normalize pure dates (timestamps stay distinct)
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
                checked={rules.no_trim}
                onChange={(e) => setRules((p) => ({ ...p, no_trim: e.target.checked }))}
              />
              Preserve leading/trailing whitespace
            </label>
          </div>
        </div>
      </div>

      {/* 4. Column Mapping & Exclusion Rules */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold">4. Source-to-Target Column Mapping</h3>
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

          <div className="grid grid-cols-1 gap-2 pt-1 text-xs">
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-400">
                Ignored Columns (comma-separated; Primary Keys are protected from accidental exclusion)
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
          </div>
        </div>

        {/* 5. PII Presentation Masking & Save Reusable Profile */}
        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-1.5">
            <ShieldAlert className="h-4 w-4 text-sky-600" />
            <h3 className="text-sm font-semibold">5. PII Masking &amp; Reusable Profile</h3>
          </div>
          <label className="inline-flex items-center gap-2 text-xs font-medium">
            <input
              type="checkbox"
              checked={rules.pii_mask_enabled}
              onChange={(e) => setRules((p) => ({ ...p, pii_mask_enabled: e.target.checked }))}
            />
            Mask PII values in UI Diff Explorer, Excel, HTML Audit Record, and Diff Exports
          </label>
          <p className="text-[11px] text-slate-500">
            Scope disclosure: comparisons still run on exact unmasked values inside DuckDB. Presentation masking
            redacts non-key values in persisted diff views and exports; it does not encrypt or erase original source
            files on disk.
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
    </div>
  );
};
