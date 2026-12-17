import React, { createContext, useContext } from "react";
import { HelpCircle } from "lucide-react";
import type { HelpModuleId } from "../data/helpContent";

export interface HelpContextValue {
  openHelpTopic: (moduleId: HelpModuleId, searchHint?: string) => void;
}

const HelpNavigationContext = createContext<HelpContextValue>({
  openHelpTopic: () => {},
});

export const HelpNavigationProvider = HelpNavigationContext.Provider;

export function useHelpNavigation(): HelpContextValue {
  return useContext(HelpNavigationContext);
}

interface HelpContextLinkProps {
  moduleId: HelpModuleId;
  searchHint?: string;
  label?: string;
  compact?: boolean;
  testId?: string;
}

export const HelpContextLink: React.FC<HelpContextLinkProps> = ({
  moduleId,
  searchHint,
  label = "Learn more",
  compact = false,
  testId,
}) => {
  const { openHelpTopic } = useHelpNavigation();
  return (
    <button
      type="button"
      data-testid={testId ?? `ctx-help-${moduleId}`}
      title={searchHint ? `Help & Learning: ${searchHint}` : `Open ${moduleId} guide in Help & Learning`}
      onClick={() => openHelpTopic(moduleId, searchHint)}
      className={`inline-flex items-center gap-1 rounded-full border border-[var(--rf-border)] bg-[var(--rf-surface)] text-[11px] font-semibold text-[#1B7A43] hover:border-[#1B7A43] hover:bg-[var(--rf-mint-surface)] dark:text-emerald-300 transition-colors ${
        compact ? "px-2 py-0.5" : "px-2.5 py-0.5"
      }`}
    >
      <HelpCircle className="h-3 w-3 shrink-0" aria-hidden="true" />
      {!compact && <span>{label}</span>}
    </button>
  );
};
