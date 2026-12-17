// Hindi first, English as the switch. Each screen keeps its own strings, as the prototype did:
//   const S = { hi: { title: "..." }, en: { title: "..." } };
//   const t = useT(S);  t.title
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Lang = "hi" | "en";
export type Strings<K extends string> = Record<Lang, Record<K, string>>;

const LangContext = createContext<{ lang: Lang; setLang: (l: Lang) => void }>({ lang: "hi", setLang: () => {} });

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLang] = useState<Lang>(() => (localStorage.getItem("saans.lang") === "en" ? "en" : "hi"));
  useEffect(() => {
    localStorage.setItem("saans.lang", lang);
    document.documentElement.lang = lang;
  }, [lang]);
  const value = useMemo(() => ({ lang, setLang }), [lang]);
  return <LangContext.Provider value={value}>{children}</LangContext.Provider>;
}

export function useLang() {
  return useContext(LangContext);
}

export function useT<K extends string>(strings: Strings<K>): Record<K, string> {
  return strings[useLang().lang];
}

/** Fill {name} placeholders: fmt("{n} days", { n: 3 }) */
export function fmt(s: string, vars: Record<string, string | number>): string {
  return s.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? `{${k}}`));
}
