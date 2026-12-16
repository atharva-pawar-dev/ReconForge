import React, { useCallback, useEffect, useState } from "react";
import {
  FileText,
  FolderLock,
  FolderPlus,
  FilePlus2,
  HardDrive,
  RotateCcw,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { apiClient } from "../api/client";
import type {
  AuthSessionResponse,
  CacheRefreshStatus,
  FsGrantsResponse,
  HealthResponse,
} from "../api/types";
import { ThemeSelector } from "../components/ThemeSelector";
import type { LightFinish, ResolvedTheme, ThemeMode } from "../hooks/useTheme";

interface SettingsPageProps {
  themeMode: ThemeMode;
  resolvedTheme: ResolvedTheme;
  lightFinish?: LightFinish;
  setThemeMode: (mode: ThemeMode) => void;
  setLightFinish?: (finish: LightFinish) => void;
  onboardingCompleted: boolean;
  onReplayOnboarding: () => void;
  health: HealthResponse | null;
  readyOk: boolean | null;
  authSession: AuthSessionResponse | null;
  refreshingCache?: boolean;
  lastCacheRefresh?: CacheRefreshStatus | null;
  onRefreshCache?: () => Promise<void>;
}

export const SettingsPage: React.FC<SettingsPageProps> = ({
  themeMode,
  resolvedTheme,
  lightFinish = "ceramic",
  setThemeMode,
  setLightFinish,
  onboardingCompleted,
  onReplayOnboarding,
  health,
  readyOk,
  authSession,
  refreshingCache = false,
  lastCacheRefresh = null,
  onRefreshCache,
}) => {
  const [grantsData, setGrantsData] = useState<FsGrantsResponse | null>(null);
  const [grantsLoading, setGrantsLoading] = useState(false);
  const [grantsError, setGrantsError] = useState<string | null>(null);
  const [authorizingKind, setAuthorizingKind] = useState<"file" | "directory" | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const canManageFs = !authSession?.auth_required || authSession?.role === "operator";
  const nativeAvailable = Boolean(health?.native_picker_available);

  const loadGrants = useCallback(async () => {
    if (!canManageFs) return;
    setGrantsLoading(true);
    setGrantsError(null);
    try {
      const resp = await apiClient.getFsGrants();
      setGrantsData(resp);
    } catch (err: unknown) {
      setGrantsError(err instanceof Error ? err.message : "Failed to load authorised input locations.");
    } finally {
      setGrantsLoading(false);
    }
  }, [canManageFs]);

  useEffect(() => {
    void loadGrants();
  }, [loadGrants]);

  const handleAuthorizeNative = async (kind: "file" | "directory") => {
    setAuthorizingKind(kind);
    setGrantsError(null);
    try {
      const res = await apiClient.pickNativePath({
        kind,
        filter_preset: kind === "file" ? "data" : "any",
        title: kind === "directory" ? "Authorise Windows Folder Subtree" : "Authorise Local Input File",
      });
      if (!res.cancelled && res.path) {
        await loadGrants();
      }
    } catch (err: unknown) {
      setGrantsError(err instanceof Error ? err.message : "Unable to authorise path.");
    } finally {
      setAuthorizingKind(null);
    }
  };

  const handleRevoke = async (grantId: string) => {
    setRevokingId(grantId);
    setGrantsError(null);
    try {
      await apiClient.revokeFsGrant(grantId);
      await loadGrants();
    } catch (err: unknown) {
      setGrantsError(err instanceof Error ? err.message : "Unable to revoke authorisation.");
    } finally {
      setRevokingId(null);
    }
  };

  return (
    <div className="space-y-5" data-testid="settings-page">
      {/* Appearance Preferences */}
      <section className="rf-ceramic rounded-2xl p-5 space-y-3">
        <div>
          <h2 className="text-sm font-bold text-[var(--rf-text)]">Appearance &amp; Theme Preference</h2>
          <p className="mt-0.5 text-xs text-[var(--rf-text-secondary)]">
            Select Sunlit Ceramic (Light), Opal Noir (Dark), or OS-linked System mode dynamically without reloading ReconForge.
          </p>
        </div>

        <ThemeSelector
          themeMode={themeMode}
          resolvedTheme={resolvedTheme}
          onChange={setThemeMode}
          lightFinish={lightFinish}
          onChangeLightFinish={setLightFinish}
          variant="cards"
        />
      </section>

      {/* Scoped Authorised Input Locations */}
      <section
        className="rf-ceramic rounded-2xl p-5 space-y-4"
        data-testid="authorized-locations-section"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <FolderLock className="h-4 w-4 text-sky-600" />
              <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                Authorised Input Locations
              </h2>
            </div>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400 max-w-3xl">
              Files and folders chosen via Windows File Explorer anywhere on your local drives (Downloads, Desktop,
              Documents, secondary drives) are granted scoped, persistent read-validation access without broad
              background filesystem exposure.
            </p>
          </div>

          {canManageFs && nativeAvailable && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                data-testid="authorize-file-btn"
                disabled={authorizingKind !== null}
                onClick={() => void handleAuthorizeNative("file")}
                className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
              >
                <FilePlus2 className="h-3.5 w-3.5 text-sky-600" />
                {authorizingKind === "file" ? "Opening Explorer..." : "Authorise File"}
              </button>
              <button
                type="button"
                data-testid="authorize-folder-btn"
                disabled={authorizingKind !== null}
                onClick={() => void handleAuthorizeNative("directory")}
                className="inline-flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                <FolderPlus className="h-3.5 w-3.5" />
                {authorizingKind === "directory" ? "Opening Explorer..." : "Authorise Folder"}
              </button>
            </div>
          )}
        </div>

        {grantsError && (
          <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
            {grantsError}
          </div>
        )}

        {!canManageFs ? (
          <p className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400">
            Filesystem grant management requires operator permissions. Sign in with an operator token or run locally
            on Windows loopback.
          </p>
        ) : grantsLoading && !grantsData ? (
          <div className="text-xs text-slate-500">Loading authorised input locations...</div>
        ) : (
          <div className="space-y-4">
            <div className="rounded border border-slate-200 overflow-x-auto dark:border-slate-800">
              {!grantsData || grantsData.grants.length === 0 ? (
                <div
                  className="p-4 text-xs text-slate-500 dark:text-slate-400"
                  data-testid="authorized-locations-empty"
                >
                  No external files or folders have been authorised yet. Select any local file or folder using
                  <strong> Browse</strong> during validation (or use the buttons above) to grant scoped access
                  across your Windows drives.
                </div>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-600 dark:bg-slate-800/70 dark:text-slate-300">
                    <tr>
                      <th className="px-3 py-2 font-semibold">Scope</th>
                      <th className="px-3 py-2 font-semibold">Authorised Path</th>
                      <th className="px-3 py-2 font-semibold">Status</th>
                      <th className="px-3 py-2 font-semibold">Last Used</th>
                      <th className="px-3 py-2 font-semibold text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {grantsData.grants.map((g) => (
                      <tr key={g.grant_id} data-testid={`grant-row-${g.grant_id}`}>
                        <td className="px-3 py-2 whitespace-nowrap">
                          <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                            {g.kind === "directory" ? (
                              <FolderLock className="h-3 w-3 text-sky-600" />
                            ) : (
                              <FileText className="h-3 w-3 text-emerald-600" />
                            )}
                            {g.kind === "directory" ? "Folder Subtree" : "Single File"}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-mono text-[11px] break-all text-slate-800 dark:text-slate-200">
                          {g.path}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap">
                          <span
                            className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              g.exists
                                ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                                : "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                            }`}
                          >
                            {g.exists ? "Available" : "Missing on Disk"}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-mono text-[11px] text-slate-500 whitespace-nowrap">
                          {g.last_used_at.slice(0, 19).replace("T", " ")} UTC
                        </td>
                        <td className="px-3 py-2 text-right whitespace-nowrap">
                          <button
                            type="button"
                            data-testid={`revoke-grant-${g.grant_id}`}
                            disabled={revokingId === g.grant_id}
                            onClick={() => void handleRevoke(g.grant_id)}
                            className="inline-flex items-center gap-1 rounded border border-rose-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:bg-slate-900 dark:text-rose-400 dark:hover:bg-rose-950/50"
                          >
                            <Trash2 className="h-3 w-3" />
                            {revokingId === g.grant_id ? "Revoking..." : "Revoke"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            {grantsData && grantsData.configured_roots.length > 0 && (
              <div>
                <div className="mb-1.5 text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                  Built-in Workspace &amp; Environment Roots
                </div>
                <div className="flex flex-wrap gap-2">
                  {grantsData.configured_roots.map((r) => (
                    <span
                      key={r.path}
                      className="inline-flex items-center gap-1.5 rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-mono text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300"
                      title={r.path}
                    >
                      <HardDrive className="h-3 w-3 text-slate-400" />
                      {r.path}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Guided Onboarding Control */}
      <section className="rf-ceramic rounded-2xl p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">First-Time Walkthrough &amp; Guidance</h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Status: <strong>{onboardingCompleted ? "Completed / Dismissed" : "Active on Overview"}</strong>. Replay
            anytime for new team members or training sessions.
          </p>
        </div>

        <button
          type="button"
          data-testid="replay-onboarding-btn"
          onClick={onReplayOnboarding}
          className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
        >
          <RotateCcw className="h-3.5 w-3.5 text-sky-600" />
          Show Welcome Guide Again
        </button>
      </section>

      {/* Application Cache & Fresh State Management */}
      <section
        data-testid="cache-management-section"
        className="rf-ceramic rounded-2xl p-5 space-y-3"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
              Application Cache &amp; Fresh State
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Forces fresh API fetches and safely prunes orphaned scratch directories (older than 2 hours) when no
              active runs are executing. Persistent history, profiles, artifacts, auth, and source/target files are
              always preserved.
            </p>
          </div>
          {onRefreshCache && (
            <button
              type="button"
              data-testid="settings-refresh-cache-btn"
              disabled={refreshingCache}
              onClick={() => void onRefreshCache()}
              className="inline-flex items-center gap-1.5 rounded-full border border-emerald-600/40 bg-emerald-50 px-4 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50 dark:bg-emerald-950/50 dark:text-emerald-200 dark:hover:bg-emerald-900/50"
            >
              <RotateCcw className={`h-3.5 w-3.5 ${refreshingCache ? "animate-spin" : ""}`} />
              {refreshingCache ? "Refreshing Cache..." : "Refresh Cache Now"}
            </button>
          )}
        </div>

        <div
          data-testid="settings-cache-status"
          className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60"
        >
          {lastCacheRefresh ? (
            <div className="space-y-1">
              <div className="font-semibold text-slate-800 dark:text-slate-100">
                Last Refreshed: <span className="font-mono">{new Date(lastCacheRefresh.refreshedAt).toLocaleString()}</span>
              </div>
              <div className="text-slate-600 dark:text-slate-300">{lastCacheRefresh.message}</div>
              <div className="text-[11px] font-mono text-slate-500 dark:text-slate-400">
                Stale temp dirs cleaned: {lastCacheRefresh.staleTempDirsCleaned} &bull; Active runs preserved:{" "}
                {lastCacheRefresh.activeRunsPreserved} &bull; Derived backend caches:{" "}
                {lastCacheRefresh.backendDerivedCaches.length === 0 ? "None (runs execute isolated)" : lastCacheRefresh.backendDerivedCaches.join(", ")}
              </div>
              {lastCacheRefresh.error && (
                <div className="text-rose-700 dark:text-rose-300 font-semibold">{lastCacheRefresh.error}</div>
              )}
            </div>
          ) : (
            <div className="text-slate-600 dark:text-slate-400">
              All API requests use <code>Cache-Control: no-store</code> and no browser Service Worker cache is registered.
            </div>
          )}
        </div>
      </section>

      {/* Engine & Security Diagnostics */}
      <section className="rf-ceramic rounded-2xl p-5 space-y-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-600" />
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">Runtime &amp; Security Boundary</h2>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
          <div className="rounded border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-slate-500">Application Version</div>
            <div className="mt-0.5 font-mono font-semibold">v{health?.version ?? "2.0.0"}</div>
          </div>
          <div className="rounded border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-slate-500">Engine Readiness</div>
            <div className="mt-0.5 font-mono font-semibold">
              {readyOk ? `Ready (DuckDB v${health?.duckdb_version ?? "2.x"})` : "Unavailable"}
            </div>
          </div>
          <div className="rounded border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-slate-500">Bind Policy</div>
            <div className="mt-0.5 font-mono font-semibold">
              {health?.is_loopback_only ? `Loopback (${health.bind_host ?? "127.0.0.1"})` : health?.bind_host ?? "Custom"}
            </div>
          </div>
          <div className="rounded border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="text-slate-500">Active Role / Mode</div>
            <div className="mt-0.5 font-mono font-semibold">
              {authSession?.auth_required ? `Token Auth (${authSession.role ?? "guest"})` : "Local Loopback (operator)"}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};
