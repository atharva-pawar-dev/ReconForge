import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  Columns2,
  Compass,
  FileSpreadsheet,
  FolderKanban,
  Key,
  Layers,
  PlayCircle,
  RefreshCw,
  RotateCcw,
  Rows2,
  Search,
  ShieldCheck,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";
import { ReconForgeLogo } from "../components/ReconForgeLogo";
import { TutorialVideoPlayer } from "../components/TutorialVideoPlayer";
import {
  DOCUMENTATION_SYNC_CHECKLIST,
  GLOSSARY_ENTRIES,
  GUIDED_TOURS,
  HELP_MODULES,
  PLATFORM_CAPABILITY_MATRIX,
  QUIZ_QUESTIONS,
  TROUBLESHOOTING_ITEMS,
  searchHelpContent,
  type GlossaryEntry,
  type GuidedTourDefinition,
  type HelpModuleId,
  type TroubleCategory,
} from "../data/helpContent";
import { FALLBACK_CHAPTERS, type TutorialChapter } from "../data/tutorialData";

const HELP_PROGRESS_KEY = "reconforge_help_progress_v1";

interface HelpLearningProgress {
  completedModules: string[];
  watchedChapters: string[];
}

function loadLearningProgress(): HelpLearningProgress {
  try {
    const raw = window.localStorage.getItem(HELP_PROGRESS_KEY);
    if (!raw) return { completedModules: [], watchedChapters: [] };
    const parsed = JSON.parse(raw) as Partial<HelpLearningProgress>;
    return {
      completedModules: Array.isArray(parsed.completedModules) ? parsed.completedModules : [],
      watchedChapters: Array.isArray(parsed.watchedChapters) ? parsed.watchedChapters : [],
    };
  } catch {
    return { completedModules: [], watchedChapters: [] };
  }
}

function saveLearningProgress(next: HelpLearningProgress): void {
  try {
    window.localStorage.setItem(HELP_PROGRESS_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage limits in restricted browsers
  }
}

interface HelpPageProps {
  requestedChapterId?: string | null;
  requestedModuleId?: HelpModuleId | null;
  requestedSearchHint?: string | null;
  onStartValidation: () => void;
  onReplayOnboarding: () => void;
  onStartGuidedTour?: (tour: GuidedTourDefinition) => void;
}

type HelpViewTab = "modules" | "video" | "tours";

const PK_DEMO_ROWS = [
  { customerId: "C-10", orderId: "ORD-501", itemLine: "1", item: "Server Rack", amount: "$1,200" },
  { customerId: "C-10", orderId: "ORD-502", itemLine: "1", item: "Patch Panel", amount: "$180" },
  { customerId: "C-20", orderId: "ORD-503", itemLine: "1", item: "Fiber Switch", amount: "$940" },
  { customerId: "C-30", orderId: "ORD-504", itemLine: "1", item: "UPS Battery", amount: "$410" },
];

export const HelpPage: React.FC<HelpPageProps> = ({
  requestedChapterId,
  requestedModuleId,
  requestedSearchHint,
  onStartValidation,
  onReplayOnboarding,
  onStartGuidedTour,
}) => {
  const [viewTab, setViewTab] = useState<HelpViewTab>(() => (requestedChapterId ? "video" : "modules"));
  const [activeModule, setActiveModule] = useState<HelpModuleId>(() => requestedModuleId ?? "module-a");
  const [searchQuery, setSearchQuery] = useState<string>(() => requestedSearchHint ?? "");
  const [glossaryCategory, setGlossaryCategory] = useState<"All" | GlossaryEntry["category"]>("All");
  const [troubleCategory, setTroubleCategory] = useState<"All" | TroubleCategory>("All");
  const [openTroubleIds, setOpenTroubleIds] = useState<Record<string, boolean>>({});
  const [pkDemoChoice, setPkDemoChoice] = useState<"Customer_ID" | "Order_ID" | "Composite">("Order_ID");
  const [demoLayoutPreview, setDemoLayoutPreview] = useState<"horizontal" | "vertical">("horizontal");
  const [quizAnswers, setQuizAnswers] = useState<Record<string, number>>({});
  const [liveChapters, setLiveChapters] = useState<TutorialChapter[]>(FALLBACK_CHAPTERS);
  const [progress, setProgress] = useState<HelpLearningProgress>(() => loadLearningProgress());

  useEffect(() => {
    if (requestedChapterId) {
      setViewTab("video");
    }
  }, [requestedChapterId]);

  useEffect(() => {
    if (requestedModuleId) {
      setActiveModule(requestedModuleId);
      setViewTab("modules");
    }
  }, [requestedModuleId]);

  useEffect(() => {
    if (requestedSearchHint !== undefined && requestedSearchHint !== null) {
      setSearchQuery(requestedSearchHint);
    }
  }, [requestedSearchHint]);

  const markModuleCompleted = (modId: string) => {
    setProgress((prev) => {
      if (prev.completedModules.includes(modId)) return prev;
      const next: HelpLearningProgress = {
        ...prev,
        completedModules: [...prev.completedModules, modId],
      };
      saveLearningProgress(next);
      return next;
    });
  };

  const markChapterWatched = (chId: string) => {
    setProgress((prev) => {
      if (prev.watchedChapters.includes(chId)) return prev;
      const next: HelpLearningProgress = {
        ...prev,
        watchedChapters: [...prev.watchedChapters, chId],
      };
      saveLearningProgress(next);
      return next;
    });
  };

  const resetProgress = () => {
    const empty: HelpLearningProgress = { completedModules: [], watchedChapters: [] };
    setProgress(empty);
    setQuizAnswers({});
    saveLearningProgress(empty);
  };

  const searchResults = useMemo(
    () => searchHelpContent(searchQuery, liveChapters),
    [searchQuery, liveChapters]
  );

  const filteredGlossary = useMemo(
    () =>
      GLOSSARY_ENTRIES.filter((g) => {
        if (glossaryCategory !== "All" && g.category !== glossaryCategory) return false;
        const q = searchQuery.trim().toLowerCase();
        if (!q) return true;
        return (
          g.term.toLowerCase().includes(q) ||
          g.definition.toLowerCase().includes(q) ||
          g.example.toLowerCase().includes(q)
        );
      }),
    [glossaryCategory, searchQuery]
  );

  const filteredTrouble = useMemo(
    () =>
      TROUBLESHOOTING_ITEMS.filter((t) => {
        if (troubleCategory !== "All" && t.category !== troubleCategory) return false;
        const q = searchQuery.trim().toLowerCase();
        if (!q) return true;
        return (
          t.title.toLowerCase().includes(q) ||
          t.symptom.toLowerCase().includes(q) ||
          t.meaning.toLowerCase().includes(q) ||
          t.keywords.some((k) => k.toLowerCase().includes(q))
        );
      }),
    [troubleCategory, searchQuery]
  );

  const activeModuleMeta = HELP_MODULES.find((m) => m.id === activeModule) ?? HELP_MODULES[0];
  const moduleQuizzes = QUIZ_QUESTIONS.filter((q) => q.moduleId === activeModule);

  const renderQuizBlock = (modId: HelpModuleId) => {
    const qs = QUIZ_QUESTIONS.filter((q) => q.moduleId === modId);
    if (qs.length === 0) return null;
    return (
      <div className="rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-4 space-y-3" data-testid={`quiz-section-${modId}`}>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[#1B7A43] dark:text-emerald-300">
          <Sparkles className="h-3.5 w-3.5" />
          Optional Knowledge Check
        </div>
        <div className="space-y-3">
          {qs.map((q) => {
            const chosen = quizAnswers[q.id];
            const answered = chosen !== undefined;
            const correct = chosen === q.correctIndex;
            return (
              <div key={q.id} className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface)] p-3.5 space-y-2 text-xs">
                <div className="font-semibold text-[var(--rf-text)]">{q.question}</div>
                <div className="space-y-1.5">
                  {q.options.map((opt, idx) => {
                    const isPicked = chosen === idx;
                    const isRight = idx === q.correctIndex;
                    return (
                      <button
                        key={idx}
                        type="button"
                        data-testid={`quiz-${q.id}-opt-${idx}`}
                        onClick={() => setQuizAnswers((prev) => ({ ...prev, [q.id]: idx }))}
                        className={`block w-full rounded-xl border px-3 py-2 text-left transition ${
                          answered && isRight
                            ? "border-emerald-500 bg-emerald-50 text-emerald-950 dark:bg-emerald-950/40 dark:text-emerald-100"
                            : answered && isPicked && !isRight
                            ? "border-rose-400 bg-rose-50 text-rose-900 dark:bg-rose-950/40 dark:text-rose-200"
                            : isPicked
                            ? "border-[#1B7A43] bg-[var(--rf-mint-surface)]"
                            : "border-[var(--rf-border)] hover:bg-[var(--rf-pill)]"
                        }`}
                      >
                        {opt}
                      </button>
                    );
                  })}
                </div>
                {answered && (
                  <div
                    data-testid={`quiz-${q.id}-feedback`}
                    className={`rounded-lg px-3 py-2 text-[11px] ${
                      correct
                        ? "bg-emerald-50 text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200"
                        : "bg-amber-50 text-amber-950 dark:bg-amber-950/40 dark:text-amber-200"
                    }`}
                  >
                    <strong>{correct ? "Correct:" : "Explanation:"}</strong> {q.explanation}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-5" data-testid="help-page">
      {/* Header & Unified Search Bar */}
      <section className="rf-ceramic rounded-[22px] p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <ReconForgeLogo size="sm" showWordmark={false} />
            <div>
              <h1 className="font-display text-lg font-bold text-[var(--rf-text)]">Help &amp; Learning</h1>
              <p className="mt-0.5 text-xs text-[var(--rf-text-secondary)]">
                Everything you need to operate ReconForge confidently, from your first validation to advanced discrepancy investigation.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="help-replay-onboarding-btn"
              onClick={onReplayOnboarding}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface)] px-3.5 py-1.5 text-xs font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
            >
              <Sparkles className="h-3.5 w-3.5 text-[#1B7A43]" />
              Show Welcome Guide
            </button>
            <button
              type="button"
              data-testid="help-start-validation-btn"
              onClick={onStartValidation}
              className="rf-btn-primary inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold"
            >
              Start Validation <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Live Search across Modules, Troubleshooting, Glossary & Video Chapters */}
        <div className="relative">
          <Search className="pointer-events-none absolute left-3.5 top-2.5 h-4 w-4 text-[var(--rf-text-muted)]" />
          <input
            type="text"
            aria-label="Search guides, features, errors and concepts"
            data-testid="help-search-input"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search guides, features, errors and concepts..."
            className="w-full rounded-2xl border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] py-2 pl-10 pr-9 text-xs text-[var(--rf-text)] focus:border-[#1B7A43] focus:outline-none"
          />
          {searchQuery && (
            <button
              type="button"
              aria-label="Clear help search"
              data-testid="help-search-clear-btn"
              onClick={() => setSearchQuery("")}
              className="absolute right-3 top-2 rounded p-0.5 text-[var(--rf-text-muted)] hover:text-[var(--rf-text)]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        {searchQuery.trim() && (
          <div
            data-testid="help-search-results"
            className="rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3.5 space-y-2"
          >
            <div className="flex items-center justify-between text-[11px] font-semibold text-[var(--rf-text-secondary)]">
              <span>Search Results ({searchResults.length})</span>
              <span>Searching modules, glossary, FAQs &amp; video transcript</span>
            </div>
            {searchResults.length === 0 ? (
              <div data-testid="help-search-empty" className="py-4 text-center text-xs text-[var(--rf-text-muted)]">
                No matching help articles, errors, or concepts found for &ldquo;{searchQuery}&rdquo;. Try keywords such as
                &ldquo;primary key&rdquo;, &ldquo;duplicate in source&rdquo;, &ldquo;redo validation&rdquo;, &ldquo;refresh cache&rdquo;, or &ldquo;horizontal comparison&rdquo;.
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2 max-h-64 overflow-y-auto">
                {searchResults.slice(0, 12).map((hit) => (
                  <button
                    key={hit.id}
                    type="button"
                    data-testid={`help-hit-${hit.id}`}
                    onClick={() => {
                      if (hit.targetChapterId) {
                        setViewTab("video");
                      } else if (hit.targetModuleId) {
                        setActiveModule(hit.targetModuleId);
                        setViewTab("modules");
                      }
                    }}
                    className="flex flex-col items-start rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface)] p-2.5 text-left hover:border-[#1B7A43] transition"
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="rounded bg-[var(--rf-mint-surface)] px-1.5 py-0.5 text-[10px] font-bold text-[#14532D] dark:text-emerald-300">
                        {hit.sourceType}
                      </span>
                      <span className="font-mono text-[10px] text-[var(--rf-text-muted)]">
                        match: {hit.matchedKeyword}
                      </span>
                    </div>
                    <div className="mt-1 text-xs font-bold text-[var(--rf-text)]">{hit.title}</div>
                    <div className="mt-0.5 text-[11px] text-[var(--rf-text-secondary)] line-clamp-2">{hit.snippet}</div>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Hero Feature Card + Honest Learning Progress */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <section
          data-testid="help-hero-card"
          className="lg:col-span-2 rounded-[22px] p-6 text-white shadow-lg flex flex-col justify-between gap-4"
          style={{ background: "linear-gradient(135deg, #071D11 0%, #14532D 58%, #1B7A43 100%)" }}
        >
          <div className="space-y-2 max-w-2xl">
            <div className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-0.5 text-[10px] font-mono uppercase tracking-wider text-[#5AC48B]">
              <BookOpen className="h-3 w-3" /> ReconForge Learning Centre
            </div>
            <h2 className="font-display text-xl font-bold text-white">Learn ReconForge</h2>
            <p className="text-xs leading-relaxed text-emerald-100/90">
              Understand your data, execute validations and investigate migration differences with confidence.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              data-testid="hero-getting-started-btn"
              onClick={() => {
                setActiveModule("module-a");
                setViewTab("modules");
              }}
              className="inline-flex items-center gap-1.5 rounded-full bg-white px-4 py-2 text-xs font-bold text-[#071D11] shadow-sm hover:bg-emerald-50"
            >
              Start Getting Started Guide <ArrowRight className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              data-testid="hero-watch-walkthrough-btn"
              onClick={() => setViewTab("video")}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/30 bg-white/10 px-4 py-2 text-xs font-semibold text-white hover:bg-white/20"
            >
              <PlayCircle className="h-3.5 w-3.5 text-[#5AC48B]" />
              Watch Product Walkthrough
            </button>
          </div>
        </section>

        {/* Honest Tracked Progress Card (localStorage learning keys only) */}
        <section
          data-testid="help-progress-card"
          className="rf-ceramic rounded-[22px] p-5 flex flex-col justify-between gap-3"
        >
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--rf-text-muted)]">
                Your Learning Progress
              </h3>
              <button
                type="button"
                data-testid="help-reset-progress-btn"
                onClick={resetProgress}
                className="text-[11px] font-semibold text-[var(--rf-text-secondary)] hover:text-[#B91C1C] hover:underline"
              >
                Reset Progress
              </button>
            </div>
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-2xl font-bold text-[#1B7A43] dark:text-emerald-300" data-testid="help-progress-modules-count">
                {progress.completedModules.length} / {HELP_MODULES.length}
              </span>
              <span className="text-xs text-[var(--rf-text-secondary)]">modules completed</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--rf-pill)]">
              <div
                className="h-full rounded-full bg-[#1B7A43] transition-all duration-300"
                style={{ width: `${Math.round((progress.completedModules.length / HELP_MODULES.length) * 100)}%` }}
              />
            </div>
            <div className="text-[11px] font-mono text-[var(--rf-text-muted)]">
              Video chapters viewed: {progress.watchedChapters.length} / {liveChapters.length}
            </div>
          </div>
          <p className="text-[11px] text-[var(--rf-text-muted)]">
            Tracks only local module checkboxes &amp; chapter views—resetting never alters settings, profiles, or run history.
          </p>
        </section>
      </div>

      {/* Primary Section Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--rf-border)] pb-3">
        <div
          role="tablist"
          aria-label="Help & Learning sections"
          data-testid="help-section-tabs"
          className="inline-flex flex-wrap items-center gap-1 rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-pill)] p-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={viewTab === "modules"}
            data-testid="help-tab-modules"
            onClick={() => setViewTab("modules")}
            className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs font-semibold transition ${
              viewTab === "modules"
                ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
            }`}
          >
            <BookOpen className="h-3.5 w-3.5 text-[#1B7A43]" />
            Learning Modules (A–I)
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewTab === "video"}
            data-testid="help-tab-video"
            onClick={() => setViewTab("video")}
            className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs font-semibold transition ${
              viewTab === "video"
                ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
            }`}
          >
            <PlayCircle className="h-3.5 w-3.5 text-[#1B7A43]" />
            Video Walkthrough ({liveChapters.length} Chapters)
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewTab === "tours"}
            data-testid="help-tab-tours"
            onClick={() => setViewTab("tours")}
            className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs font-semibold transition ${
              viewTab === "tours"
                ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
            }`}
          >
            <Compass className="h-3.5 w-3.5 text-[#1B7A43]" />
            Interactive Guided Tours ({GUIDED_TOURS.length})
          </button>
        </div>
      </div>

      {/* Note: Keep TutorialVideoPlayer mounted whenever video tab is selected, AND also mounted cleanly when deep-linked */}
      {viewTab === "video" && (
        <TutorialVideoPlayer
          requestedChapterId={requestedChapterId}
          onChapterVisited={markChapterWatched}
          onChaptersLoaded={setLiveChapters}
        />
      )}

      {/* GUIDED TOURS CATALOG */}
      {viewTab === "tours" && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3" data-testid="guided-tours-catalog">
          {GUIDED_TOURS.map((tour) => (
            <div key={tour.id} className="rf-ceramic rounded-[20px] p-5 flex flex-col justify-between gap-3">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="rounded-full bg-[var(--rf-mint-surface)] px-2.5 py-0.5 text-[10px] font-bold text-[#14532D] dark:text-emerald-300">
                    {tour.steps.length} interactive steps
                  </span>
                </div>
                <h3 className="text-sm font-bold text-[var(--rf-text)]">{tour.title}</h3>
                <p className="text-xs text-[var(--rf-text-secondary)]">{tour.summary}</p>
              </div>

              <div className="flex items-center justify-between gap-2 pt-2 border-t border-[var(--rf-border)]">
                <button
                  type="button"
                  onClick={() => {
                    setActiveModule(tour.linkedModuleId);
                    setViewTab("modules");
                  }}
                  className="text-[11px] font-semibold text-[var(--rf-text-secondary)] hover:underline"
                >
                  Read Guide
                </button>
                <button
                  type="button"
                  data-testid={`start-${tour.id}`}
                  onClick={() => onStartGuidedTour?.(tour)}
                  className="rf-btn-primary inline-flex items-center gap-1 rounded-full px-3.5 py-1.5 text-xs font-semibold"
                >
                  <Compass className="h-3.5 w-3.5" /> Start Tour
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* LEARNING MODULES A - I */}
      {viewTab === "modules" && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[290px_minmax(0,1fr)]">
          {/* Left Module Catalogue */}
          <aside className="rf-ceramic rounded-[20px] p-3 space-y-1 h-fit" aria-label="Learning modules" data-testid="help-module-list">
            {HELP_MODULES.map((m) => {
              const active = activeModule === m.id;
              const done = progress.completedModules.includes(m.id);
              return (
                <button
                  key={m.id}
                  type="button"
                  data-testid={`help-nav-${m.id}`}
                  onClick={() => setActiveModule(m.id)}
                  className={`flex w-full items-start justify-between gap-2 rounded-xl px-3 py-2.5 text-left transition ${
                    active
                      ? "bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-100"
                      : "hover:bg-[var(--rf-surface-muted)] text-[var(--rf-text)]"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-[var(--rf-text-muted)]">
                      <span>{m.code}</span>
                      <span>&bull;</span>
                      <span>{m.estimatedMinutes} min</span>
                    </div>
                    <div className="truncate text-xs font-bold">{m.title}</div>
                  </div>
                  {done && <CheckCircle2 className="mt-1 h-4 w-4 shrink-0 text-[#1B7A43] dark:text-emerald-400" />}
                </button>
              );
            })}
          </aside>

          {/* Right Module Content */}
          <article className="rf-ceramic rounded-[22px] p-5 sm:p-6 space-y-5 text-xs leading-relaxed text-[var(--rf-text-secondary)]" data-testid={`help-content-${activeModule}`}>
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--rf-border)] pb-4">
              <div>
                <div className="text-[11px] font-mono font-bold uppercase tracking-wider text-[#1B7A43] dark:text-emerald-300">
                  {activeModuleMeta.code} &bull; {activeModuleMeta.audience}
                </div>
                <h2 className="mt-0.5 font-display text-lg font-bold text-[var(--rf-text)]">
                  {activeModuleMeta.title}
                </h2>
                <p className="mt-1 text-xs text-[var(--rf-text-secondary)]">{activeModuleMeta.subtitle}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {activeModuleMeta.linkedChapterId && (
                  <button
                    type="button"
                    onClick={() => setViewTab("video")}
                    className="inline-flex items-center gap-1 rounded-full border border-[var(--rf-border-strong)] px-3 py-1 text-[11px] font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
                  >
                    <PlayCircle className="h-3.5 w-3.5 text-[#1B7A43]" /> Watch Related Chapter
                  </button>
                )}
                <button
                  type="button"
                  data-testid={`mark-complete-${activeModule}`}
                  onClick={() => markModuleCompleted(activeModule)}
                  className={`inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-[11px] font-semibold transition ${
                    progress.completedModules.includes(activeModule)
                      ? "bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-300"
                      : "rf-btn-primary"
                  }`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {progress.completedModules.includes(activeModule) ? "Completed" : "Mark Complete"}
                </button>
              </div>
            </div>

            {/* MODULE A — GETTING STARTED */}
            {activeModule === "module-a" && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-4 space-y-1.5">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">1. What is ReconForge?</h3>
                    <p>
                      ReconForge is a local-first enterprise reconciliation platform built on Python, FastAPI, DuckDB, and
                      SQLite WAL. Your extracts are processed on your machine without uploading data to external cloud servers.
                    </p>
                  </div>
                  <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-4 space-y-1.5">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">2. Why Reconciliation Matters</h3>
                    <p>
                      Checking that Source has 10,000 rows and Target has 10,000 rows is never enough: 5 dropped rows + 5
                      accidental duplicates still total 10,000. ReconForge verifies keys, values, nulls, schemas, and sums.
                    </p>
                  </div>
                </div>

                <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-code)] p-4 space-y-2">
                  <h3 className="font-bold text-sm text-[var(--rf-text)]">3. Source vs Target</h3>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div>
                      <strong className="text-[var(--rf-text)]">Source (System A)</strong>: Your trusted legacy baseline
                      extract before migration or transformation.
                    </div>
                    <div>
                      <strong className="text-[var(--rf-text)]">Target (System B)</strong>: The migrated dataset or cloud
                      warehouse export you are certifying.
                    </div>
                  </div>
                </div>

                <div className="space-y-2">
                  <h3 className="font-bold text-sm text-[var(--rf-text)]">4–7. End-to-End Flow Inside ReconForge</h3>
                  <ol className="list-decimal pl-5 space-y-1.5">
                    <li>
                      <strong>Understand Overview:</strong> Inspect persisted KPI cards (Total, Succeeded, Failed, Active),
                      7-day analytics bars, Validation Outcomes 180° gauge, Attention Required alerts, and Pair Queue.
                    </li>
                    <li>
                      <strong>Create Your First Validation:</strong> Click <strong>New Validation</strong> in the sidebar to
                      start a fresh 5-step wizard (select mode, choose files via Windows Explorer Browse buttons, inspect schema
                      and primary keys, check rules, and launch).
                    </li>
                    <li>
                      <strong>Review Results in Dedicated Tab:</strong> Each launched validation opens in its own browser tab (
                      <code>/validation-runs/&lt;run_id&gt;</code>) showing Run Summary, Input Summary, and 4 tabs (Excel Preview,
                      Drift Diagnostics, Control Totals, Schema &amp; Exports).
                    </li>
                    <li>
                      <strong>Download Reports:</strong> Grab 5-tab pair Excel workbooks, Master batch workbooks, Audit HTML
                      certificates, JSON summaries, or Parquet / <code>.csv.gz</code> full diffs from{" "}
                      <strong>Schema &amp; Exports</strong> or <strong>Reports &amp; Exports</strong>.
                    </li>
                  </ol>
                </div>
              </div>
            )}

            {/* MODULE B — NEW VALIDATION 5-STEP GUIDE */}
            {activeModule === "module-b" && (
              <div className="space-y-4">
                <div className="rounded-xl border border-emerald-500/30 bg-[var(--rf-mint-surface)] p-3 text-[#14532D] dark:text-emerald-200 font-semibold">
                  ReconForge&apos;s New Validation wizard uses exactly five streamlined steps (1. Choose Type &rarr; 2. Select
                  Inputs &rarr; 3. Inspect &amp; Pair &rarr; 4. Configure Rules &rarr; 5. Review &amp; Start).
                </div>

                <div className="space-y-3">
                  <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-2">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">Step 1 — Choose Type (All 4 Validation Modes)</h3>
                    <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <li className="rounded-lg bg-[var(--rf-surface-muted)] p-2.5">
                        <strong>Single File Pair:</strong> One baseline file vs one migrated file (e.g. Q4 orders CSV vs Parquet).
                      </li>
                      <li className="rounded-lg bg-[var(--rf-surface-muted)] p-2.5">
                        <strong>Bulk Folder Batch:</strong> Match and validate dozens of feeds across Source and Target directories.
                      </li>
                      <li className="rounded-lg bg-[var(--rf-surface-muted)] p-2.5">
                        <strong>Manifest File:</strong> Repeatable YAML/JSON/CSV job manifests with per-feed primary keys.
                      </li>
                      <li className="rounded-lg bg-[var(--rf-surface-muted)] p-2.5">
                        <strong>Multi-Shard Merge:</strong> Combine partitioned chunks (e.g. <code>part_*.csv</code>) before comparison.
                      </li>
                    </ul>
                  </div>

                  <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-2">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">Step 2 — Select Source &amp; Target Inputs</h3>
                    <p>
                      Click native Windows <strong>Browse File / Browse Folder</strong> buttons to choose inputs from anywhere on
                      your workstation without editing environment variables—ReconForge stores scoped grants under{" "}
                      <strong>Settings &amp; Appearance &rarr; Authorised Input Locations</strong>. Alternatively open the built-in{" "}
                      <strong>Workspace Browser</strong> on headless or container runs.
                    </p>
                    <p>
                      Supported formats: <code>CSV</code>, <code>TSV</code>, pipe-delimited <code>TXT</code>, Excel{" "}
                      <code>XLSX/XLSM/XLS</code>, <code>Parquet</code>, <code>JSON/JSONL</code>, plus <code>.gz</code> and{" "}
                      <code>.zst</code>. Optionally set Validation Name and Bulk Filename Prefixes to strip.
                    </p>
                  </div>

                  <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-2">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">Step 3 — Inspect Inputs &amp; Discover Primary Keys</h3>
                    <p>
                      Clicking <strong>Inspect Inputs &amp; Discover Keys</strong> profiles format, encoding, delimiter, header
                      confidence, exact/estimated row counts, common vs drifted columns, and tests candidate key uniqueness across
                      your dataset. Check composite keys or bulk file pair suggestions carefully before proceeding.
                    </p>
                  </div>

                  <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-2">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">Step 4 — Configure Rules &amp; Tolerances</h3>
                    <p>
                      Tune Primary Key columns, whitespace trimming, case sensitivity, Null/NaN handling, Date &amp; Boolean
                      normalization, high-precision DECIMAL(38,18) <strong>Absolute</strong> &amp; <strong>Relative</strong> tolerances,
                      Column Mappings, Ignored Columns, Duplicate Handling policies, and optional PII masking / report sample limits in{" "}
                      <strong>Validation Rules</strong>.
                    </p>
                  </div>

                  <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-2">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">Step 5 — Review &amp; Execute</h3>
                    <p>
                      Verify effective run name, validation mode, pair count, primary keys, and rules. Clicking{" "}
                      <strong>Start Validation Run</strong> creates a fresh isolated <code>run_id</code>, hashes inputs, queues DuckDB
                      execution, and opens a dedicated browser tab at <code>/validation-runs/&lt;run_id&gt;</code>.
                    </p>
                  </div>
                </div>
              </div>
            )}

            {/* MODULE C — PRIMARY KEYS & DUPLICATES */}
            {activeModule === "module-c" && (
              <div className="space-y-4">
                <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-4 space-y-2">
                  <h3 className="flex items-center gap-1.5 font-bold text-sm text-[var(--rf-text)]">
                    <Key className="h-4 w-4 text-amber-600" />
                    What is a Primary Key? (Visual UID Example)
                  </h3>
                  <p>
                    A Primary Key gives each record an unmistakable identity so ReconForge can align Source and Target rows even
                    when Cloud exports change row sorting. Here, <code>UID</code> identifies each row:
                  </p>
                  <div className="overflow-x-auto rounded-lg border border-[var(--rf-border)] bg-[var(--rf-surface)] max-w-md">
                    <table className="w-full text-left font-mono text-[11px]">
                      <thead className="bg-[var(--rf-surface-muted)] text-[var(--rf-text)]">
                        <tr>
                          <th className="px-3 py-1.5">UID (PK)</th>
                          <th className="px-3 py-1.5">Customer</th>
                          <th className="px-3 py-1.5 text-right">Amount</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--rf-border)]">
                        <tr><td className="px-3 py-1 font-bold">101</td><td className="px-3 py-1">Rahul</td><td className="px-3 py-1 text-right">500</td></tr>
                        <tr><td className="px-3 py-1 font-bold">102</td><td className="px-3 py-1">Amit</td><td className="px-3 py-1 text-right">700</td></tr>
                        <tr><td className="px-3 py-1 font-bold">103</td><td className="px-3 py-1">Neha</td><td className="px-3 py-1 text-right">900</td></tr>
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div className="rounded-xl border border-amber-400/40 bg-amber-50/70 p-3.5 dark:bg-amber-950/30 space-y-1.5">
                    <div className="font-bold text-[var(--rf-text)]">What does Duplicate in Source_A mean?</div>
                    <p>
                      The chosen key occurs two or more times inside your original Source dataset—for example, UID{" "}
                      <code>102 (Amit)</code> appearing twice in Source. Review whether your key is too coarse or Source has duplicate rows.
                    </p>
                  </div>
                  <div className="rounded-xl border border-amber-400/40 bg-amber-50/70 p-3.5 dark:bg-amber-950/30 space-y-1.5">
                    <div className="font-bold text-[var(--rf-text)]">What does Duplicate in Target_B mean?</div>
                    <p>
                      The chosen key occurs two or more times in Target—for example, UID <code>103 (Neha)</code> inserted twice by an
                      un-idempotent Target migration load.
                    </p>
                  </div>
                </div>

                <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-bold text-sm text-[var(--rf-text)]">
                      Interactive Primary Key Explorer
                    </h3>
                    <span className="rounded-full bg-[var(--rf-pill)] px-2.5 py-0.5 text-[10px] font-semibold">
                      Illustrative Training Data — Not Real User Files
                    </span>
                  </div>
                  <p>
                    Notice that a unique column must also identify the same logical record across Source and Target! Compare selecting{" "}
                    <code>Customer_ID</code> vs <code>Order_ID</code> vs Composite Key on this sample Orders extract:
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {(
                      [
                        { id: "Customer_ID", label: "Customer_ID" },
                        { id: "Order_ID", label: "Order_ID" },
                        { id: "Composite", label: "Customer_ID + Order_ID" },
                      ] as const
                    ).map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        data-testid={`pk-demo-choice-${opt.id}`}
                        onClick={() => setPkDemoChoice(opt.id)}
                        className={`rounded-full border px-3 py-1 font-mono text-[11px] font-semibold ${
                          pkDemoChoice === opt.id
                            ? "border-[#1B7A43] bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-200"
                            : "border-[var(--rf-border-strong)] hover:bg-[var(--rf-pill)]"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                  <div data-testid="pk-demo-result" className="rounded-xl bg-[var(--rf-surface-code)] p-3 space-y-2">
                    {pkDemoChoice === "Customer_ID" && (
                      <div className="text-rose-700 dark:text-rose-300 font-semibold">
                        Uniqueness: 75% (C-10 appears on 2 different orders ORD-501 and ORD-502!) &rarr; Produces DUPLICATE_IN_SOURCE_A / DUPLICATE_IN_TARGET_B warnings. Choose Order_ID or a Composite Key.
                      </div>
                    )}
                    {pkDemoChoice === "Order_ID" && (
                      <div className="text-emerald-700 dark:text-emerald-300 font-semibold">
                        Uniqueness: 100% across all 4 rows (ORD-501 .. ORD-504) &rarr; Clean 1-to-1 primary key when each Order_ID represents one order header row.
                      </div>
                    )}
                    {pkDemoChoice === "Composite" && (
                      <div className="text-emerald-700 dark:text-emerald-300 font-semibold">
                        Uniqueness: 100% Composite Key (Customer_ID, Order_ID) &rarr; Essential on detail tables where Order_ID repeats per line or tenant.
                      </div>
                    )}
                    <div className="overflow-x-auto">
                      <table className="w-full text-left font-mono text-[11px]">
                        <thead>
                          <tr className="text-[var(--rf-text-muted)]">
                            <th className="py-1 pr-3">Customer_ID</th>
                            <th className="py-1 pr-3">Order_ID</th>
                            <th className="py-1 pr-3">Item</th>
                            <th className="py-1 text-right">Amount</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--rf-border)]">
                          {PK_DEMO_ROWS.map((r) => {
                            const dupHighlight = pkDemoChoice === "Customer_ID" && r.customerId === "C-10";
                            return (
                              <tr key={r.orderId} className={dupHighlight ? "bg-rose-500/10" : ""}>
                                <td className="py-1 pr-3">{r.customerId}</td>
                                <td className="py-1 pr-3">{r.orderId}</td>
                                <td className="py-1 pr-3">{r.item}</td>
                                <td className="py-1 text-right">{r.amount}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* MODULE D — BULK FOLDER PAIRING */}
            {activeModule === "module-d" && (
              <div className="space-y-4">
                <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-4 space-y-2">
                  <h3 className="flex items-center gap-1.5 font-bold text-sm text-[var(--rf-text)]">
                    <FolderKanban className="h-4 w-4 text-[#1B7A43]" />
                    How Filename Normalization Matches Folders
                  </h3>
                  <p>
                    During cloud migrations, Source and Target folders frequently contain prefixes, environment labels, extract UUIDs,
                    and export timestamps. ReconForge strips recognized wrappers strictly at filename boundaries and preserves core
                    business dataset tokens:
                  </p>
                  <div className="rounded-xl bg-[var(--rf-surface-code)] p-3 font-mono text-[11px] space-y-1">
                    <div>Source: <strong>SRC_CUSTOMER_2026.csv</strong> &rarr; stripped <code>SRC_</code> &rarr; stem <code>customer_2026</code></div>
                    <div>Target: <strong>TGT_CUSTOMER_2026.csv</strong> &rarr; stripped <code>TGT_</code> &rarr; stem <code>customer_2026</code></div>
                    <div className="text-emerald-700 dark:text-emerald-300 font-semibold">Result: AUTO_PAIRED (100% deterministic match)</div>
                  </div>
                  <p>
                    A wrong pairing is far worse than an unmatched file—ReconForge <strong>never</strong> pairs files merely because
                    they occupy the same alphabetical index.
                  </p>
                </div>

                <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-2">
                  <h3 className="font-bold text-sm text-[var(--rf-text)]">Recovering From Unmatched or Zero-Pair Folders</h3>
                  <ul className="list-disc pl-5 space-y-1.5">
                    <li>
                      <strong>Custom Prefixes &amp; Environment Aliases:</strong> Enter prefixes like{" "}
                      <code>McLiveboard_archives</code> or aliases like <code>aws, gcp</code> in Step 2 and click{" "}
                      <strong>Inspect Inputs</strong> again.
                    </li>
                    <li>
                      <strong>Manual 1-to-1 Pairing Dropdowns:</strong> Every Source file displays a Target selector dropdown in Step 3.
                      Duplicate Target claims are blocked automatically before launch so one Target file can never be bound to two
                      Source feeds accidentally.
                    </li>
                    <li>
                      <strong>Multiple Snapshots (Ambiguous):</strong> When multiple timestamped files compete, Step 3 marks them{" "}
                      <code>NEEDS_REVIEW</code> so you confirm the right Target file explicitly.
                    </li>
                  </ul>
                </div>
              </div>
            )}

            {/* MODULE E — EXECUTION, FRESHNESS, REDO & REFRESH CACHE */}
            {activeModule === "module-e" && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                  <div className="rounded-xl border border-[var(--rf-border)] p-3.5 space-y-1">
                    <div className="font-bold text-[var(--rf-text)]">1. Fresh New Validation</div>
                    <p>
                      Creates a brand-new <code>run_id</code>, captures SHA-256 checksums for all inputs before execution, runs inside an
                      isolated <code>runs/&lt;run_id&gt;/</code> directory, and re-verifies SHA-256 hashes after completion.
                    </p>
                  </div>
                  <div className="rounded-xl border border-[var(--rf-border)] p-3.5 space-y-1">
                    <div className="font-bold text-[var(--rf-text)]">2. Redo Validation</div>
                    <p>
                      Runs a fresh preflight check against the original run&apos;s frozen configuration, reports any modified or added files,
                      launches a new isolated <code>run_id</code> linked via <code>rerun_of_run_id</code>, and leaves the original run immutable.
                    </p>
                  </div>
                  <div className="rounded-xl border border-[var(--rf-border)] p-3.5 space-y-1">
                    <div className="font-bold text-[var(--rf-text)]">3. Refresh Cache</div>
                    <p>
                      Retrieves updated application data (<code>Cache-Control: no-store</code>) and invalidates eligible disposable
                      application-managed scratch dirs (&gt;2 hours old when idle).
                    </p>
                  </div>
                </div>

                <div className="rounded-xl border border-emerald-500/35 bg-[var(--rf-mint-surface)] p-4 space-y-1.5 text-[#14532D] dark:text-emerald-200">
                  <div className="flex items-center gap-1.5 font-bold">
                    <RefreshCw className="h-4 w-4" /> What Refresh Cache Never Touches
                  </div>
                  <p>
                    Refresh Cache NEVER deletes validation history, never deletes saved profiles, never deletes reports or generated Excel
                    workbooks, never deletes Source/Target input files, never cancels running jobs, and never resets authentication or theme preferences.
                    (If an active job is running, temp directory pruning is automatically skipped for safety.)
                  </p>
                </div>

                <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-1.5">
                  <div className="flex items-center gap-1.5 font-bold text-[var(--rf-text)]">
                    <RotateCcw className="h-4 w-4 text-[#1B7A43]" /> Step-by-Step Redo Workflow
                  </div>
                  <ol className="list-decimal pl-5 space-y-1">
                    <li>Open any completed/terminal run (from its run tab or History &amp; Trends) and click <strong>Redo Validation</strong>.</li>
                    <li>Inspect the preflight dialog: verify whether original inputs are unchanged, modified, or need pairing review.</li>
                    <li>Click <strong>Start Fresh Validation</strong> directly or click <strong>Review Configuration</strong> to adjust keys/rules first.</li>
                    <li>Inspect the newly opened run tab and follow its <strong>Parent Run</strong> badge back to Run A anytime for comparison.</li>
                  </ol>
                </div>
              </div>
            )}

            {/* MODULE F — RESULTS WORKSPACE */}
            {activeModule === "module-f" && (
              <div className="space-y-4">
                <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-4 space-y-2">
                  <h3 className="font-bold text-sm text-[var(--rf-text)]">
                    Per-Run Browser Tabs, Run Summary &amp; Input Summary
                  </h3>
                  <p>
                    Each submitted or opened run opens in its own dedicated browser tab (<code>/validation-runs/&lt;run_id&gt;</code>) so
                    you can inspect multiple runs side by side without state contamination. Above the tabs:
                  </p>
                  <ul className="list-disc pl-5 space-y-1">
                    <li>
                      <strong>Run Summary:</strong> Persisted validation name, Run ID, mode, authoritative run status (distinct from
                      record match rate), timestamps, duration, completed/failed pair counts, and redo lineage.
                    </li>
                    <li>
                      <strong>Input Summary:</strong> Exact recorded filenames, formats, sizes, row counts, SHA-256 fingerprints, and live
                      disk status (preserving historical metadata even if files are later moved/deleted, marked &ldquo;Unavailable now&rdquo;).
                    </li>
                  </ul>
                </div>

                {/* Horizontal vs Vertical Excel Comparison Demo Box */}
                <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="flex items-center gap-1.5 font-bold text-sm text-[var(--rf-text)]">
                      <FileSpreadsheet className="h-4 w-4 text-[#1B7A43]" />
                      Tab 1 — Excel Preview (Horizontal &amp; Vertical Source vs Target)
                    </h3>
                    <div className="inline-flex rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] p-0.5 text-[11px]">
                      <button
                        type="button"
                        onClick={() => setDemoLayoutPreview("horizontal")}
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-semibold ${
                          demoLayoutPreview === "horizontal" ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-sm" : ""
                        }`}
                      >
                        <Columns2 className="h-3 w-3" /> Horizontal
                      </button>
                      <button
                        type="button"
                        onClick={() => setDemoLayoutPreview("vertical")}
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-semibold ${
                          demoLayoutPreview === "vertical" ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-sm" : ""
                        }`}
                      >
                        <Rows2 className="h-3 w-3" /> Vertical
                      </button>
                    </div>
                  </div>
                  <p>
                    Source A and Target B panes align strictly by reconciliation key (not raw CSV row index). Use{" "}
                    <strong>Generated Workbook</strong> to browse all 5 Excel tabs (Summary, Reconciliation Report, Column Mismatch
                    Profile, Numeric Aggregates, Schema Drift) and click <strong>Download .xlsx</strong> anytime.
                  </p>
                  <div className={demoLayoutPreview === "horizontal" ? "grid grid-cols-2 gap-2" : "flex flex-col gap-2"}>
                    <div className="rounded-lg border border-slate-300 bg-slate-100/80 p-2.5 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-900">
                      <div className="font-bold text-[var(--rf-text)]">SOURCE A (Left / Top)</div>
                      <div>ORD-102 | VALUE_MISMATCH | 100.00</div>
                    </div>
                    <div className="rounded-lg border border-emerald-400/50 bg-emerald-50/80 p-2.5 font-mono text-[11px] dark:border-emerald-800 dark:bg-emerald-950/40">
                      <div className="font-bold text-[var(--rf-text)]">TARGET B (Right / Bottom)</div>
                      <div>ORD-102 | VALUE_MISMATCH | <span className="bg-rose-500/20 px-1 rounded font-bold text-rose-700 dark:text-rose-300">118.00</span></div>
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                  <div className="rounded-xl border border-[var(--rf-border)] p-3.5 space-y-1">
                    <div className="font-bold text-[var(--rf-text)]">Tab 2 — Drift Diagnostics (N)</div>
                    <p>
                      Dynamic finding count across Critical, Warning, and Passed checks. When fewer than 5 mismatched rows occur,{" "}
                      <code>INSUFFICIENT_EVIDENCE</code> explicitly avoids claiming a statistical pattern while reminding you that rows still differed.
                    </p>
                  </div>
                  <div className="rounded-xl border border-[var(--rf-border)] p-3.5 space-y-1">
                    <div className="font-bold text-[var(--rf-text)]">Tab 3 — Control Totals</div>
                    <p>
                      Compares record counts, distinct keys, duplicate/null counts, and numeric sums/min/max with tolerance evaluation—omitting sums safely on non-numeric text columns.
                    </p>
                  </div>
                  <div className="rounded-xl border border-[var(--rf-border)] p-3.5 space-y-1">
                    <div className="font-bold text-[var(--rf-text)]">Tab 4 — Schema &amp; Exports (N)</div>
                    <p>
                      Lists aligned, mapped, missing, and extra columns alongside real generated deliverables (<code>pair_excel</code>,{" "}
                      <code>master_excel</code>, <code>audit_html</code>, <code>summary_json</code>, <code>full_diffs_parquet</code>,{" "}
                      <code>full_diffs_csv_gz</code>).
                    </p>
                  </div>
                </div>
              </div>
            )}

            {/* MODULE G — TECHNICAL GLOSSARY */}
            {activeModule === "module-g" && (
              <div className="space-y-3" data-testid="help-glossary-section">
                <div className="flex flex-wrap gap-1.5">
                  {(["All", "Core", "Keys & Matching", "Rules & Precision", "Execution & System"] as const).map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setGlossaryCategory(cat)}
                      className={`rounded-full border px-3 py-1 text-[11px] font-semibold ${
                        glossaryCategory === cat
                          ? "border-[#1B7A43] bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-200"
                          : "border-[var(--rf-border-strong)] hover:bg-[var(--rf-pill)]"
                      }`}
                    >
                      {cat}
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {filteredGlossary.map((g) => (
                    <div key={g.id} className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3.5 space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-sm text-[var(--rf-text)]">{g.term}</span>
                        <span className="rounded bg-[var(--rf-surface)] px-2 py-0.5 text-[10px] font-mono text-[var(--rf-text-muted)]">{g.category}</span>
                      </div>
                      <p className="text-[var(--rf-text)]">{g.definition}</p>
                      <div className="rounded bg-[var(--rf-surface-code)] px-2.5 py-1.5 text-[11px]">
                        <strong>Example:</strong> {g.example}
                      </div>
                      <div className="text-[11px] text-[#1B7A43] dark:text-emerald-300">
                        <strong>Why it matters:</strong> {g.whyReconForgeCares}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* MODULE H — TROUBLESHOOTING & FAQ */}
            {activeModule === "module-h" && (
              <div className="space-y-3" data-testid="help-troubleshooting-section">
                <div className="flex flex-wrap gap-1.5">
                  {(
                    [
                      "All",
                      "Input Problems",
                      "Primary-Key Problems",
                      "Validation Problems",
                      "Results Problems",
                      "Cache & Navigation",
                    ] as const
                  ).map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setTroubleCategory(cat)}
                      className={`rounded-full border px-3 py-1 text-[11px] font-semibold ${
                        troubleCategory === cat
                          ? "border-[#1B7A43] bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-200"
                          : "border-[var(--rf-border-strong)] hover:bg-[var(--rf-pill)]"
                      }`}
                    >
                      {cat}
                    </button>
                  ))}
                </div>

                <div className="space-y-2.5">
                  {filteredTrouble.map((t) => {
                    const isOpen = Boolean(openTroubleIds[t.id]);
                    return (
                      <div key={t.id} className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3.5">
                        <button
                          type="button"
                          aria-expanded={isOpen}
                          data-testid={`trouble-toggle-${t.id}`}
                          onClick={() => setOpenTroubleIds((p) => ({ ...p, [t.id]: !p[t.id] }))}
                          className="flex w-full items-center justify-between gap-2 text-left"
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <Wrench className="h-3.5 w-3.5 shrink-0 text-[#B45309]" />
                            <div className="min-w-0">
                              <span className="font-bold text-[var(--rf-text)]">{t.title}</span>
                              <span className="ml-2 rounded bg-[var(--rf-surface)] px-1.5 py-0.5 text-[10px] font-mono text-[var(--rf-text-muted)]">
                                {t.category}
                              </span>
                            </div>
                          </div>
                          <ChevronDown className={`h-4 w-4 shrink-0 transition-transform ${isOpen ? "rotate-180" : ""}`} />
                        </button>
                        <p className="mt-1 text-[11px] text-[var(--rf-text-secondary)]">{t.symptom}</p>

                        {isOpen && (
                          <div className="mt-3 pt-3 border-t border-[var(--rf-border)] grid grid-cols-1 gap-3 md:grid-cols-2 text-[11px]">
                            <div className="space-y-1.5">
                              <div><strong>What it means:</strong> {t.meaning}</div>
                              <div>
                                <strong>Possible causes:</strong>
                                <ul className="list-disc pl-4">{t.causes.map((c, i) => <li key={i}>{c}</li>)}</ul>
                              </div>
                              <div>
                                <strong>How to investigate:</strong>
                                <ul className="list-disc pl-4">{t.investigate.map((c, i) => <li key={i}>{c}</li>)}</ul>
                              </div>
                            </div>
                            <div className="space-y-1.5">
                              <div className="text-emerald-800 dark:text-emerald-300">
                                <strong>Safe corrective actions:</strong>
                                <ul className="list-disc pl-4">{t.safeFix.map((c, i) => <li key={i}>{c}</li>)}</ul>
                              </div>
                              <div className="text-rose-700 dark:text-rose-300">
                                <strong>What must NOT be done:</strong> {t.doNotDo}
                              </div>
                              <div className="rounded bg-[var(--rf-surface-code)] p-2 font-mono text-[10px]">
                                <strong>Diagnostic info to capture:</strong> {t.captureForSupport}
                              </div>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* MODULE I — BEST PRACTICES & CAPABILITY INTEGRITY */}
            {activeModule === "module-i" && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {[
                    {
                      title: "Before Validation",
                      items: [
                        "Verify Source & Target files/folders exist and match the wave under test.",
                        "Inspect schemas in Step 3 for missing, extra, or renamed columns.",
                        "Confirm Primary Key uniqueness and check null/duplicate warnings explicitly.",
                        "Confirm bulk file pairing 1-to-1 assignments and numeric tolerance business rules.",
                        "Enable PII masking if exporting reports containing sensitive customer columns.",
                      ],
                    },
                    {
                      title: "During Validation",
                      items: [
                        "Monitor real execution status in your run tab rather than assuming immediate completion.",
                        "Avoid modifying or overwriting input CSV/Parquet files mid-execution.",
                        "Watch disk space warnings when DuckDB spills large multi-million-row runs.",
                      ],
                    },
                    {
                      title: "After Validation",
                      items: [
                        "Read Run Summary status, match rate, discrepancies, and failed pair count carefully.",
                        "Inspect every pair in Excel Preview (Horizontal & Vertical key-aligned views).",
                        "Review Drift Diagnostics evidence (checking sample size >= 5 vs Insufficient Evidence).",
                        "Verify Control Totals and download required audit Excel/HTML/Parquet artifacts.",
                      ],
                    },
                    {
                      title: "During Reruns",
                      items: [
                        "Confirm edited Target files finished saving cleanly on disk.",
                        "Check Redo preflight diff summary for changed, added, or missing files.",
                        "Keep Run A preserved and follow Parent Run lineage from Run B for comparison.",
                      ],
                    },
                  ].map((phase) => (
                    <div key={phase.title} className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-4 space-y-2">
                      <h3 className="font-bold text-sm text-[var(--rf-text)]">{phase.title}</h3>
                      <ul className="space-y-1.5">
                        {phase.items.map((it) => (
                          <li key={it} className="flex items-start gap-1.5">
                            <CheckSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#1B7A43]" />
                            <span>{it}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>

                {/* Honest Platform Capability Classification Matrix */}
                <div className="rounded-xl border border-[var(--rf-border)] p-4 space-y-2.5" data-testid="platform-capability-matrix">
                  <div className="flex items-center gap-1.5 font-bold text-sm text-[var(--rf-text)]">
                    <ShieldCheck className="h-4 w-4 text-[#1B7A43]" />
                    Platform Capability &amp; Limitation Status
                  </div>
                  <div className="divide-y divide-[var(--rf-border)]">
                    {PLATFORM_CAPABILITY_MATRIX.map((cap) => (
                      <div key={cap.feature} className="py-2 flex flex-wrap items-start justify-between gap-2">
                        <div className="max-w-2xl">
                          <div className="font-semibold text-[var(--rf-text)]">{cap.feature}</div>
                          <div className="text-[11px] text-[var(--rf-text-secondary)]">{cap.detail}</div>
                        </div>
                        <span
                          className={`shrink-0 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                            cap.status === "Available now"
                              ? "bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-300"
                              : cap.status === "Available with limitations"
                              ? "bg-amber-500/15 text-amber-800 dark:text-amber-300"
                              : "bg-[var(--rf-pill)] text-[var(--rf-text-muted)]"
                          }`}
                        >
                          {cap.status}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-code)] p-4 space-y-1.5">
                  <div className="flex items-center gap-1.5 font-bold text-[var(--rf-text)]">
                    <Layers className="h-3.5 w-3.5 text-[#1B7A43]" /> Future Release Documentation Sync Checklist
                  </div>
                  <ul className="list-disc pl-5 space-y-1 text-[11px]">
                    {DOCUMENTATION_SYNC_CHECKLIST.map((c) => <li key={c}>{c}</li>)}
                  </ul>
                </div>
              </div>
            )}

            {/* Module Knowledge Check & Next Module Navigation */}
            {moduleQuizzes.length > 0 && renderQuizBlock(activeModule)}
          </article>
        </div>
      )}
    </div>
  );
};
