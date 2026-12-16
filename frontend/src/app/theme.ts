import { useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "articulaite-theme";

function initialTheme(): Theme {
  const saved = localStorage.getItem(KEY);
  const theme: Theme =
    saved === "light" || saved === "dark"
      ? saved
      : window.matchMedia?.("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light";
  // Set before the first paint, so a dark page does not fade in from light (controls have
  // colour transitions) and nothing is ever measured or seen half-way.
  document.documentElement.dataset.theme = theme;
  return theme;
}

export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem(KEY, theme);
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "dark" ? "light" : "dark"))];
}
