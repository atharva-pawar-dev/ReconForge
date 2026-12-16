import React from "react";

interface ReconForgeLogoProps {
  size?: "sm" | "md" | "lg";
  showWordmark?: boolean;
  subtitle?: string;
  version?: string;
}

export const ReconForgeLogo: React.FC<ReconForgeLogoProps> = ({
  size = "md",
  showWordmark = true,
  subtitle = "DATA RECONCILIATION PLATFORM",
  version,
}) => {
  const iconDim = size === "sm" ? "h-8 w-8" : size === "lg" ? "h-11 w-11" : "h-9 w-9";
  const titleCls = size === "sm" ? "text-sm" : size === "lg" ? "text-lg" : "text-[15px]";

  return (
    <div className="inline-flex items-center gap-2.5 min-w-0" data-testid="reconforge-brand-logo">
      {/* Custom Emerald Overlapping-Dataset Geometric Reconciliation Mark */}
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 64 64"
        fill="none"
        className={`${iconDim} shrink-0 drop-shadow-sm`}
        aria-hidden="true"
      >
        <defs>
          <linearGradient id="rfEmeraldBg" x1="4" y1="4" x2="60" y2="60" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#1F7A46" />
            <stop offset="55%" stopColor="#14532D" />
            <stop offset="100%" stopColor="#071D11" />
          </linearGradient>
        </defs>
        <rect x="4" y="4" width="56" height="56" rx="16" fill="url(#rfEmeraldBg)" />
        {/* Left Source Hexagon/Diamond Plate */}
        <rect
          x="14"
          y="19"
          width="21"
          height="26"
          rx="6"
          fill="#E8F8EF"
          fillOpacity="0.24"
          stroke="#5AC48B"
          strokeWidth="2.5"
        />
        {/* Right Target Overlapping Plate */}
        <rect
          x="29"
          y="19"
          width="21"
          height="26"
          rx="6"
          fill="#5AC48B"
          fillOpacity="0.28"
          stroke="#ECFDF5"
          strokeWidth="2.5"
        />
        {/* Reconciled Intersection Core & Verified Check */}
        <circle cx="32" cy="32" r="9.5" fill="#5AC48B" />
        <path
          d="M27.6 32.2L30.7 35.3L36.7 28.9"
          stroke="#071D11"
          strokeWidth="2.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>

      {showWordmark && (
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className={`${titleCls} font-display font-bold tracking-tight text-[var(--rf-text)]`}>
              ReconForge
            </span>
            {version && (
              <span className="rounded-full border border-[var(--rf-border)] bg-[var(--rf-mint-surface)] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#1B7A43] dark:text-[#34D399]">
                v{version}
              </span>
            )}
          </div>
          {subtitle && (
            <div className="truncate text-[9.5px] font-semibold uppercase tracking-[0.09em] text-[var(--rf-text-muted)]">
              {subtitle}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
