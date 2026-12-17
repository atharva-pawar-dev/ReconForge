import React, { useRef, useState } from "react";
import { Check, Copy, Download, Edit3, Plus, Trash2, Upload } from "lucide-react";
import { apiClient } from "../api/client";
import { DEFAULT_RULES, type RuleSettings, type SavedProfile } from "../api/types";
import { parseCsvTokens } from "../utils/validation";

interface ProfilesPageProps {
  profiles: SavedProfile[];
  onRefreshProfiles: () => Promise<void>;
  onApplyProfileToSetup: (prof: SavedProfile) => void;
}

export const ProfilesPage: React.FC<ProfilesPageProps> = ({
  profiles,
  onRefreshProfiles,
  onApplyProfileToSetup,
}) => {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [draftRules, setDraftRules] = useState<RuleSettings>({ ...DEFAULT_RULES });
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const startCreate = () => {
    setEditingId("__new__");
    setName("");
    setDescription("");
    setDraftRules({ ...DEFAULT_RULES });
    setError(null);
  };

  const startEdit = (p: SavedProfile) => {
    setEditingId(p.profile_id);
    setName(p.name);
    setDescription(p.description);
    setDraftRules({ ...DEFAULT_RULES, ...p.rules });
    setError(null);
  };

  const handleDuplicate = async (p: SavedProfile) => {
    setError(null);
    try {
      await apiClient.createProfile({
        name: `${p.name} (Copy)`,
        description: p.description,
        rules: p.rules,
      });
      await onRefreshProfiles();
      setMessage(`Duplicated "${p.name}".`);
    } catch (err: any) {
      setError(err?.message ?? "Failed to duplicate profile.");
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      if (editingId === "__new__") {
        await apiClient.createProfile({ name: name.trim(), description: description.trim(), rules: draftRules });
        setMessage(`Created profile "${name.trim()}".`);
      } else if (editingId) {
        await apiClient.updateProfile(editingId, {
          name: name.trim(),
          description: description.trim(),
          rules: draftRules,
        });
        setMessage(`Updated profile "${name.trim()}".`);
      }
      setEditingId(null);
      await onRefreshProfiles();
    } catch (err: any) {
      setError(err?.message ?? "Failed to save profile.");
    }
  };

  const handleDelete = async (profileId: string) => {
    setError(null);
    try {
      await apiClient.deleteProfile(profileId);
      await onRefreshProfiles();
      setMessage("Deleted profile.");
    } catch (err: any) {
      setError(err?.message ?? "Failed to delete profile.");
    }
  };

  const handleImportFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const imported = await apiClient.importProfile(parsed);
      await onRefreshProfiles();
      setMessage(`Imported profile "${imported.name}" (${imported.profile_id}).`);
    } catch (err: any) {
      setError(err?.message ?? "Invalid .recon.json profile file.");
    } finally {
      e.target.value = "";
    }
  };

  return (
    <div className="space-y-4" data-testid="profiles-page">
      <div className="rf-ceramic flex flex-wrap items-center justify-between gap-2 rounded-2xl p-4">
        <div>
          <h2 className="text-sm font-bold">Saved Reconciliation Profiles (.recon.json)</h2>
          <p className="text-xs text-slate-500">
            Versioned, portable comparison rules for repeatable migration UAT cycles
          </p>
        </div>

        <div className="flex items-center gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept=".json,.recon.json"
            onChange={handleImportFile}
            className="hidden"
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-slate-100 px-3 py-1.5 text-xs font-semibold hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800"
          >
            <Upload className="h-3.5 w-3.5" /> Import .recon.json
          </button>
          <button
            type="button"
            data-testid="new-profile-btn"
            onClick={startCreate}
            className="inline-flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
          >
            <Plus className="h-3.5 w-3.5" /> New Profile
          </button>
        </div>
      </div>

      {message && (
        <div className="rounded border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200">
          {message}
        </div>
      )}
      {error && (
        <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
          {error}
        </div>
      )}

      {editingId && (
        <form
          onSubmit={handleSave}
          className="rounded-lg border border-sky-300 bg-white p-4 space-y-3 dark:border-sky-800 dark:bg-slate-900"
        >
          <h3 className="text-xs font-bold uppercase tracking-wider text-sky-700 dark:text-sky-400">
            {editingId === "__new__" ? "Create New Profile" : `Edit Profile (${editingId})`}
          </h3>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 text-xs">
            <div>
              <label className="block font-semibold">Profile Name</label>
              <input
                required
                type="text"
                data-testid="profile-form-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="block font-semibold">Description</label>
              <input
                type="text"
                data-testid="profile-form-desc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="block font-semibold">Default Primary Keys (comma-separated)</label>
              <input
                type="text"
                value={draftRules.key_columns.join(", ")}
                onChange={(e) =>
                  setDraftRules((p) => ({
                    ...p,
                    key_columns: parseCsvTokens(e.target.value).map((k) => k.toUpperCase()),
                  }))
                }
                className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 font-mono dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="block font-semibold">Abs Tol</label>
                <input
                  type="number"
                  step="any"
                  min="0"
                  value={draftRules.abs_tol}
                  onChange={(e) => setDraftRules((p) => ({ ...p, abs_tol: Number(e.target.value) || 0 }))}
                  className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1.5 font-mono dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="block font-semibold">Rel Tol</label>
                <input
                  type="number"
                  step="any"
                  min="0"
                  value={draftRules.rel_tol}
                  onChange={(e) => setDraftRules((p) => ({ ...p, rel_tol: Number(e.target.value) || 0 }))}
                  className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1.5 font-mono dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="block font-semibold">Dup Policy</label>
                <select
                  value={draftRules.dup_mode}
                  onChange={(e) => setDraftRules((p) => ({ ...p, dup_mode: e.target.value as any }))}
                  className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-2 py-1.5 dark:border-slate-700 dark:bg-slate-950"
                >
                  <option value="first">first</option>
                  <option value="multiset">multiset</option>
                  <option value="error">error</option>
                </select>
              </div>
            </div>
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditingId(null)}
              className="rounded border border-slate-300 px-3 py-1 text-xs font-medium dark:border-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              data-testid="profile-form-save"
              className="rf-btn-primary rounded-full px-4 py-1 text-xs font-semibold"
            >
              Save Profile
            </button>
          </div>
        </form>
      )}

      {profiles.length === 0 ? (
        <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900">
          No saved profiles yet. Create a profile here or save rules directly from Rule Studio.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
          {profiles.map((p) => (
            <div
              key={p.profile_id}
              data-testid={`profile-card-${p.name}`}
              className="rf-ceramic rounded-[20px] p-4 space-y-2.5"
            >
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-bold text-[var(--rf-text)]">{p.name}</span>
                    <span className="rounded-full bg-[var(--rf-mint-surface)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[#1B7A43] dark:text-emerald-300">
                      v{p.version}
                    </span>
                  </div>
                  <p className="text-xs text-[var(--rf-text-muted)]">{p.description || "No description"}</p>
                </div>
                <button
                  type="button"
                  onClick={() => onApplyProfileToSetup(p)}
                  className="rf-btn-primary inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold"
                >
                  <Check className="h-3.5 w-3.5" /> Apply to Job
                </button>
              </div>

              <div className="flex flex-wrap gap-1.5 font-mono text-[11px] text-[var(--rf-text-secondary)]">
                <span className="rounded-full bg-[var(--rf-surface-muted)] px-2.5 py-0.5 border border-[var(--rf-border)]">
                  dup={p.rules.dup_mode}
                </span>
                <span className="rounded-full bg-[var(--rf-surface-muted)] px-2.5 py-0.5 border border-[var(--rf-border)]">
                  abs={p.rules.abs_tol}, rel={p.rules.rel_tol}
                </span>
                <span className="rounded-full bg-[var(--rf-surface-muted)] px-2.5 py-0.5 border border-[var(--rf-border)]">
                  dates={p.rules.normalize_dates ? p.rules.date_order : "raw"}
                </span>
                {p.rules.key_columns.length > 0 && (
                  <span className="rounded-full bg-[var(--rf-surface-muted)] px-2.5 py-0.5 border border-[var(--rf-border)]">
                    keys={p.rules.key_columns.join("+")}
                  </span>
                )}
                {(p.rules.pair_prefixes?.length ?? 0) > 0 && (
                  <span className="rounded-full bg-[var(--rf-mint-surface)] px-2.5 py-0.5 text-[#14532D] dark:text-emerald-300">
                    prefixes={p.rules.pair_prefixes.join(",")}
                  </span>
                )}
                {(p.rules.environment_aliases?.length ?? 0) > 0 && (
                  <span className="rounded-full bg-[var(--rf-mint-surface)] px-2.5 py-0.5 text-[#14532D] dark:text-emerald-300">
                    env={p.rules.environment_aliases.join(",")}
                  </span>
                )}
              </div>

              <div className="flex items-center justify-between border-t border-slate-100 pt-2 text-xs dark:border-slate-800">
                <span className="text-[11px] text-slate-400">Updated {p.updated_at}</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => startEdit(p)}
                    className="inline-flex items-center gap-1 text-slate-600 hover:text-slate-900 dark:text-slate-300"
                  >
                    <Edit3 className="h-3.5 w-3.5" /> Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDuplicate(p)}
                    className="inline-flex items-center gap-1 text-slate-600 hover:text-slate-900 dark:text-slate-300"
                  >
                    <Copy className="h-3.5 w-3.5" /> Duplicate
                  </button>
                  <a
                    href={`/api/profiles/${encodeURIComponent(p.profile_id)}/export`}
                    download={`${p.profile_id}.recon.json`}
                    className="inline-flex items-center gap-1 text-[#1B7A43] hover:underline dark:text-emerald-400"
                  >
                    <Download className="h-3.5 w-3.5" /> Export
                  </a>
                  <button
                    type="button"
                    onClick={() => void handleDelete(p.profile_id)}
                    className="inline-flex items-center gap-1 text-rose-600 hover:text-rose-700"
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Delete
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
