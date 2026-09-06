"use client";

/**
 * Auto, light, dark.
 *
 * Three states rather than a toggle, because "follow the system" is a real
 * choice and not the absence of one: auto removes the attribute and lets the
 * `prefers-color-scheme` block in globals.css decide, while light and dark
 * stamp `data-theme` on the root and win over it.
 *
 * The same key is read by the inline bootstrap in layout.tsx, which applies it
 * before the first paint. This component only writes it and reflects it.
 */

import { useEffect, useState } from "react";

export type Theme = "auto" | "light" | "dark";

export const THEME_KEY = "hidevideo.app.theme";

/** Read the stored preference, treating anything unrecognised as auto. */
export function storedTheme(): Theme {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === "light" || value === "dark" ? value : "auto";
  } catch {
    // Blocked site data. Auto needs no storage to work.
    return "auto";
  }
}

export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "auto") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // The attribute is already set; it just will not survive a reload.
  }
}

const OPTIONS: { value: Theme; label: string; path: string }[] = [
  {
    value: "auto",
    label: "Sistema",
    path: "M208,40H48A24,24,0,0,0,24,64V176a24,24,0,0,0,24,24h72v16H96a8,8,0,0,0,0,16h64a8,8,0,0,0,0-16H136V200h72a24,24,0,0,0,24-24V64A24,24,0,0,0,208,40Zm8,136a8,8,0,0,1-8,8H48a8,8,0,0,1-8-8V64a8,8,0,0,1,8-8H208a8,8,0,0,1,8,8Z",
  },
  {
    value: "light",
    label: "Claro",
    path: "M120,40V16a8,8,0,0,1,16,0V40a8,8,0,0,1-16,0Zm72,88a64,64,0,1,1-64-64A64.07,64.07,0,0,1,192,128Zm-16,0a48,48,0,1,0-48,48A48.05,48.05,0,0,0,176,128ZM58.34,69.66A8,8,0,0,0,69.66,58.34l-16-16A8,8,0,0,0,42.34,53.66Zm0,116.68-16,16a8,8,0,0,0,11.32,11.32l16-16a8,8,0,0,0-11.32-11.32ZM192,72a8,8,0,0,0,5.66-2.34l16-16a8,8,0,0,0-11.32-11.32l-16,16A8,8,0,0,0,192,72Zm5.66,114.34a8,8,0,0,0-11.32,11.32l16,16a8,8,0,0,0,11.32-11.32ZM48,128a8,8,0,0,0-8-8H16a8,8,0,0,0,0,16H40A8,8,0,0,0,48,128Zm80,80a8,8,0,0,0-8,8v24a8,8,0,0,0,16,0V216A8,8,0,0,0,128,208Zm112-88H216a8,8,0,0,0,0,16h24a8,8,0,0,0,0-16Z",
  },
  {
    value: "dark",
    label: "Escuro",
    path: "M233.54,142.23a8,8,0,0,0-8-2,88.08,88.08,0,0,1-109.8-109.8,8,8,0,0,0-10-10,104.84,104.84,0,0,0-52.91,37A104,104,0,0,0,136,224a103.09,103.09,0,0,0,62.52-20.88,104.84,104.84,0,0,0,37-52.91A8,8,0,0,0,233.54,142.23ZM188.9,190.34A88,88,0,0,1,65.66,67.11a89,89,0,0,1,31.4-26A106,106,0,0,0,96,56,104.11,104.11,0,0,0,200,160a106,106,0,0,0,14.92-1.06A89,89,0,0,1,188.9,190.34Z",
  },
];

export function ThemeSwitcher() {
  /*
   * Starts at auto on both sides of hydration, then corrects on mount. The
   * page is exported statically, so the server has no idea what is stored;
   * rendering the stored value directly would be a hydration mismatch.
   */
  const [theme, setTheme] = useState<Theme>("auto");

  useEffect(() => setTheme(storedTheme()), []);

  function choose(next: Theme) {
    applyTheme(next);
    setTheme(next);
  }

  return (
    <div className="hv-theme" role="group" aria-label="Tema">
      {OPTIONS.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={theme === option.value}
          aria-label={`Tema ${option.label.toLowerCase()}`}
          title={option.label}
          onClick={() => choose(option.value)}
        >
          <svg width="16" height="16" viewBox="0 0 256 256" fill="currentColor" aria-hidden="true">
            <path d={option.path} />
          </svg>
        </button>
      ))}
    </div>
  );
}
