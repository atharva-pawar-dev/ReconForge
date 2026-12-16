import { useLayoutEffect, useRef, useState } from "react";

export interface SegmentedOption<T extends string> {
  id: T;
  label: string;
  count?: number;
  dotColor?: string;
  testId?: string;
}

interface GlidingSegmentedProps<T extends string> {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (next: T) => void;
  ariaLabel: string;
  size?: "sm" | "md";
  fullWidth?: boolean;
}

/**
 * KROMA-inspired segmented pill control using pure CSS spring transform transitions
 * (no background requestAnimationFrame loops; respects prefers-reduced-motion).
 */
export function GlidingSegmented<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  size = "sm",
  fullWidth = false,
}: GlidingSegmentedProps<T>) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const btnRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [thumbStyle, setThumbStyle] = useState<{ left: number; width: number } | null>(null);

  useLayoutEffect(() => {
    const activeBtn = btnRefs.current[value];
    if (activeBtn && typeof activeBtn.offsetLeft === "number" && activeBtn.offsetWidth > 0) {
      setThumbStyle({ left: activeBtn.offsetLeft, width: activeBtn.offsetWidth });
    }
  }, [value, options]);

  const padCls = size === "md" ? "px-3.5 py-1.5 text-xs" : "px-2.5 py-1 text-[11px]";

  return (
    <div
      ref={trackRef}
      role="tablist"
      aria-label={ariaLabel}
      className={`relative inline-flex items-center rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] p-[3px] ${
        fullWidth ? "w-full justify-between" : ""
      }`}
    >
      {thumbStyle && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute top-[3px] bottom-[3px] rounded-full bg-[var(--rf-pill-thumb)] shadow-[var(--rf-pill-shadow)] transition-all duration-300 ease-out"
          style={{
            left: `${thumbStyle.left}px`,
            width: `${thumbStyle.width}px`,
          }}
        />
      )}

      {options.map((opt) => {
        const active = opt.id === value;
        return (
          <button
            key={opt.id}
            ref={(el) => {
              btnRefs.current[opt.id] = el;
            }}
            type="button"
            role="tab"
            aria-selected={active}
            data-testid={opt.testId}
            onClick={() => onChange(opt.id)}
            className={`relative z-10 inline-flex items-center justify-center gap-1.5 rounded-full font-semibold whitespace-nowrap transition-colors ${padCls} ${
              fullWidth ? "flex-1" : ""
            } ${
              active
                ? "text-[var(--rf-text)]"
                : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
            } ${!thumbStyle && active ? "bg-[var(--rf-pill-thumb)] shadow-sm" : ""}`}
          >
            {opt.dotColor && (
              <span
                className="h-1.5 w-1.5 rounded-full shrink-0"
                style={{ backgroundColor: opt.dotColor }}
                aria-hidden="true"
              />
            )}
            <span>{opt.label}</span>
            {opt.count !== undefined && (
              <span className="font-mono text-[10px] opacity-75 tabular-nums">{opt.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
