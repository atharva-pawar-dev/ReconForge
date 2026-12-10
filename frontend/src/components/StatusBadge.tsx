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
      ? "inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-semibold tracking-wide border"
      : "inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-semibold tracking-wide border";

  if (up === "PASS" || up === "MATCH" || up === "AUTO_PAIRED") {
    return (
      <span className={`${clsBase} bg-emerald-50 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800`}>
        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        {up}
      </span>
    );
  }
  if (up === "SUCCEEDED") {
    return (
      <span className={`${clsBase} bg-sky-50 text-sky-800 border-sky-200 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-800`}>
        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        COMPLETED
      </span>
    );
  }
  if (up === "RUNNING" || up === "CANCEL_REQUESTED") {
    return (
      <span className={`${clsBase} bg-blue-50 text-blue-800 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800`}>
        <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin" aria-hidden="true" />
        {up}
      </span>
    );
  }
  if (up === "QUEUED") {
    return (
      <span className={`${clsBase} bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700`}>
        <Clock className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        QUEUED
      </span>
    );
  }
  if (up === "FAIL" || up === "VALUE_MISMATCH") {
    return (
      <span className={`${clsBase} bg-rose-50 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800`}>
        <XCircle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        {up}
      </span>
    );
  }
  if (up === "NEEDS_REVIEW" || up === "INTERRUPTED") {
    return (
      <span className={`${clsBase} bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800`}>
        <AlertTriangle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        {up}
      </span>
    );
  }
  if (up === "ERROR" || up === "FAILED") {
    return (
      <span className={`${clsBase} bg-red-50 text-red-800 border-red-300 dark:bg-red-950/70 dark:text-red-300 dark:border-red-800`}>
        <AlertCircle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        {up}
      </span>
    );
  }
  return (
    <span className={`${clsBase} bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800/80 dark:text-slate-300 dark:border-slate-700`}>
      <Slash className="w-3 h-3 shrink-0" aria-hidden="true" />
      {up}
    </span>
  );
};
