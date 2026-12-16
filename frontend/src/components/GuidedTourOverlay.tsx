import React, { useEffect } from "react";
import { ArrowLeft, ArrowRight, Compass, RotateCcw, X } from "lucide-react";
import type { GuidedTourDefinition } from "../data/helpContent";

interface GuidedTourOverlayProps {
  tour: GuidedTourDefinition | null;
  stepIndex: number;
  onNext: () => void;
  onPrev: () => void;
  onSkip: () => void;
  onFinish: () => void;
  onRestart: () => void;
}

export const GuidedTourOverlay: React.FC<GuidedTourOverlayProps> = ({
  tour,
  stepIndex,
  onNext,
  onPrev,
  onSkip,
  onFinish,
  onRestart,
}) => {
  const step = tour?.steps[stepIndex];

  useEffect(() => {
    if (!tour || !step) return;
    const selector = `[data-testid="${step.targetTestId}"]`;
    const timer = window.setTimeout(() => {
      const el = document.querySelector(selector) as HTMLElement | null;
      if (el) {
        el.setAttribute("data-tour-highlight", "true");
        el.style.outline = "2px solid #1B7A43";
        el.style.outlineOffset = "3px";
        if (typeof el.scrollIntoView === "function") {
          el.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      }
    }, 120);

    return () => {
      window.clearTimeout(timer);
      const prev = document.querySelectorAll("[data-tour-highlight='true']");
      prev.forEach((node) => {
        const htmlNode = node as HTMLElement;
        htmlNode.removeAttribute("data-tour-highlight");
        htmlNode.style.outline = "";
        htmlNode.style.outlineOffset = "";
      });
    };
  }, [tour, step]);

  useEffect(() => {
    if (!tour) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onSkip();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tour, onSkip]);

  if (!tour || !step) return null;

  const isFirst = stepIndex <= 0;
  const isLast = stepIndex >= tour.steps.length - 1;

  return (
    <div
      role="dialog"
      aria-label={`Guided tour: ${tour.title}`}
      data-testid="guided-tour-overlay"
      className="fixed bottom-5 left-5 z-50 w-[min(420px,calc(100vw-2.5rem))] rounded-[22px] border border-[#5AC48B]/60 bg-[#071D11] text-white p-4 shadow-2xl space-y-3"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-xl bg-[#1B7A43] text-white">
            <Compass className="h-4 w-4" aria-hidden="true" />
          </div>
          <div>
            <div className="text-[10px] font-mono uppercase tracking-wider text-[#5AC48B]">
              {tour.title} &bull; Step {stepIndex + 1} of {tour.steps.length}
            </div>
            <h3 className="text-sm font-bold text-white">{step.title}</h3>
          </div>
        </div>
        <button
          type="button"
          onClick={onSkip}
          data-testid="tour-skip-icon-btn"
          aria-label="Skip guided tour"
          className="rounded-lg p-1 text-emerald-200/80 hover:bg-white/10 hover:text-white"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <p className="text-xs leading-relaxed text-emerald-100/90">{step.description}</p>

      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-white/10">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={onSkip}
            data-testid="tour-skip-btn"
            className="rounded-full px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-white/10"
          >
            Skip
          </button>
          <button
            type="button"
            onClick={onRestart}
            data-testid="tour-restart-btn"
            className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-white/10"
          >
            <RotateCcw className="h-3 w-3" /> Restart
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={isFirst}
            onClick={onPrev}
            data-testid="tour-prev-btn"
            className="inline-flex items-center gap-1 rounded-full border border-white/25 px-3 py-1 text-[11px] font-semibold text-white hover:bg-white/10 disabled:opacity-40"
          >
            <ArrowLeft className="h-3 w-3" /> Previous
          </button>
          {isLast ? (
            <button
              type="button"
              onClick={onFinish}
              data-testid="tour-finish-btn"
              className="rounded-full bg-[#1B7A43] px-3.5 py-1 text-[11px] font-semibold text-white hover:bg-[#5AC48B] hover:text-[#071D11]"
            >
              Finish
            </button>
          ) : (
            <button
              type="button"
              onClick={onNext}
              data-testid="tour-next-btn"
              className="inline-flex items-center gap-1 rounded-full bg-[#1B7A43] px-3.5 py-1 text-[11px] font-semibold text-white hover:bg-[#5AC48B] hover:text-[#071D11]"
            >
              Next <ArrowRight className="h-3 w-3" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
