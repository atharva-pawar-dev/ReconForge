import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
import {
  DEFAULT_RULES,
  type AuthSessionResponse,
  type CacheRefreshStatus,
  type FolderPairProposal,
  type HealthResponse,
  type InspectResponse,
  type RerunPreflightResponse,
  type RuleSettings,
  type RunMode,
  type RunRecord,
  type SavedProfile,
} from "../api/types";
import { AppShell, type NavSection } from "../components/AppShell";
import { GuidedTourOverlay } from "../components/GuidedTourOverlay";
import { HelpNavigationProvider } from "../components/HelpContextLink";
import { ReconForgeLogo } from "../components/ReconForgeLogo";
import { RedoValidationModal } from "../components/RedoValidationModal";
import type { GuidedTourDefinition, HelpModuleId } from "../data/helpContent";
import { useTheme } from "../hooks/useTheme";
import { AboutPage } from "../pages/AboutPage";
import { HelpPage } from "../pages/HelpPage";
import { HistoryTrendsPage } from "../pages/HistoryTrendsPage";
import { JobSetupPage } from "../pages/JobSetupPage";
import { OverviewPage } from "../pages/OverviewPage";
import { ProfilesPage } from "../pages/ProfilesPage";
import { ReportsPage } from "../pages/ReportsPage";
import { RuleStudioPage } from "../pages/RuleStudioPage";
import { RunWorkspacePage } from "../pages/RunWorkspacePage";
import { SettingsPage } from "../pages/SettingsPage";
import { mergeFolderProposalsWithManualOverrides } from "../utils/validation";

const ONBOARDING_STORAGE_KEY = "reconforge_onboarding_done";

function parseRunRouteFromLocation(): string | null {
  if (typeof window === "undefined") return null;
  const m = /^\/validation-runs\/([A-Za-z0-9_.-]+)\/?$/.exec(window.location.pathname);
  return m ? decodeURIComponent(m[1]) : null;
}

function getRunWorkspaceUrl(runId: string): string {
  return `/validation-runs/${encodeURIComponent(runId)}`;
}

function readOnboardingDone(): boolean {
  try {
    return window.localStorage.getItem(ONBOARDING_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function nextDraftToken(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export const App: React.FC = () => {
  const initialRouteRunId = parseRunRouteFromLocation();
  const [section, setSection] = useState<NavSection>(() => (initialRouteRunId ? "workspace" : "overview"));
  const [requestedChapterId, setRequestedChapterId] = useState<string | null>(null);
  const [requestedHelpModuleId, setRequestedHelpModuleId] = useState<HelpModuleId | null>(null);
  const [requestedHelpSearchHint, setRequestedHelpSearchHint] = useState<string | null>(null);
  const [activeTour, setActiveTour] = useState<GuidedTourDefinition | null>(null);
  const [tourStepIndex, setTourStepIndex] = useState<number>(0);
  const { themeMode, resolvedTheme, lightFinish, setThemeMode, setLightFinish } = useTheme();
  const [onboardingDone, setOnboardingDone] = useState<boolean>(() => readOnboardingDone());
  const [showOnboarding, setShowOnboarding] = useState<boolean>(() => !readOnboardingDone());

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readyOk, setReadyOk] = useState<boolean | null>(null);
  const [authSession, setAuthSession] = useState<AuthSessionResponse | null>(null);
  const [loginToken, setLoginToken] = useState<string>("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loggingIn, setLoggingIn] = useState<boolean>(false);

  // Job Setup & Rule Studio State
  const [draftId, setDraftId] = useState<string>(() => nextDraftToken("draft"));
  const [draftStepOverride, setDraftStepOverride] = useState<number | undefined>(undefined);
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => nextDraftToken("idem"));
  const [rerunOfRunId, setRerunOfRunId] = useState<string | null>(null);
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

  // Active Run (derived strictly from route or explicit run view), Recent Runs, Redo Modal, Cache Refresh & Profiles
  const [activeRunId, setActiveRunId] = useState<string | null>(() => initialRouteRunId);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [totalRuns, setTotalRuns] = useState<number>(0);
  const [loadingRuns, setLoadingRuns] = useState<boolean>(false);
  const [profiles, setProfiles] = useState<SavedProfile[]>([]);
  const [redoTargetRunId, setRedoTargetRunId] = useState<string | null>(null);
  const [refreshingCache, setRefreshingCache] = useState<boolean>(false);
  const [workspaceRefreshToken, setWorkspaceRefreshToken] = useState<number>(0);
  const [lastCacheRefresh, setLastCacheRefresh] = useState<CacheRefreshStatus | null>(null);
  const [launchedRunPrompt, setLaunchedRunPrompt] = useState<{
    runId: string;
    name: string;
    url: string;
    popupBlocked: boolean;
  } | null>(null);
  const cacheRefreshInFlightRef = useRef<boolean>(false);
  const lastOpenedTabRef = useRef<{ runId: string; ts: number }>({ runId: "", ts: 0 });

  const [historyFilter, setHistoryFilter] = useState<{ outcome?: string; status?: string; token: number } | null>(
    null
  );
  const [toast, setToast] = useState<{ id: number; kind: "success" | "error" | "info"; text: string } | null>(null);

  const showToast = useCallback((kind: "success" | "error" | "info", text: string) => {
    const id = Date.now();
    setToast({ id, kind, text });
    window.setTimeout(() => {
      setToast((cur) => (cur?.id === id ? null : cur));
    }, 4000);
  }, []);

  const dismissOnboarding = useCallback(() => {
    setOnboardingDone(true);
    setShowOnboarding(false);
    try {
      window.localStorage.setItem(ONBOARDING_STORAGE_KEY, "1");
    } catch {
      // Ignore storage failures
    }
  }, []);

  const replayOnboarding = useCallback(() => {
    setShowOnboarding(true);
    setSection("overview");
  }, []);

  const openTutorialChapter = useCallback((chapterId: string) => {
    setRequestedChapterId(chapterId);
    setRequestedHelpModuleId(null);
    setSection("help");
  }, []);

  const navigateAwayFromRunRouteIfNeeded = useCallback((nextSection: NavSection) => {
    if (nextSection !== "workspace" && parseRunRouteFromLocation()) {
      window.history.pushState({}, "", "/");
      setActiveRunId(null);
    }
  }, []);

  const openHelpTopic = useCallback(
    (moduleId: HelpModuleId, searchHint?: string) => {
      navigateAwayFromRunRouteIfNeeded("help");
      setRequestedChapterId(null);
      setRequestedHelpModuleId(moduleId);
      setRequestedHelpSearchHint(searchHint ?? "");
      setSection("help");
    },
    [navigateAwayFromRunRouteIfNeeded]
  );

  const startGuidedTour = useCallback(
    (tour: GuidedTourDefinition) => {
      setActiveTour(tour);
      setTourStepIndex(0);
      const targetSec = tour.steps[0]?.navSection;
      if (targetSec) {
        navigateAwayFromRunRouteIfNeeded(targetSec);
        setSection(targetSec);
      }
    },
    [navigateAwayFromRunRouteIfNeeded]
  );

  const advanceGuidedTour = useCallback(
    (nextIndex: number) => {
      if (!activeTour) return;
      const bounded = Math.max(0, Math.min(nextIndex, activeTour.steps.length - 1));
      setTourStepIndex(bounded);
      const targetSec = activeTour.steps[bounded]?.navSection;
      if (targetSec) {
        navigateAwayFromRunRouteIfNeeded(targetSec);
        setSection(targetSec);
      }
    },
    [activeTour, navigateAwayFromRunRouteIfNeeded]
  );

  const refreshHealthAndWorkspace = useCallback(async () => {
    setLoadingRuns(true);
    try {
      const session = await apiClient.getSession();
      setAuthSession(session);
      if (session.auth_required && !session.authenticated) {
        const [h, r] = await Promise.all([apiClient.getHealth(), apiClient.getReady()]);
        setHealth(h);
        setReadyOk(r.ready);
        setProfiles([]);
        setRuns([]);
        setTotalRuns(0);
        return;
      }
      const [h, r, p, runList] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getReady(),
        apiClient.listProfiles(),
        apiClient.listRuns({ limit: 50 }),
      ]);
      setHealth(h);
      setReadyOk(r.ready);
      setProfiles(p.items);
      setRuns(runList.items);
      setTotalRuns(runList.total);
    } catch {
      setReadyOk(false);
    } finally {
      setLoadingRuns(false);
    }
  }, []);

  useEffect(() => {
    void refreshHealthAndWorkspace();
  }, [refreshHealthAndWorkspace]);

  useEffect(() => {
    const onPopState = () => {
      const rId = parseRunRouteFromLocation();
      if (rId) {
        setActiveRunId(rId);
        setSection("workspace");
      } else {
        setActiveRunId(null);
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const openRunInNewTab = useCallback((runId: string, runNameLabel?: string) => {
    const now = Date.now();
    if (lastOpenedTabRef.current.runId === runId && now - lastOpenedTabRef.current.ts < 800) {
      return;
    }
    lastOpenedTabRef.current = { runId, ts: now };
    const targetUrl = getRunWorkspaceUrl(runId);

    let tab: Window | null = null;
    try {
      tab = window.open(targetUrl, "_blank");
      if (tab) {
        try {
          tab.opener = null;
        } catch {
          // Ignore strict browser opener restrictions
        }
      }
    } catch {
      tab = null;
    }

    setLaunchedRunPrompt({
      runId,
      name: runNameLabel ?? runId,
      url: targetUrl,
      popupBlocked: !tab,
    });
  }, []);

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoggingIn(true);
    setLoginError(null);
    try {
      await apiClient.login(loginToken);
      setLoginToken("");
      await refreshHealthAndWorkspace();
    } catch (err: unknown) {
      setLoginError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoggingIn(false);
    }
  };

  const handleLogout = async () => {
    await apiClient.logout();
    setActiveRunId(null);
    await refreshHealthAndWorkspace();
  };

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
        environment_aliases: rules.environment_aliases,
        header_override_src: rules.header_override_src,
        header_override_tgt: rules.header_override_tgt,
        delimiter_override_src: rules.delimiter_override_src,
        delimiter_override_tgt: rules.delimiter_override_tgt,
        suggest_keys: true,
      });
      const prevSrcDir = (inspection?.source_dir ?? "").trim().toLowerCase();
      const prevTgtDir = (inspection?.target_dir ?? "").trim().toLowerCase();
      const sameDirs =
        Boolean(prevSrcDir && prevTgtDir) &&
        prevSrcDir === (res.source_dir ?? "").trim().toLowerCase() &&
        prevTgtDir === (res.target_dir ?? "").trim().toLowerCase();
      setInspection(res);
      if (effMode === "folder") {
        setProposals((prev) => mergeFolderProposalsWithManualOverrides(res, prev, sameDirs));
      } else {
        setProposals([]);
      }
      if (
        (effMode === "single" || effMode === "shards") &&
        rules.key_columns.length === 0 &&
        res.pk_candidates &&
        res.pk_candidates.length > 0 &&
        res.pk_candidates[0].is_unique
      ) {
        setRules((prev) => ({ ...prev, key_columns: res.pk_candidates![0].columns }));
      }
    } catch (err: unknown) {
      setSetupError(err instanceof Error ? err.message : "Inspection failed.");
    } finally {
      setInspecting(false);
    }
  };

  const startFreshValidationDraft = useCallback(
    (initialMode: RunMode = "single") => {
      navigateAwayFromRunRouteIfNeeded("setup");
      setMode(initialMode);
      setRunName("");
      setSourcePath("");
      setTargetPath("");
      setManifestPath("");
      setRules({ ...DEFAULT_RULES });
      setSelectedProfileId(null);
      setInspection(null);
      setProposals([]);
      setSetupError(null);
      setRerunOfRunId(null);
      setDraftStepOverride(1);
      setDraftId(nextDraftToken("draft"));
      setIdempotencyKey(nextDraftToken("idem"));
      setSection("setup");
    },
    [navigateAwayFromRunRouteIfNeeded]
  );

  const handleRedoReviewConfig = useCallback(
    (preflight: RerunPreflightResponse, proposedName: string) => {
      const snap = preflight.config_snapshot;
      setMode(snap.mode);
      setRunName(proposedName);
      setSourcePath(snap.source_path ?? "");
      setTargetPath(snap.target_path ?? "");
      setManifestPath(snap.manifest_path ?? "");
      setRules({ ...DEFAULT_RULES, ...snap.rules });
      setSelectedProfileId(null);
      setInspection(null);
      setProposals(
        preflight.discovered_proposals.map((p, idx) => ({
          pair_id: `redo-${idx}-${p.feed_name}`,
          feed_name: p.feed_name,
          source_path: p.source_path,
          target_path: p.target_path,
          source_name: p.source_name ?? p.source_path.split(/[\\/]/).pop() ?? p.feed_name,
          target_name: p.target_name ?? p.target_path.split(/[\\/]/).pop() ?? "",
          rule: p.rule ?? "PREFLIGHT_DISCOVERED",
          confidence: p.confidence ?? 1,
          status: p.status ?? "AUTO_PAIRED",
          included: p.included ?? true,
          alternatives: p.alternatives ?? [],
          key_override: p.key_override ?? [],
          reason: p.reason ?? "Discovered during rerun preflight",
        }))
      );
      setSetupError(null);
      setRerunOfRunId(preflight.original_run.run_id);
      setDraftStepOverride(preflight.requires_review ? 3 : 4);
      setDraftId(nextDraftToken("redo-draft"));
      setIdempotencyKey(nextDraftToken("idem"));
      setRedoTargetRunId(null);
      setSection("setup");
    },
    []
  );

  const handleRefreshCache = useCallback(async () => {
    if (cacheRefreshInFlightRef.current) return;
    cacheRefreshInFlightRef.current = true;
    setRefreshingCache(true);
    try {
      const res = await apiClient.refreshCache();
      setLastCacheRefresh({
        refreshedAt: res.refreshed_at,
        message: res.message,
        staleTempDirsCleaned: res.stale_temp_dirs_cleaned,
        activeRunsPreserved: res.active_runs_preserved,
        backendDerivedCaches: res.backend_derived_caches,
        error: null,
      });
      setWorkspaceRefreshToken((t) => t + 1);
      await refreshHealthAndWorkspace();
      showToast("success", res.message);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Cache refresh failed.";
      setLastCacheRefresh((prev) => ({
        refreshedAt: new Date().toISOString(),
        message: prev?.message ?? "Refresh failed",
        staleTempDirsCleaned: prev?.staleTempDirsCleaned ?? 0,
        activeRunsPreserved: prev?.activeRunsPreserved ?? 0,
        backendDerivedCaches: prev?.backendDerivedCaches ?? [],
        error: msg,
      }));
      showToast("error", msg);
    } finally {
      cacheRefreshInFlightRef.current = false;
      setRefreshingCache(false);
    }
  }, [refreshHealthAndWorkspace, showToast]);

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
      setRerunOfRunId(null);
      setIdempotencyKey(nextDraftToken("idem"));
      setSection("setup");
      await handleInspect("folder", demo.source_dir, demo.target_dir);
      showToast("success", `8-feed migration demo ready (${demo.paired_feed_count ?? 8} pairs).`);
    } catch (err: unknown) {
      setSetupError(err instanceof Error ? err.message : "Failed to generate 8-feed demo.");
    } finally {
      setGeneratingDemo(false);
    }
  };

  const handleLaunchRun = async () => {
    if (launching) return;
    setLaunching(true);
    setSetupError(null);

    // Reserve results tab synchronously inside the click gesture to bypass popup blockers cleanly
    let reservedTab: Window | null = null;
    try {
      reservedTab = window.open("", "_blank");
      if (reservedTab) {
        try {
          reservedTab.opener = null;
          reservedTab.document.title = "Starting Validation Workspace — ReconForge";
          reservedTab.document.body.innerHTML =
            '<p style="font-family:system-ui,sans-serif;padding:32px;color:#17251D;">Starting ReconForge validation workspace...</p>';
        } catch {
          // Ignore document write restrictions
        }
      }
    } catch {
      reservedTab = null;
    }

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
        rerun_of_run_id: rerunOfRunId,
        idempotency_key: idempotencyKey,
        rules,
      });
      setIdempotencyKey(nextDraftToken("idem"));
      const targetUrl = getRunWorkspaceUrl(created.run_id);
      const displayLabel = created.run?.name ?? created.run_id;

      if (reservedTab && !reservedTab.closed) {
        reservedTab.location.replace(targetUrl);
        setLaunchedRunPrompt({
          runId: created.run_id,
          name: displayLabel,
          url: targetUrl,
          popupBlocked: false,
        });
        showToast("info", `Validation run "${displayLabel}" opened in a new browser tab.`);
      } else {
        setLaunchedRunPrompt({
          runId: created.run_id,
          name: displayLabel,
          url: targetUrl,
          popupBlocked: true,
        });
        showToast(
          "info",
          `Run "${displayLabel}" started. Click "Open Results in New Tab" if popup was blocked.`
        );
      }
      void refreshHealthAndWorkspace();
    } catch (err: unknown) {
      if (reservedTab && !reservedTab.closed) {
        try {
          reservedTab.close();
        } catch {
          // Ignore close error
        }
      }
      const msg = err instanceof Error ? err.message : "Failed to launch reconciliation run.";
      setSetupError(msg);
      showToast("error", msg);
    } finally {
      setLaunching(false);
    }
  };

  const handleCancelRun = async (runId: string) => {
    try {
      await apiClient.cancelRun(runId);
      showToast("info", `Cancellation requested for ${runId}.`);
      await refreshHealthAndWorkspace();
    } catch (err: unknown) {
      showToast("error", err instanceof Error ? err.message : "Unable to cancel run.");
    }
  };

  const handleApplyProfile = (prof: SavedProfile) => {
    setRules({ ...DEFAULT_RULES, ...prof.rules });
    setSelectedProfileId(prof.profile_id);
    showToast("info", `Applied profile "${prof.name}".`);
  };

  const canOperate =
    !authSession?.auth_required || (authSession.authenticated && authSession.role === "operator");

  return (
    <HelpNavigationProvider value={{ openHelpTopic }}>
      <AppShell
      section={section}
      setSection={(next) => {
        navigateAwayFromRunRouteIfNeeded(next);
        setSection(next);
        if (next === "overview" || next === "reports" || next === "workspace" || next === "about") {
          void refreshHealthAndWorkspace();
        }
      }}
      themeMode={themeMode}
      resolvedTheme={resolvedTheme}
      setThemeMode={setThemeMode}
      health={health}
      readyOk={readyOk}
      authSession={authSession}
      generatingDemo={generatingDemo}
      onGenerateDemo={handleGenerateAndLoadDemo}
      refreshingCache={refreshingCache}
      onRefreshCache={handleRefreshCache}
      onStartFreshSetup={() => startFreshValidationDraft("single")}
      onLogout={handleLogout}
      onOpenOnboarding={replayOnboarding}
      runs={runs}
      profiles={profiles}
      proposals={proposals}
      onOpenRun={(rid) => openRunInNewTab(rid)}
      onApplyProfile={handleApplyProfile}
    >
      {authSession?.auth_required && !authSession.authenticated ? (
        <div className="mx-auto mt-12 max-w-md rf-ceramic rounded-[22px] p-6">
          <div className="mb-3">
            <ReconForgeLogo size="md" subtitle="Operator Authentication Required" />
          </div>
          <p className="mt-2 text-xs text-[var(--rf-text-secondary)]">
            This ReconForge instance is running in authenticated mode. Enter your{" "}
            <code>RECONFORGE_AUTH_TOKEN</code> (or Compose token from <code>data/.reconforge_token</code>) to access
            validation runs, filesystems, and artifacts.
          </p>
          <form onSubmit={handleLoginSubmit} className="mt-4 space-y-3" data-testid="operator-login-form">
            <div>
              <label className="block text-xs font-semibold text-[var(--rf-text-secondary)]">Access Token</label>
              <input
                type="password"
                required
                data-testid="login-token-input"
                value={loginToken}
                onChange={(e) => setLoginToken(e.target.value)}
                placeholder="Paste operator or read-only viewer token..."
                className="mt-1 w-full rounded-xl border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-3 py-2 text-xs font-mono text-[var(--rf-text)]"
              />
            </div>
            {loginError && (
              <div className="rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-[#B91C1C] dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200">
                {loginError}
              </div>
            )}
            <button
              type="submit"
              data-testid="login-submit-btn"
              disabled={loggingIn || !loginToken.trim()}
              className="rf-btn-primary w-full rounded-full px-4 py-2 text-xs font-semibold disabled:opacity-50"
            >
              {loggingIn ? "Verifying Token..." : "Sign In"}
            </button>
          </form>
        </div>
      ) : (
        <>
          {section === "overview" && (
            <OverviewPage
              runs={runs}
              totalRuns={totalRuns}
              loadingRuns={loadingRuns}
              showOnboarding={showOnboarding}
              canOperate={canOperate}
              generatingDemo={generatingDemo}
              proposals={proposals}
              inspection={inspection}
              onDismissOnboarding={dismissOnboarding}
              onStartValidation={() => startFreshValidationDraft("single")}
              onImportManifest={() => startFreshValidationDraft("manifest")}
              onReviewPairing={() => {
                setMode("folder");
                setSection("setup");
              }}
              onRunDemo={handleGenerateAndLoadDemo}
              onOpenRun={(rid) => openRunInNewTab(rid)}
              onCancelRun={handleCancelRun}
              onNavigateRunsFilter={(flt) => {
                setHistoryFilter({ ...flt, token: Date.now() });
                setSection("history");
              }}
              onNavigateHelp={() => setSection("help")}
            />
          )}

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
              draftId={draftId}
              initialWizardStep={draftStepOverride}
              rerunOfRunId={rerunOfRunId}
              onStartFreshDraft={() => startFreshValidationDraft("single")}
              nativePickerAvailable={health?.native_picker_available ?? true}
              onOpenTutorialChapter={openTutorialChapter}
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
                showToast("success", `Saved profile "${saved.name}".`);
              }}
              onBackToSetup={() => setSection("setup")}
              onLaunchRun={handleLaunchRun}
              launching={launching}
              onOpenTutorialChapter={openTutorialChapter}
            />
          )}

          {section === "workspace" && (
            <RunWorkspacePage
              activeRunId={activeRunId}
              recentRuns={runs}
              onSelectRun={(rid) => openRunInNewTab(rid)}
              onStartNewValidation={() => startFreshValidationDraft("single")}
              onRedoRun={(rid) => setRedoTargetRunId(rid)}
              refreshToken={workspaceRefreshToken}
              onConfigureRules={() => {
                navigateAwayFromRunRouteIfNeeded("rules");
                setSection("rules");
              }}
            />
          )}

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
              initialFilter={historyFilter}
              refreshToken={workspaceRefreshToken}
              onRedoRun={(rid) => setRedoTargetRunId(rid)}
              onOpenRun={(rid) => openRunInNewTab(rid)}
            />
          )}

          {section === "reports" && (
            <ReportsPage
              runs={runs}
              onRefreshRuns={refreshHealthAndWorkspace}
              onOpenRun={(rid) => openRunInNewTab(rid)}
            />
          )}

          {section === "settings" && (
            <SettingsPage
              themeMode={themeMode}
              resolvedTheme={resolvedTheme}
              lightFinish={lightFinish}
              setThemeMode={setThemeMode}
              setLightFinish={setLightFinish}
              onboardingCompleted={onboardingDone}
              onReplayOnboarding={replayOnboarding}
              health={health}
              readyOk={readyOk}
              authSession={authSession}
              refreshingCache={refreshingCache}
              lastCacheRefresh={lastCacheRefresh}
              onRefreshCache={handleRefreshCache}
            />
          )}

          {section === "help" && (
            <HelpPage
              requestedChapterId={requestedChapterId}
              requestedModuleId={requestedHelpModuleId}
              requestedSearchHint={requestedHelpSearchHint}
              onStartValidation={() => startFreshValidationDraft("single")}
              onReplayOnboarding={replayOnboarding}
              onStartGuidedTour={startGuidedTour}
            />
          )}

          {section === "about" && (
            <AboutPage health={health} readyOk={readyOk} authSession={authSession} />
          )}
        </>
      )}

      <RedoValidationModal
        runId={redoTargetRunId}
        onClose={() => setRedoTargetRunId(null)}
        onStartedFresh={(freshRun, reservedTab) => {
          setRedoTargetRunId(null);
          const targetUrl = getRunWorkspaceUrl(freshRun.run_id);
          if (reservedTab && !reservedTab.closed) {
            reservedTab.location.replace(targetUrl);
            setLaunchedRunPrompt({
              runId: freshRun.run_id,
              name: freshRun.name,
              url: targetUrl,
              popupBlocked: false,
            });
            showToast("success", `Fresh validation "${freshRun.name}" opened in a new browser tab.`);
          } else {
            openRunInNewTab(freshRun.run_id, freshRun.name);
            showToast("success", `Fresh validation "${freshRun.name}" started (${freshRun.run_id}).`);
          }
          void refreshHealthAndWorkspace();
        }}
        onReviewConfig={handleRedoReviewConfig}
      />

      {launchedRunPrompt && (
        <div
          role="region"
          aria-label="Validation tab launched"
          data-testid={launchedRunPrompt.popupBlocked ? "popup-blocked-run-banner" : "launched-run-tab-banner"}
          className={`fixed bottom-20 right-5 z-50 flex flex-wrap items-center gap-3 rounded-2xl border px-4 py-3 text-xs shadow-2xl max-w-md ${
            launchedRunPrompt.popupBlocked
              ? "border-amber-400 bg-amber-50 text-amber-950 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100"
              : "border-emerald-400/50 bg-[var(--rf-surface)] text-[var(--rf-text)]"
          }`}
        >
          <div className="min-w-0 flex-1">
            <div className="font-bold truncate">
              {launchedRunPrompt.popupBlocked
                ? `Pop-up blocked for "${launchedRunPrompt.name}"`
                : `Opened "${launchedRunPrompt.name}" in new tab`}
            </div>
            <div className="font-mono text-[10px] text-[var(--rf-text-muted)] truncate">
              {launchedRunPrompt.url}
            </div>
          </div>
          <a
            href={launchedRunPrompt.url}
            target="_blank"
            rel="noopener noreferrer"
            data-testid="open-results-tab-link"
            onClick={() => setLaunchedRunPrompt(null)}
            className="rf-btn-primary inline-flex shrink-0 items-center gap-1 rounded-full px-3 py-1.5 text-[11px] font-semibold"
          >
            Open Results
          </a>
          <button
            type="button"
            data-testid="open-results-same-tab-btn"
            onClick={() => {
              const r = launchedRunPrompt;
              setLaunchedRunPrompt(null);
              window.history.pushState({}, "", r.url);
              setActiveRunId(r.runId);
              setSection("workspace");
            }}
            className="rounded-full border border-[var(--rf-border-strong)] px-2.5 py-1 text-[11px] font-semibold hover:bg-[var(--rf-pill)]"
          >
            Open Here
          </button>
          <button
            type="button"
            aria-label="Dismiss run tab prompt"
            onClick={() => setLaunchedRunPrompt(null)}
            className="opacity-70 hover:opacity-100 px-1"
          >
            &times;
          </button>
        </div>
      )}

      {toast && (
        <div
          role="status"
          data-testid="toast-notification"
          className={`fixed bottom-5 right-5 z-50 flex items-center gap-2.5 rounded-2xl border px-4 py-2.5 text-xs font-semibold shadow-xl transition-all ${
            toast.kind === "error"
              ? "border-rose-300 bg-rose-50 text-[#B91C1C] dark:border-rose-700 dark:bg-rose-950/95 dark:text-rose-200"
              : toast.kind === "success"
              ? "border-[#5AC48B]/50 bg-[#071D11] text-white"
              : "border-[var(--rf-border-strong)] bg-[var(--rf-surface)] text-[var(--rf-text)]"
          }`}
        >
          <span>{toast.text}</span>
          <button
            type="button"
            aria-label="Dismiss notification"
            onClick={() => setToast(null)}
            className="opacity-70 hover:opacity-100"
          >
            &times;
          </button>
        </div>
      )}
      <GuidedTourOverlay
        tour={activeTour}
        stepIndex={tourStepIndex}
        onNext={() => advanceGuidedTour(tourStepIndex + 1)}
        onPrev={() => advanceGuidedTour(tourStepIndex - 1)}
        onSkip={() => setActiveTour(null)}
        onFinish={() => {
          const doneLabel = activeTour?.title;
          setActiveTour(null);
          if (doneLabel) {
            showToast("success", `Completed guided tour: ${doneLabel}`);
          }
        }}
        onRestart={() => advanceGuidedTour(0)}
      />
    </AppShell>
    </HelpNavigationProvider>
  );
};
