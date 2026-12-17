// Shared frame of every screen: top bar (brand, demo tag, worker, language), content, safety banner.
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { useLang, useT } from "../i18n";
import { LogoIcon, PersonIcon } from "./icons";

const S = {
  hi: {
    brand: "साँस चेक",
    demo: "डेमो डेटा",
    langLabel: "भाषा",
    banner: "सिर्फ़ निर्णय में सहायता। अंतिम निर्णय स्वास्थ्यकर्मी या डॉक्टर का।",
    signOut: "बाहर निकलें",
  },
  en: {
    brand: "Saans Check",
    demo: "Demo data",
    langLabel: "Language",
    banner: "Decision support only. Final decision by the health worker or doctor.",
    signOut: "Sign out",
  },
};

export function workerName(lang: "hi" | "en", w?: { name: string; nameHi?: string; title?: string; role: string }) {
  if (!w) return "";
  const title = { SISTER: lang === "hi" ? "सिस्टर" : "Sister", DR: lang === "hi" ? "डॉ." : "Dr" }[w.title ?? ""] ?? "";
  const name = lang === "hi" ? (w.nameHi ?? w.name) : w.name;
  return `${title ? title + " " : ""}${name} · ${w.role}`;
}

export function Layout({ children, aside, wide }: { children: ReactNode; aside?: ReactNode; wide?: boolean }) {
  const t = useT(S);
  const { lang, setLang } = useLang();
  const { me, signOut } = useAuth();
  return (
    <div className="page">
      <header className="topbar noprint">
        <Link to={me ? (me.worker.role === "MO" ? "/board" : "/find") : "/"} className="brand" aria-label={t.brand}>
          <LogoIcon />
          <span className="hd" style={{ fontSize: 30 }}>
            {t.brand}
          </span>
        </Link>
        <span className="tag">{t.demo}</span>
        <span style={{ flex: 1 }} />
        {me && (
          <span className="worker">
            <PersonIcon />
            <span>{workerName(lang, me.worker)}</span>
            <button type="button" className="lg" onClick={signOut} style={{ fontSize: 16, minHeight: 40 }}>
              {t.signOut}
            </button>
          </span>
        )}
        <div role="group" aria-label={t.langLabel} className="langs">
          <button type="button" className={`lg ${lang === "hi" ? "on" : ""}`} aria-pressed={lang === "hi"} lang="hi" onClick={() => setLang("hi")}>
            हिन्दी
          </button>
          <button type="button" className={`lg ${lang === "en" ? "on" : ""}`} aria-pressed={lang === "en"} lang="en" onClick={() => setLang("en")}>
            English
          </button>
        </div>
      </header>
      <main className="content" style={wide ? { maxWidth: "none" } : undefined}>
        <div className="col">{children}</div>
        {aside}
      </main>
      <div className="safety noprint" role="note">
        {t.banner}
      </div>
    </div>
  );
}

/** Red box for an error message; renders nothing without one. */
export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <div className="err" role="alert">
      {msg}
    </div>
  );
}
