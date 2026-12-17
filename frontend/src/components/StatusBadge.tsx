import React from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Clock, Loader2, Slash, XCircle } from "lucide-react";

interface StatusBadgeProps {
  status: string;
  size?: "sm" | "md";
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({ status, size = "sm" }) => {
  const up = (status || "UNKNOWN").toUpperCase();
  const clsBase =
    size === "sm"
      ? "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold tracking-wide border whitespace-nowrap"
      : "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold tracking-wide border whitespace-nowrap";

  if (up === "PASS" || up === "MATCH" || up === "AUTO_PAIRED" || up === "MANUAL" || up === "MANUAL_PAIR") {
    return (
      <span
        className={`${clsBase} bg-[#E8F8EF] text-[#1B7A43] border-[#5AC48B]/40 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-400/30`}
      >
        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        {up}
      </span>
    );
  }
  if (up === "SUCCEEDED") {
    return (
      <span
        className={`${clsBase} bg-[#E8F8EF] text-[#14532D] border-[#5AC48B]/45 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-400/30`}
      >
        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        COMPLETED
      </span>
    );
  }
  if (up === "RUNNING" || up === "CANCEL_REQUESTED") {
    return (
      <span
        className={`${clsBase} bg-[#E8F8EF] text-[#1B7A43] border-[#5AC48B]/50 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-400/35`}
      >
        <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin" aria-hidden="true" />
        {up}
      </span>
    );
  }
  if (up === "QUEUED") {
    return (
      <span className={`${clsBase} bg-[var(--rf-pill)] text-[var(--rf-text-secondary)] border-[var(--rf-border)]`}>
        <Clock className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        QUEUED
      </span>
    );
  }
  if (up === "FAIL" || up === "FAILED" || up === "ERROR" || up === "VALUE_MISMATCH") {
    return (
      <span
        className={`${clsBase} bg-rose-50 text-[#B91C1C] border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-400/30`}
      >
        {up === "ERROR" || up === "FAILED" ? (
          <AlertCircle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        ) : (
          <XCircle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        )}
        {up}
      </span>
    );
  }
  if (up === "INTERRUPTED") {
    return (
      <span
        className={`${clsBase} bg-rose-50/80 text-[#B45309] border-rose-200/80 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-400/30`}
      >
        <AlertCircle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        INTERRUPTED
      </span>
    );
  }
  if (up === "ONLY_IN_SRC" || up === "ONLY_IN_TGT" || up === "NEEDS_REVIEW" || up === "UNPAIRED") {
    return (
      <span
        className={`${clsBase} bg-amber-50 text-[#B45309] border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-400/30`}
      >
        <AlertTriangle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        {up}
      </span>
    );
  }
  if (up === "CANCELLED" || up === "EXCLUDED") {
    return (
      <span className={`${clsBase} bg-[var(--rf-pill)] text-[var(--rf-text-muted)] border-[var(--rf-border)]`}>
        <Slash className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        {up}
      </span>
    );
  }
  return (
    <span className={`${clsBase} bg-[var(--rf-pill)] text-[var(--rf-text-secondary)] border-[var(--rf-border)]`}>
      {up}
    </span>
  );
};
