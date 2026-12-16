import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bell,
  Bookmark,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  FileDown,
  FileSpreadsheet,
  HelpCircle,
  History,
  Info,
  LayoutDashboard,
  Loader2,
  LogOut,
  Menu,
  PlusSquare,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Sliders,
  Sparkles,
  X,
} from "lucide-react";
import type {
  AuthSessionResponse,
  FolderPairProposal,
  HealthResponse,
  RunRecord,
  SavedProfile,
} from "../api/types";
import type { ResolvedTheme, ThemeMode } from "../hooks/useTheme";
import { HelpContextLink } from "./HelpContextLink";
import { ReconForgeLogo } from "./ReconForgeLogo";
import { StatusBadge } from "./StatusBadge";
import { ThemeSelector } from "./ThemeSelector";

export type NavSection =
  | "overview"
  | "setup"
  | "workspace"
  | "rules"
  | "profiles"
  | "history"
  | "reports"
  | "settings"
  | "help"
  | "about";

interface NavGroup {
  label: string;
  items: {
    id: NavSection;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
  }[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    label: "WORKSPACE",
    items: [
      { id: "overview", label: "Overview", icon: LayoutDashboard },
      { id: "setup", label: "New Validation", icon: PlusSquare },
      { id: "workspace", label: "Validation Runs", icon: Activity },
    ],
  },
  {
    label: "CONFIGURATION",
    items: [
      { id: "rules", label: "Validation Rules", icon: Sliders },
      { id: "profiles", label: "Saved Profiles", icon: Bookmark },
    ],
  },
  {
    label: "ANALYTICS",
    items: [
      { id: "history", label: "History & Trends", icon: History },
      { id: "reports", label: "Reports & Exports", icon: FileDown },
    ],
  },
  {
    label: "SYSTEM",
    items: [
      { id: "settings", label: "Settings & Appearance", icon: Settings },
      { id: "help", label: "Help & Learning", icon: HelpCircle },
      { id: "about", label: "Application Information", icon: Info },
    ],
  },
];

function getSectionMeta(section: NavSection): { group: string; title: string } {
  for (const g of NAV_GROUPS) {
    const found = g.items.find((it) => it.id === section);
    if (found) return { group: g.label, title: found.label };
  }
  return { group: "WORKSPACE", title: "Overview" };
}

export interface AttentionNotificationItem {
  id: string;
  severity: "error" | "warning";
  title: string;
  detail: string;
  actionLabel: string;
  onAction: () => void;
}

interface AppShellProps {
  section: NavSection;
  setSection: (s: NavSection) => void;
  themeMode: ThemeMode;
  resolvedTheme: ResolvedTheme;
  setThemeMode: (m: ThemeMode) => void;
  health: HealthResponse | null;
  readyOk: boolean | null;
  authSession: AuthSessionResponse | null;
  generatingDemo: boolean;
  onGenerateDemo: () => Promise<void>;
  refreshingCache?: boolean;
  onRefreshCache?: () => Promise<void>;
  onStartFreshSetup?: () => void;
  onLogout: () => Promise<void>;
  onOpenOnboarding: () => void;
  runs?: RunRecord[];
  profiles?: SavedProfile[];
  proposals?: FolderPairProposal[];
  onOpenRun?: (runId: string) => void;
  onApplyProfile?: (prof: SavedProfile) => void;
  children: React.ReactNode;
}

export const AppShell: React.FC<AppShellProps> = ({
  section,
  setSection,
  themeMode,
  resolvedTheme,
  setThemeMode,
  health,
  readyOk,
  authSession,
  generatingDemo,
  onGenerateDemo,
  refreshingCache = false,
  onRefreshCache,
  onStartFreshSetup,
  onLogout,
  onOpenOnboarding,
  runs = [],
  profiles = [],
  proposals = [],
  onOpenRun,
  onApplyProfile,
  children,
}) => {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);

  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const searchContainerRef = useRef<HTMLDivElement | null>(null);
  const notifContainerRef = useRef<HTMLDivElement | null>(null);

  const meta = getSectionMeta(section);

  const canOperate =
    !authSession?.auth_required || (authSession.authenticated && authSession.role === "operator");
  const isAuthGate = Boolean(authSession?.auth_required && !authSession.authenticated);

  // Keyboard shortcut Ctrl+K / Cmd+K to focus live global search
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
        setSearchOpen(true);
      } else if (e.key === "Escape") {
        setSearchOpen(false);
        setNotifOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Close popovers on outside click
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (searchContainerRef.current && !searchContainerRef.current.contains(target)) {
        setSearchOpen(false);
      }
      if (notifContainerRef.current && !notifContainerRef.current.contains(target)) {
        setNotifOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  // Genuine entity search results across runs, discovered/paired files, and saved profiles
  const searchResults = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) {
      return { runs: [] as RunRecord[], files: [] as FolderPairProposal[], profiles: [] as SavedProfile[] };
    }
    const matchedRuns = runs
      .filter(
        (r) =>
          r.name.toLowerCase().includes(q) ||
          r.run_id.toLowerCase().includes(q) ||
          r.mode.toLowerCase().includes(q) ||
          (r.outcome ?? r.status).toLowerCase().includes(q)
      )
      .slice(0, 5);
    const matchedFiles = proposals
      .filter(
        (p) =>
          p.source_name.toLowerCase().includes(q) ||
          p.target_name.toLowerCase().includes(q) ||
          p.feed_name.toLowerCase().includes(q)
      )
      .slice(0, 5);
    const matchedProfiles = profiles
      .filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          p.description.toLowerCase().includes(q)
      )
      .slice(0, 4);
    return { runs: matchedRuns, files: matchedFiles, profiles: matchedProfiles };
  }, [searchQuery, runs, proposals, profiles]);

  const totalSearchHits =
    searchResults.runs.length + searchResults.files.length + searchResults.profiles.length;

  // Genuine actionable notifications derived from real persisted runs and current pairing queue
  const notifications = useMemo<AttentionNotificationItem[]>(() => {
    const items: AttentionNotificationItem[] = [];
    const pendingReview = proposals.filter((p) => p.status === "NEEDS_REVIEW" || p.status === "UNPAIRED");
    if (pendingReview.length > 0) {
      items.push({
        id: "notif-pairing-review",
        severity: "warning",
        title: `${pendingReview.length} file pair(s) awaiting review`,
        detail: `${pendingReview[0].source_name}${pendingReview.length > 1 ? ` and ${pendingReview.length - 1} more` : ""}`,
        actionLabel: "Review Pairing",
        onAction: () => {
          setNotifOpen(false);
          setSection("setup");
        },
      });
    }
    for (const r of runs.slice(0, 12)) {
      if (r.status === "FAILED" || r.status === "INTERRUPTED" || r.outcome === "ERROR") {
        items.push({
          id: `notif-run-err-${r.run_id}`,
          severity: "error",
          title: `${r.name} (${r.outcome ?? r.status})`,
          detail: r.error_message || `${r.error_pairs} pair execution error(s)`,
          actionLabel: "Open Run",
          onAction: () => {
            setNotifOpen(false);
            onOpenRun?.(r.run_id);
          },
        });
      } else if (r.outcome === "FAIL" || r.total_discrepancies > 0) {
        items.push({
          id: `notif-run-fail-${r.run_id}`,
          severity: "warning",
          title: `${r.name} — discrepancies detected`,
          detail: `${r.total_discrepancies.toLocaleString()} discrepancy row(s) across ${r.total_pairs} pair(s)`,
          actionLabel: "Inspect",
          onAction: () => {
            setNotifOpen(false);
            onOpenRun?.(r.run_id);
          },
        });
      }
      if (items.length >= 6) break;
    }
    return items;
  }, [proposals, runs, setSection, onOpenRun]);

  const handleNavClick = (id: NavSection) => {
    if (id === "setup" && onStartFreshSetup) {
      onStartFreshSetup();
    } else {
      setSection(id);
    }
    setMobileOpen(false);
  };

  const renderNavContent = (isCollapsed: boolean) => (
    <div className="flex h-full flex-col justify-between">
      <div className="space-y-4">
        {/* Brand Header Row */}
        <div className="flex items-center justify-between gap-2 px-3 pt-4 pb-3 border-b border-[var(--rf-border)]">
          <button
            type="button"
            onClick={() => handleNavClick("overview")}
            className="flex-1 text-left min-w-0 focus-visible:rounded-lg"
          >
            <ReconForgeLogo
              size="md"
              showWordmark={!isCollapsed}
              version={health?.version ?? "2.0.0"}
              subtitle="RECONCILIATION PLATFORM"
            />
          </button>

          <button
            type="button"
            aria-label={isCollapsed ? "Expand navigation sidebar" : "Collapse navigation sidebar"}
            onClick={() => setCollapsed((c) => !c)}
            className="hidden lg:inline-flex shrink-0 rounded-lg p-1.5 text-[var(--rf-text-muted)] hover:bg-[var(--rf-pill)] hover:text-[var(--rf-text)] transition-colors"
          >
            {isCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        {/* Grouped Navigation with Gliding Emerald Left Active Indicator */}
        <nav aria-label="Main navigation" className="space-y-4 px-2.5">
          {NAV_GROUPS.map((group) => (
            <div key={group.label}>
              {!isCollapsed && (
                <div className="px-3 pb-1.5 text-[10px] font-bold uppercase tracking-[0.09em] text-[var(--rf-text-muted)]">
                  {group.label}
                </div>
              )}
              <ul className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = section === item.id;
                  return (
                    <li key={item.id} className="relative">
                      <button
                        type="button"
                        data-testid={`nav-${item.id}`}
                        title={isCollapsed ? item.label : undefined}
                        aria-current={active ? "page" : undefined}
                        onClick={() => handleNavClick(item.id)}
                        className={`group relative flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-[12.5px] transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                          active
                            ? "bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-[#ECFDF5] font-semibold shadow-sm"
                            : "text-[var(--rf-text-secondary)] hover:bg-[var(--rf-pill)] hover:text-[var(--rf-text)] font-medium"
                        } ${isCollapsed ? "justify-center px-1.5" : ""}`}
                      >
                        <span
                          aria-hidden="true"
                          className={`absolute left-0 top-1/2 -translate-y-1/2 w-[3.5px] rounded-r-full bg-[#1B7A43] dark:bg-[#34D399] transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                            active ? "h-5 opacity-100" : "h-0 opacity-0 group-hover:h-3 group-hover:opacity-40"
                          }`}
                        />
                        <Icon
                          className={`h-4 w-4 shrink-0 transition-colors ${
                            active
                              ? "text-[#1B7A43] dark:text-[#34D399]"
                              : "text-[var(--rf-text-muted)] group-hover:text-[var(--rf-text)]"
                          }`}
                          aria-hidden="true"
                        />
                        {!isCollapsed && <span className="truncate">{item.label}</span>}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>
      </div>

      {/* Bottom Sculptural Learning Guide Card + Execution Scope */}
      {!isCollapsed && (
        <div className="p-3 space-y-2.5">
          <div
            data-testid="sidebar-guide-card"
            className="rf-forest-card relative overflow-hidden rounded-[20px] p-3.5 text-xs"
          >
            {/* Subtle restrained emerald curved artwork (static, zero continuous animation loops) */}
            <svg
              viewBox="0 0 220 120"
              aria-hidden="true"
              className="pointer-events-none absolute -right-4 -top-4 h-28 w-40 opacity-35"
            >
              <path
                d="M10 90 C 60 20, 120 110, 210 20"
                stroke="#5AC48B"
                strokeWidth="10"
                fill="none"
                strokeLinecap="round"
              />
              <path
                d="M30 110 C 90 45, 145 120, 220 45"
                stroke="#1B7A43"
                strokeWidth="6"
                fill="none"
                strokeLinecap="round"
              />
            </svg>
            <div className="relative space-y-2">
              <div className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-[#1B7A43]/40 text-[#5AC48B]">
                <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
              </div>
              <div>
                <div className="font-display text-[13px] font-bold text-white">
                  Migration Validation Guide
                </div>
                <p className="mt-0.5 text-[11px] leading-snug text-emerald-100/75">
                  Learn how to inspect, reconcile and investigate your datasets.
                </p>
              </div>
              <button
                type="button"
                data-testid="sidebar-open-help-btn"
                onClick={() => handleNavClick("help")}
                className="inline-flex w-full items-center justify-center rounded-full bg-[#1B7A43] px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-[#1F7A46] transition-colors"
              >
                Open Learning Centre
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between px-1 text-[10px] text-[var(--rf-text-muted)]">
            <span className="font-medium text-[var(--rf-text-secondary)]">Execution Scope</span>
            <span className="font-mono uppercase rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-2 py-0.5">
              {authSession?.role ?? (authSession?.auth_required ? "guest" : "local")}
            </span>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="min-h-screen bg-[var(--rf-bg)] p-0 sm:p-2 lg:p-3 text-[var(--rf-text)]">
      <div className="mx-auto flex min-h-[calc(100vh-1.5rem)] max-w-[1620px] overflow-hidden sm:rounded-[26px] border border-[var(--rf-border)] bg-[var(--rf-shell)] shadow-[0_24px_60px_-24px_rgba(15,23,42,0.12)]">
        {/* Desktop 236px Left Sidebar */}
        {!isAuthGate && (
          <aside
            data-testid="sidebar-nav"
            className={`hidden lg:flex shrink-0 flex-col border-r border-[var(--rf-border)] bg-[var(--rf-surface-strong)] transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] ${
              collapsed ? "w-16" : "w-[236px]"
            }`}
          >
            {renderNavContent(collapsed)}
          </aside>
        )}

        {/* Mobile Navigation Drawer */}
        {!isAuthGate && mobileOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <div
              className="fixed inset-0 bg-[#071D11]/60 backdrop-blur-xs"
              onClick={() => setMobileOpen(false)}
              aria-hidden="true"
            />
            <aside className="relative z-10 flex w-[252px] flex-col border-r border-[var(--rf-border)] bg-[var(--rf-surface-strong)] shadow-2xl">
              <button
                type="button"
                aria-label="Close navigation menu"
                onClick={() => setMobileOpen(false)}
                className="absolute right-2.5 top-3 rounded-lg p-1 text-[var(--rf-text-muted)] hover:bg-[var(--rf-pill)]"
              >
                <X className="h-4 w-4" />
              </button>
              {renderNavContent(false)}
            </aside>
          </div>
        )}

        {/* Main Application Content Area */}
        <div className="flex min-w-0 flex-1 flex-col bg-[var(--rf-shell)]">
          {/* Top Utility Bar */}
          <header className="sticky top-0 z-30 border-b border-[var(--rf-border)] bg-[var(--rf-surface-strong)]/95 backdrop-blur-md">
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 lg:px-6">
              {/* Left Utility Cluster: Mobile Toggle + Breadcrumb/Title + Live Global Search */}
              <div className="flex items-center gap-3 min-w-[260px] flex-1">
                {!isAuthGate && (
                  <button
                    type="button"
                    aria-label="Open navigation menu"
                    onClick={() => setMobileOpen(true)}
                    className="inline-flex lg:hidden shrink-0 rounded-xl border border-[var(--rf-border)] p-1.5 text-[var(--rf-text-secondary)] hover:bg-[var(--rf-pill)]"
                  >
                    <Menu className="h-4 w-4" />
                  </button>
                )}

                {isAuthGate ? (
                  <ReconForgeLogo size="sm" version={health?.version ?? "2.0.0"} />
                ) : (
                  <div className="hidden 2xl:block min-w-0 shrink-0 pr-3 border-r border-[var(--rf-border)]">
                    <div className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--rf-text-muted)]">
                      <span>{meta.group}</span>
                      <span>/</span>
                    </div>
                    <h1
                      className="font-display truncate text-[15px] font-bold text-[var(--rf-text)]"
                      data-testid="page-title"
                    >
                      {meta.title}
                    </h1>
                  </div>
                )}

                {/* Global Real-Entity Search Bar */}
                {!isAuthGate && (
                  <div ref={searchContainerRef} className="relative flex-1 min-w-[190px] max-w-[300px]">
                    <div className="relative flex items-center">
                      <Search
                        className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-[var(--rf-text-muted)]"
                        aria-hidden="true"
                      />
                      <input
                        ref={searchInputRef}
                        type="text"
                        data-testid="global-search-input"
                        aria-label="Search runs, files, profiles"
                        placeholder="Search runs, files, profiles..."
                        value={searchQuery}
                        onFocus={() => setSearchOpen(true)}
                        onChange={(e) => {
                          setSearchQuery(e.target.value);
                          setSearchOpen(true);
                        }}
                        className="w-full rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-muted)] pl-8 pr-16 py-1.5 text-xs text-[var(--rf-text)] placeholder:text-[var(--rf-text-muted)] focus:bg-[var(--rf-surface)] transition-colors"
                      />
                      {searchQuery ? (
                        <button
                          type="button"
                          data-testid="global-search-clear-btn"
                          aria-label="Clear search"
                          onClick={() => {
                            setSearchQuery("");
                            searchInputRef.current?.focus();
                          }}
                          className="absolute right-2.5 rounded-full p-0.5 text-[var(--rf-text-muted)] hover:bg-[var(--rf-pill)] hover:text-[var(--rf-text)]"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      ) : (
                        <kbd className="pointer-events-none absolute right-2.5 hidden sm:inline-flex items-center rounded-md border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[var(--rf-text-muted)]">
                          Ctrl+K
                        </kbd>
                      )}
                    </div>

                    {searchOpen && (
                      <div
                        data-testid="global-search-results"
                        className="absolute left-0 right-0 mt-1.5 max-h-80 overflow-y-auto rounded-[18px] border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] p-2 shadow-xl z-50 text-xs"
                      >
                        {!searchQuery.trim() ? (
                          <div className="px-3 py-4 text-center text-[11px] text-[var(--rf-text-muted)]">
                            Type a validation run name, run ID, dataset filename, or profile name.
                          </div>
                        ) : totalSearchHits === 0 ? (
                          <div
                            data-testid="global-search-empty"
                            className="px-3 py-4 text-center text-[11px] text-[var(--rf-text-muted)]"
                          >
                            No runs, paired files, or saved profiles match &ldquo;{searchQuery.trim()}&rdquo;.
                          </div>
                        ) : (
                          <div className="space-y-2">
                            {searchResults.runs.length > 0 && (
                              <div>
                                <div className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
                                  Validation Runs ({searchResults.runs.length})
                                </div>
                                {searchResults.runs.map((r) => (
                                  <button
                                    key={r.run_id}
                                    type="button"
                                    onClick={() => {
                                      setSearchOpen(false);
                                      onOpenRun?.(r.run_id);
                                    }}
                                    className="flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-1.5 text-left hover:bg-[var(--rf-pill)]"
                                  >
                                    <div className="min-w-0">
                                      <div className="truncate font-semibold text-[var(--rf-text)]">{r.name}</div>
                                      <div className="font-mono text-[10px] text-[var(--rf-text-muted)]">
                                        {r.mode.toUpperCase()} • {r.overall_match_rate_pct.toFixed(1)}%
                                      </div>
                                    </div>
                                    <StatusBadge status={r.outcome ?? r.status} />
                                  </button>
                                ))}
                              </div>
                            )}

                            {searchResults.files.length > 0 && (
                              <div>
                                <div className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
                                  Discovered Files ({searchResults.files.length})
                                </div>
                                {searchResults.files.map((fp) => (
                                  <button
                                    key={fp.pair_id}
                                    type="button"
                                    onClick={() => {
                                      setSearchOpen(false);
                                      setSection("setup");
                                    }}
                                    className="flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-1.5 text-left hover:bg-[var(--rf-pill)]"
                                  >
                                    <div className="min-w-0">
                                      <div className="truncate font-mono text-[11px] font-semibold text-[var(--rf-text)]">
                                        {fp.source_name}
                                      </div>
                                      <div className="truncate font-mono text-[10px] text-[var(--rf-text-muted)]">
                                        ↔ {fp.target_name || "Unassigned"}
                                      </div>
                                    </div>
                                    <FileSpreadsheet className="h-3.5 w-3.5 shrink-0 text-[#1B7A43]" />
                                  </button>
                                ))}
                              </div>
                            )}

                            {searchResults.profiles.length > 0 && (
                              <div>
                                <div className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
                                  Saved Profiles ({searchResults.profiles.length})
                                </div>
                                {searchResults.profiles.map((pr) => (
                                  <button
                                    key={pr.profile_id}
                                    type="button"
                                    onClick={() => {
                                      setSearchOpen(false);
                                      onApplyProfile?.(pr);
                                      setSection("profiles");
                                    }}
                                    className="flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-1.5 text-left hover:bg-[var(--rf-pill)]"
                                  >
                                    <div className="min-w-0">
                                      <div className="truncate font-semibold text-[var(--rf-text)]">{pr.name}</div>
                                      <div className="truncate text-[10px] text-[var(--rf-text-muted)]">
                                        {pr.description || "Validation rule profile"}
                                      </div>
                                    </div>
                                    <Bookmark className="h-3.5 w-3.5 shrink-0 text-[#1B7A43]" />
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Right Utility Cluster: Health + Local Processing + Notifications + Demo + Theme + Session */}
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <div className="hidden xl:flex items-center gap-1.5 shrink-0 whitespace-nowrap">
                  <div
                    data-testid="local-processing-indicator"
                    title="Verified runtime bind configuration"
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-mono font-semibold ${
                      health?.is_loopback_only
                        ? "border-[#5AC48B]/40 bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-300"
                        : "border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-300"
                    }`}
                  >
                    <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    {health?.bind_host
                      ? `LOCAL PROCESSING • ${health.bind_host}`
                      : isAuthGate
                      ? "AUTHENTICATION REQUIRED"
                      : "CHECKING ENGINE..."}
                  </div>

                  <span
                    data-testid="backend-ready-indicator"
                    className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] px-2.5 py-1 text-[11px] font-medium text-[var(--rf-text-secondary)]"
                  >
                    <span
                      className={`h-2 w-2 rounded-full ${
                        readyOk === true
                          ? "bg-[#1B7A43] dark:bg-emerald-400"
                          : readyOk === false
                          ? "bg-[#B91C1C]"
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

                {/* Real Attention Notifications Dropdown */}
                {!isAuthGate && (
                  <div ref={notifContainerRef} className="relative">
                    <button
                      type="button"
                      data-testid="header-attention-btn"
                      aria-label="Validation attention notifications"
                      aria-expanded={notifOpen}
                      onClick={() => setNotifOpen((o) => !o)}
                      className="relative inline-flex items-center justify-center rounded-full border border-[var(--rf-border)] bg-[var(--rf-surface)] p-2 text-[var(--rf-text-secondary)] hover:border-[var(--rf-border-strong)] hover:text-[var(--rf-text)] transition-colors"
                    >
                      <Bell className="h-3.5 w-3.5" aria-hidden="true" />
                      {notifications.length > 0 && (
                        <span
                          data-testid="header-attention-count"
                          className="absolute -right-0.5 -top-0.5 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-[#B45309] px-1 text-[9px] font-bold text-white"
                        >
                          {notifications.length}
                        </span>
                      )}
                    </button>

                    {notifOpen && (
                      <div
                        data-testid="header-attention-popover"
                        className="absolute right-0 mt-1.5 w-80 rounded-[18px] border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] p-3 shadow-xl z-50 text-xs space-y-2"
                      >
                        <div className="flex items-center justify-between border-b border-[var(--rf-border)] pb-1.5">
                          <span className="font-display font-bold text-[var(--rf-text)]">
                            Attention Required
                          </span>
                          <span className="font-mono text-[10px] text-[var(--rf-text-muted)]">
                            {notifications.length} item(s)
                          </span>
                        </div>
                        {notifications.length === 0 ? (
                          <p className="py-2 text-center text-[11px] text-[var(--rf-text-muted)]">
                            All caught up. No pending validation issues.
                          </p>
                        ) : (
                          <div className="space-y-1.5 max-h-72 overflow-y-auto">
                            {notifications.map((n) => (
                              <div
                                key={n.id}
                                className="flex items-start justify-between gap-2 rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-2"
                              >
                                <div className="flex items-start gap-2 min-w-0">
                                  <AlertTriangle
                                    className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${
                                      n.severity === "error" ? "text-[#B91C1C]" : "text-[#B45309]"
                                    }`}
                                  />
                                  <div className="min-w-0">
                                    <div className="truncate font-semibold text-[var(--rf-text)]">
                                      {n.title}
                                    </div>
                                    <div className="truncate text-[10px] text-[var(--rf-text-muted)]">
                                      {n.detail}
                                    </div>
                                  </div>
                                </div>
                                <button
                                  type="button"
                                  onClick={n.onAction}
                                  className="shrink-0 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-2.5 py-0.5 text-[10px] font-semibold text-[#1B7A43] dark:text-emerald-300 hover:bg-[var(--rf-mint-surface)]"
                                >
                                  {n.actionLabel}
                                </button>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                <ThemeSelector
                  themeMode={themeMode}
                  resolvedTheme={resolvedTheme}
                  onChange={setThemeMode}
                  variant="compact"
                />

                {!isAuthGate && (
                  <button
                    type="button"
                    data-testid="open-onboarding-btn"
                    title="Open Getting Started & Validation Guide"
                    onClick={onOpenOnboarding}
                    className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border)] bg-[var(--rf-surface)] px-3 py-1.5 text-xs font-medium text-[var(--rf-text)] hover:border-[var(--rf-border-strong)]"
                  >
                    <HelpCircle className="h-3.5 w-3.5 text-[#1B7A43] dark:text-emerald-400" aria-hidden="true" />
                    <span className="hidden sm:inline">Guide</span>
                  </button>
                )}

                {!isAuthGate && onRefreshCache && (
                  <div className="inline-flex items-center gap-1">
                    <button
                      type="button"
                      data-testid="refresh-cache-btn"
                      title="Refresh frontend query state and safely prune stale scratch directories (preserves history, profiles, and active runs)"
                      disabled={refreshingCache}
                      onClick={() => void onRefreshCache()}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border)] bg-[var(--rf-surface)] px-3 py-1.5 text-xs font-medium text-[var(--rf-text)] hover:border-[var(--rf-border-strong)] disabled:opacity-50"
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 text-[#1B7A43] dark:text-emerald-400 ${
                          refreshingCache ? "animate-spin" : ""
                        }`}
                        aria-hidden="true"
                      />
                      <span className="hidden sm:inline">{refreshingCache ? "Refreshing..." : "Refresh Cache"}</span>
                    </button>
                    <HelpContextLink
                      moduleId="module-e"
                      searchHint="refresh cache"
                      compact
                      testId="ctx-help-refresh-cache"
                    />
                  </div>
                )}

                {!isAuthGate && canOperate && (
                  <button
                    type="button"
                    data-testid="generate-demo-btn"
                    disabled={generatingDemo}
                    onClick={() => void onGenerateDemo()}
                    className="rf-btn-primary inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold disabled:opacity-50"
                  >
                    {generatingDemo ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    <span className="hidden md:inline">Generate &amp; Load 8-Feed Demo</span>
                    <span className="md:hidden">8-Feed Demo</span>
                  </button>
                )}

                {!isAuthGate && authSession && (
                  <div
                    data-testid="header-session-pill"
                    className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-2.5 py-1 text-[11px] font-mono text-[var(--rf-text-secondary)]"
                    title="Current authenticated session role"
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-[#1B7A43] dark:bg-emerald-400" />
                    <span>{authSession.role ?? (authSession.auth_required ? "guest" : "local")}</span>
                  </div>
                )}

                {authSession?.auth_required && authSession.authenticated && (
                  <button
                    type="button"
                    data-testid="logout-btn"
                    onClick={() => void onLogout()}
                    className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-3 py-1.5 text-xs font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
                  >
                    <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                    Sign Out ({authSession.role})
                  </button>
                )}
              </div>
            </div>

            {/* Compact mobile breadcrumb & page title when below xl */}
            {!isAuthGate && (
              <div className="flex xl:hidden items-center justify-between border-t border-[var(--rf-border)] px-4 py-1.5 text-xs">
                <span className="font-display font-bold text-[var(--rf-text)]" data-testid="page-title-compact">
                  {meta.title}
                </span>
                <span className="font-mono text-[10px] text-[var(--rf-text-muted)]">{meta.group}</span>
              </div>
            )}
          </header>

          <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-5 lg:px-7">{children}</main>
        </div>
      </div>
    </div>
  );
};
