import { useSyncExternalStore } from "react";

// Retain the existing preference for browsers that opted into both providers.
const key = "saans.voice";
const listeners = new Set<() => void>();
type Choice = "native" | "gnani" | "polly" | "gnani-polly";
let sessionChoice: Choice | undefined;

function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

function choice(): Choice {
  if (sessionChoice !== undefined) return sessionChoice;
  try {
    const saved = localStorage.getItem(key);
    if (saved === "gnani" || saved === "polly" || saved === "gnani-polly") return saved;
  } catch { /* Storage can be disabled in a private window. */ }
  return "native";
}

export function setVoiceProvider(provider: "gnani" | "polly", enabled: boolean) {
  const current = choice();
  const gnani = provider === "gnani" ? enabled : current.includes("gnani");
  const polly = provider === "polly" ? enabled : current.includes("polly");
  const next = gnani ? (polly ? "gnani-polly" : "gnani") : polly ? "polly" : "native";
  try {
    localStorage.setItem(key, next);
    sessionChoice = undefined;
  } catch { sessionChoice = next; }
  for (const notify of listeners) notify();
}

export function useVoiceSettings() {
  const setting = useSyncExternalStore(subscribe, choice);
  return { gnani: setting.includes("gnani"), polly: setting.includes("polly") };
}
