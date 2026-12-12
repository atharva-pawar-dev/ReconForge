import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bookmark,
  Database,
  History,
  KeyRound,
  Loader2,
  LogOut,
  Moon,
  PlusSquare,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";
import { apiClient } from "../api/client";
import {
  DEFAULT_RULES,
  type AuthSessionResponse,
  type FolderPairProposal,
  type HealthResponse,
  type InspectResponse,
  type RuleSettings,
  type RunMode,
  type SavedProfile,
} from "../api/types";
import { HistoryTrendsPage } from "../pages/HistoryTrendsPage";
import { JobSetupPage } from "../pages/JobSetupPage";
import { ProfilesPage } from "../pages/ProfilesPage";
import { RuleStudioPage } from "../pages/RuleStudioPage";
import { RunWorkspacePage } from "../pages/RunWorkspacePage";

type NavSection = "setup" | "rules" | "workspace" | "profiles" | "history";

export const App: React.FC = () => {
  const [section, setSection] = useState<NavSection>("setup");
  const [dark, setDark] = useState<boolean>(() => {
    const stored = window.localStorage.getItem("reconforge_theme");
    return stored ? stored === "dark" : true;
  });

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readyOk, setReadyOk] = useState<boolean | null>(null);
  const [authSession, setAuthSession] = useState<AuthSessionResponse | null>(null);
  const [loginToken, setLoginToken] = useState<string>("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loggingIn, setLoggingIn] = useState<boolean>(false);

  // Job Setup & Rule Studio State
  const [mode, setMode] = useState<RunMode>("single");
  const [runName, setRunName] = useState<string>("");
  const [sourcePath, setSourcePath] = useState<string>("");
  const [targetPath, setTargetPath] = useState<string>("");
  const [manifestPath, setManifestPath] = useState<string>("");
  const [rules, setRules] = useState<RuleSettings>({ ...DEFAULT_RULES });
  const [selectedProfileId, setSelectedProfileId] = useState<string | null>(null);

  const [inspection, setInspection] = useState<InspectResponse | null>(null);
  const [proposals, setProposals] = useState<FolderPairProposal[]>([]);
  const [inspecting, setInspecting] = useState<boolean>(false);
  const [generatingDemo, setGeneratingDemo] = useState<boolean>(false);
  const [launching, setLaunching] = useState<boolean>(false);
  const [setupError, setSetupError] = useState<string | null>(null);

  // Active Run & Profiles
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<SavedProfile[]>([]);

  useEffect(() => {
    const root = document.documentElement;
    if (dark) {
      root.classList.add("dark");
      window.localStorage.setItem("reconforge_theme", "dark");
    } else {
      root.classList.remove("dark");
      window.localStorage.setItem("reconforge_theme", "light");
    }
  }, [dark]);

  const refreshHealthAndProfiles = useCallback(async () => {
    try {
      const session = await apiClient.getSession();
      setAuthSession(session);
      if (session.auth_required && !session.authenticated) {
        const [h, r] = await Promise.all([apiClient.getHealth(), apiClient.getReady()]);
        setHealth(h);
        setReadyOk(r.ready);
        setProfiles([]);
        return;
      }
      const [h, r, p] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getReady(),
        apiClient.listProfiles(),
      ]);
      setHealth(h);
      setReadyOk(r.ready);
      setProfiles(p.items);
    } catch {
      setReadyOk(false);
    }
  }, []);

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoggingIn(true);
    setLoginError(null);
    try {
      await apiClient.login(loginToken);
      setLoginToken("");
      await refreshHealthAndProfiles();
    } catch (err: any) {
      setLoginError(err?.message ?? "Authentication failed.");
    } finally {
      setLoggingIn(false);
    }
  };

  const handleLogout = async () => {
    await apiClient.logout();
    setActiveRunId(null);
    await refreshHealthAndProfiles();
  };

  useEffect(() => {
    void refreshHealthAndProfiles();
  }, [refreshHealthAndProfiles]);

  const handleInspect = async (
    overrideMode?: RunMode,
    overrideSrc?: string,
    overrideTgt?: string,
    overrideManifest?: string
  ) => {
    const effMode = overrideMode ?? mode;
    const effSrc = overrideSrc ?? sourcePath;
    const effTgt = overrideTgt ?? targetPath;
    const effMan = overrideManifest ?? manifestPath;

    setInspecting(true);
    setSetupError(null);
    try {
      const res = await apiClient.inspect({
        mode: effMode,
        source_path: effMode !== "manifest" ? effSrc : undefined,
        target_path: effMode !== "manifest" ? effTgt : undefined,
        manifest_path: effMode === "manifest" ? effMan : undefined,
        pair_prefixes: rules.pair_prefixes,
        header_override_src: rules.header_override_src,
        header_override_tgt: rules.header_override_tgt,
        delimiter_override_src: rules.delimiter_override_src,
        delimiter_override_tgt: rules.delimiter_override_tgt,
        suggest_keys: true,
      });
      setInspection(res);
      if (effMode === "folder" && res.proposals) {
        setProposals(res.proposals);
      } else {
        setProposals([]);
      }
      // Auto-fill top verified unique key for single/shards when user hasn't picked one yet
      if (
        (effMode === "single" || effMode === "shards") &&
        rules.key_columns.length === 0 &&
        res.pk_candidates &&
        res.pk_candidates.length > 0 &&
        res.pk_candidates[0].is_unique
      ) {
        setRules((prev) => ({ ...prev, key_columns: res.pk_candidates![0].columns }));
      }
    } catch (err: any) {
      setSetupError(err?.message ?? "Inspection failed.");
    } finally {
      setInspecting(false);
    }
  };

  const handleGenerateAndLoadDemo = async () => {
    setGeneratingDemo(true);
    setSetupError(null);
    try {
      const demo = await apiClient.generateDemo(42, 100);
      setMode("folder");
      setRunName("8-Feed Migration Chaos Demo UAT");
      setSourcePath(demo.source_dir);
      setTargetPath(demo.target_dir);
      setManifestPath(demo.manifest_yaml);
      setRules((prev) => ({ ...prev, normalize_dates: true, normalize_booleans: true }));
      setSection("setup");
      await handleInspect("folder", demo.source_dir, demo.target_dir);
    } catch (err: any) {
      setSetupError(err?.message ?? "Failed to generate 8-feed demo.");
    } finally {
      setGeneratingDemo(false);
    }
  };

  const handleLaunchRun = async () => {
    setLaunching(true);
    setSetupError(null);
    try {
      const created = await apiClient.createRun({
        name: runName.trim() || undefined,
        mode,
        source_path: mode !== "manifest" ? sourcePath : undefined,
        target_path: mode !== "manifest" ? targetPath : undefined,
        manifest_path: mode === "manifest" ? manifestPath : undefined,
        pair_overrides:
          mode === "folder" && proposals.length > 0
            ? proposals.map((p) => ({
                feed_name: p.feed_name,
                source_path: p.source_path,
                target_path: p.target_path,
                included: p.included,
                key_override: p.key_override,
              }))
            : undefined,
        profile_id: selectedProfileId,
        rules,
      });
      setActiveRunId(created.run_id);
      setSection("workspace");
    } catch (err: any) {
      setSetupError(err?.message ?? "Failed to launch reconciliation run.");
    } finally {
      setLaunching(false);
    }
  };

  const handleApplyProfile = (prof: SavedProfile) => {
    setRules({ ...DEFAULT_RULES, ...prof.rules });
    setSelectedProfileId(prof.profile_id);
  };

  return (
    <div className="min-h-screen flex flex-col">
      {/* Operational Top Bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-950/95">
        <div className="mx-auto flex max-w-[1480px] flex-wrap items-center justify-between gap-3 px-4 py-2.5">
          {/* Brand & Live Local Loopback Indicator */}
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded bg-slate-900 text-white dark:bg-sky-600">
                <Database className="h-4 w-4" />
              </div>
              <div>
                <div className="flex items-center gap-1.5">
                  <span className="text-sm font-bold tracking-tight">ReconForge</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                    v{health?.version ?? "2.0.0"}
                  </span>
                </div>
              </div>
            </div>

            <div
              data-testid="local-processing-indicator"
              title="Verified bind & runtime configuration state"
              className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 text-[11px] font-mono font-semibold ${
                health?.is_loopback_only
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                  : "border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {health?.bind_host
                ? `LOCAL PROCESSING • ${health.bind_host}`
                : authSession?.auth_required && !authSession.authenticated
                ? "AUTHENTICATION REQUIRED"
                : "CHECKING ENGINE..."}
            </div>

            <span
              data-testid="backend-ready-indicator"
              className="inline-flex items-center gap-1 text-[11px] text-slate-500"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  readyOk === true
                    ? "bg-emerald-500"
                    : readyOk === false
                    ? "bg-rose-500"
                    : "bg-amber-400"
                }`}
              />
              {readyOk === true
                ? `Ready (DuckDB v${health?.duckdb_version ?? "2.x"})`
                : readyOk === false
                ? "Backend Offline"
                : "Connecting"}
            </span>
          </div>

          {/* Primary Navigation */}
          <nav className="flex items-center gap-1" aria-label="Main navigation">
            {(
              [
                { id: "setup", label: "New Validation", icon: PlusSquare },
                { id: "workspace", label: "Active Run & Diff Explorer", icon: Activity },
                { id: "profiles", label: "Saved Profiles", icon: Bookmark },
                { id: "history", label: "UAT History & Trends", icon: History },
              ] as const
            ).map((nav) => {
              const Icon = nav.icon;
              const isActive =
                section === nav.id || (nav.id === "setup" && section === "rules");
              return (
                <button
                  key={nav.id}
                  type="button"
                  data-testid={`nav-${nav.id}`}
                  onClick={() => setSection(nav.id)}
                  className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-semibold transition ${
                    isActive
                      ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                      : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {nav.label}
                </button>
              );
            })}
          </nav>

          {/* Prominent 8-Feed Demo Action, Auth Controls & Theme Toggle */}
          <div className="flex items-center gap-2">
            {authSession?.auth_required && authSession.authenticated && (
              <button
                type="button"
                data-testid="logout-btn"
                onClick={() => void handleLogout()}
                className="inline-flex items-center gap-1 rounded border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out ({authSession.role})
              </button>
            )}

            {(!authSession?.auth_required || (authSession.authenticated && authSession.role === "operator")) && (
              <button
                type="button"
                data-testid="generate-demo-btn"
                disabled={generatingDemo}
                onClick={() => void handleGenerateAndLoadDemo()}
                className="inline-flex items-center gap-1.5 rounded border border-sky-600 bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                {generatingDemo ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                Generate &amp; Load 8-Feed Demo
              </button>
            )}

            <button
              type="button"
              aria-label="Toggle dark or light theme"
              onClick={() => setDark((d) => !d)}
              className="rounded border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100 dark:border-slate-800 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="mx-auto w-full max-w-[1480px] flex-1 px-4 py-5">
        {authSession?.auth_required && !authSession.authenticated ? (
          <div className="mx-auto mt-12 max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center gap-2 text-slate-900 dark:text-slate-100">
              <KeyRound className="h-5 w-5 text-sky-600" />
              <h1 className="text-base font-bold">Operator Authentication Required</h1>
            </div>
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
              This ReconForge instance is running in authenticated mode. Enter your{" "}
              <code>RECONFORGE_AUTH_TOKEN</code> (or Compose token from <code>data/.reconforge_token</code>) to access
              validation runs, filesystems, and artifacts.
            </p>
            <form onSubmit={handleLoginSubmit} className="mt-4 space-y-3" data-testid="operator-login-form">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Access Token
                </label>
                <input
                  type="password"
                  required
                  data-testid="login-token-input"
                  value={loginToken}
                  onChange={(e) => setLoginToken(e.target.value)}
                  placeholder="Paste operator or read-only viewer token..."
                  className="mt-1 w-full rounded border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </div>
              {loginError && (
                <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200">
                  {loginError}
                </div>
              )}
              <button
                type="submit"
                data-testid="login-submit-btn"
                disabled={loggingIn || !loginToken.trim()}
                className="w-full rounded bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                {loggingIn ? "Verifying Token..." : "Sign In"}
              </button>
            </form>
          </div>
        ) : (
          <>
            {section === "setup" && (
          <JobSetupPage
            mode={mode}
            setMode={(m) => {
              setMode(m);
              setInspection(null);
              setProposals([]);
            }}
            runName={runName}
            setRunName={setRunName}
            sourcePath={sourcePath}
            setSourcePath={setSourcePath}
            targetPath={targetPath}
            setTargetPath={setTargetPath}
            manifestPath={manifestPath}
            setManifestPath={setManifestPath}
            rules={rules}
            setRules={setRules}
            inspection={inspection}
            proposals={proposals}
            setProposals={setProposals}
            inspecting={inspecting}
            launching={launching}
            error={setupError}
            onInspect={() => handleInspect()}
            onOpenRuleStudio={() => setSection("rules")}
            onLaunchRun={handleLaunchRun}
          />
        )}

        {section === "rules" && (
          <RuleStudioPage
            rules={rules}
            setRules={setRules}
            inspection={inspection}
            profiles={profiles}
            selectedProfileId={selectedProfileId}
            onApplyProfile={handleApplyProfile}
            onSaveProfile={async (pName, pDesc) => {
              const saved = await apiClient.createProfile({
                name: pName,
                description: pDesc,
                rules,
              });
              const updated = await apiClient.listProfiles();
              setProfiles(updated.items);
              setSelectedProfileId(saved.profile_id);
            }}
            onBackToSetup={() => setSection("setup")}
            onLaunchRun={handleLaunchRun}
            launching={launching}
          />
        )}

        {section === "workspace" && <RunWorkspacePage activeRunId={activeRunId} />}

        {section === "profiles" && (
          <ProfilesPage
            profiles={profiles}
            onRefreshProfiles={async () => {
              const res = await apiClient.listProfiles();
              setProfiles(res.items);
            }}
            onApplyProfileToSetup={(prof) => {
              handleApplyProfile(prof);
              setSection("rules");
            }}
          />
        )}

        {section === "history" && (
          <HistoryTrendsPage
            onOpenRun={(rid) => {
              setActiveRunId(rid);
              setSection("workspace");
            }}
          />
        )}
          </>
        )}
      </main>
    </div>
  );
};
