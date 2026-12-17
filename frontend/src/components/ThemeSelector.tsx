import React from "react";
import { Monitor, Moon, Sun } from "lucide-react";
import type { LightFinish, ResolvedTheme, ThemeMode } from "../hooks/useTheme";

interface ThemeSelectorProps {
  themeMode: ThemeMode;
  resolvedTheme: ResolvedTheme;
  onChange: (mode: ThemeMode) => void;
  lightFinish?: LightFinish;
  onChangeLightFinish?: (finish: LightFinish) => void;
  variant?: "compact" | "cards";
}

const OPTIONS: { id: ThemeMode; label: string; subtitle: string; desc: string; icon: React.ComponentType<{ className?: string }> }[] = [
  {
    id: "light",
    label: "Light",
    subtitle: "Sunlit Ceramic",
    desc: "Warm tactile ceramic surfaces with sharp high-contrast typography for daytime workspaces",
    icon: Sun,
  },
  {
    id: "dark",
    label: "Dark",
    subtitle: "Opal Noir",
    desc: "Low-glare obsidian ceramic surfaces tuned for extended forensic inspection",
    icon: Moon,
  },
  {
    id: "system",
    label: "System",
    subtitle: "OS Match",
    desc: "Automatically mirrors your Windows Light or Dark appearance dynamically",
    icon: Monitor,
  },
];

export const ThemeSelector: React.FC<ThemeSelectorProps> = ({
  themeMode,
  resolvedTheme,
  onChange,
  lightFinish,
  onChangeLightFinish,
  variant = "compact",
}) => {
  if (variant === "cards") {
    return (
      <div className="space-y-4">
        <div
          role="radiogroup"
          aria-label="Appearance preference"
          className="grid grid-cols-1 gap-3 sm:grid-cols-3"
          data-testid="theme-selector-cards"
        >
          {OPTIONS.map((opt) => {
            const Icon = opt.icon;
            const active = themeMode === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                role="radio"
                aria-checked={active}
                data-testid={`settings-theme-${opt.id}`}
                onClick={() => onChange(opt.id)}
                className={`rounded-2xl border p-4 text-left transition-all duration-200 ${
                  active
                    ? "border-[var(--rf-accent)] bg-[var(--rf-surface-strong)] ring-2 ring-[var(--rf-accent)]/20 shadow-[var(--rf-shadow-ceramic)]"
                    : "border-[var(--rf-border)] bg-[var(--rf-surface)] hover:border-[var(--rf-border-strong)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 text-sm font-semibold text-[var(--rf-text)]">
                    <Icon className={`h-4 w-4 ${active ? "text-[var(--rf-accent)]" : "text-[var(--rf-text-muted)]"}`} />
                    {opt.label}
                    <span className="text-[11px] font-normal text-[var(--rf-text-muted)]">
                      ({opt.subtitle})
                    </span>
                  </span>
                  {active && (
                    <span className="rounded-full bg-[var(--rf-accent)] px-2 py-0.5 text-[10px] font-semibold text-white">
                      Active{opt.id === "system" ? ` (${resolvedTheme})` : ""}
                    </span>
                  )}
                </div>
                <p className="mt-1.5 text-xs text-[var(--rf-text-secondary)]">{opt.desc}</p>
              </button>
            );
          })}
        </div>

        {/* Optional Light Surface Finish (Sunlit Ceramic vs Botanical) without complicating Mode switcher */}
        {onChangeLightFinish && (
          <div
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-4 py-2.5 text-xs"
            data-testid="light-finish-selector"
          >
            <div>
              <span className="font-semibold text-[var(--rf-text)]">Light Palette Finish:</span>{" "}
              <span className="text-[var(--rf-text-secondary)]">
                Choose warm Sunlit Ceramic (default) or muted Botanical paper when in Light mode.
              </span>
            </div>
            <div className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] p-1">
              {(
                [
                  { id: "ceramic", label: "Sunlit Ceramic", swatch: "#F5F2EB" },
                  { id: "botanical", label: "Botanical", swatch: "#D9ECD5" },
                ] as const
              ).map((fin) => {
                const selected = (lightFinish ?? "ceramic") === fin.id;
                return (
                  <button
                    key={fin.id}
                    type="button"
                    data-testid={`finish-option-${fin.id}`}
                    aria-pressed={selected}
                    onClick={() => onChangeLightFinish(fin.id)}
                    className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold transition ${
                      selected
                        ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-sm"
                        : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
                    }`}
                  >
                    <span
                      className="h-2.5 w-2.5 rounded-full border border-black/15"
                      style={{ backgroundColor: fin.swatch }}
                      aria-hidden="true"
                    />
                    {fin.label}
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <div
      role="radiogroup"
      aria-label="Appearance theme"
      data-testid="theme-selector"
      className="inline-flex items-center rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] p-[3px]"
    >
      {OPTIONS.map((opt) => {
        const Icon = opt.icon;
        const active = themeMode === opt.id;
        return (
          <button
            key={opt.id}
            type="button"
            role="radio"
            aria-checked={active}
            title={opt.id === "system" ? `System default (currently ${resolvedTheme})` : `${opt.label} (${opt.subtitle})`}
            data-testid={`theme-option-${opt.id}`}
            onClick={() => onChange(opt.id)}
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-all duration-200 ${
              active
                ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
            }`}
          >
            <Icon className={`h-3.5 w-3.5 ${active ? "text-[var(--rf-accent)]" : ""}`} aria-hidden="true" />
            <span>{opt.label}</span>
          </button>
        );
      })}
    </div>
  );
};
