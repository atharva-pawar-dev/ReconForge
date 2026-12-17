import { useCallback, useEffect, useState } from "react";

export type ThemeMode = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";
export type LightFinish = "ceramic" | "botanical";

const THEME_STORAGE_KEY = "reconforge_theme_mode";
const LEGACY_THEME_KEY = "reconforge_theme";
const FINISH_STORAGE_KEY = "reconforge_light_finish";

export function readStoredThemeMode(): ThemeMode {
  if (typeof window === "undefined") return "light";
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (raw === "light" || raw === "dark" || raw === "system") return raw;
    const legacy = window.localStorage.getItem(LEGACY_THEME_KEY);
    if (legacy === "light" || legacy === "dark") return legacy;
  } catch {
    // Ignore storage access errors in restricted frames
  }
  return "light";
}

export function readStoredLightFinish(): LightFinish {
  if (typeof window === "undefined") return "ceramic";
  try {
    const raw = window.localStorage.getItem(FINISH_STORAGE_KEY);
    if (raw === "botanical" || raw === "ceramic") return raw;
  } catch {
    // Ignore storage access errors
  }
  return "ceramic";
}

export function resolveTheme(mode: ThemeMode): ResolvedTheme {
  if (mode === "light" || mode === "dark") return mode;
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  return "light";
}

export function applyThemeToDom(mode: ThemeMode, lightFinish: LightFinish = readStoredLightFinish()): ResolvedTheme {
  const resolved = resolveTheme(mode);
  if (typeof document !== "undefined") {
    const root = document.documentElement;
    if (resolved === "dark") {
      root.classList.add("dark");
      root.dataset.finish = "noir";
    } else {
      root.classList.remove("dark");
      root.dataset.finish = lightFinish;
    }
    root.dataset.themeMode = mode;
    root.dataset.resolvedTheme = resolved;
    root.style.colorScheme = resolved;
  }
  return resolved;
}

export function useTheme() {
  const [themeMode, setThemeModeState] = useState<ThemeMode>(() => readStoredThemeMode());
  const [lightFinish, setLightFinishState] = useState<LightFinish>(() => readStoredLightFinish());
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>(() =>
    applyThemeToDom(readStoredThemeMode(), readStoredLightFinish())
  );

  const setThemeMode = useCallback(
    (next: ThemeMode) => {
      setThemeModeState(next);
      try {
        window.localStorage.setItem(THEME_STORAGE_KEY, next);
        window.localStorage.removeItem(LEGACY_THEME_KEY);
      } catch {
        // Ignore storage write errors
      }
      setResolvedTheme(applyThemeToDom(next, lightFinish));
    },
    [lightFinish]
  );

  const setLightFinish = useCallback(
    (next: LightFinish) => {
      setLightFinishState(next);
      try {
        window.localStorage.setItem(FINISH_STORAGE_KEY, next);
      } catch {
        // Ignore storage write errors
      }
      setResolvedTheme(applyThemeToDom(themeMode, next));
    },
    [themeMode]
  );

  useEffect(() => {
    setResolvedTheme(applyThemeToDom(themeMode, lightFinish));
    if (themeMode !== "system" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const listener = () => setResolvedTheme(applyThemeToDom("system", lightFinish));
    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", listener);
      return () => mq.removeEventListener("change", listener);
    }
    return undefined;
  }, [themeMode, lightFinish]);

  return { themeMode, resolvedTheme, lightFinish, setThemeMode, setLightFinish };
}
