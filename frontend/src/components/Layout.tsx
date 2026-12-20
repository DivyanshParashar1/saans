// Shared frame of every screen: top bar (brand, demo tag, worker, language), content, safety banner.
import { useState, type ReactNode } from "react";
import { setVoiceProvider, useVoiceSettings } from "../audio/voiceSettings";
import { DraftStatus } from "./DraftStatus";
import { useDrafts } from "../drafts";
import { finished, pending } from "../visitSync";
import { Link, useLocation, useParams } from "react-router-dom";
import { useAuth } from "../auth";
import { useLang, useT } from "../i18n";
import { LogoIcon, PersonIcon } from "./icons";

const S = {
  hi: {
    brand: "साँस",
    demo: "डेमो डेटा",
    langLabel: "भाषा",
    banner: "सिर्फ़ निर्णय में सहायता। अंतिम निर्णय स्वास्थ्यकर्मी या डॉक्टर का।",
    signOut: "बाहर निकलें",
  },
  en: {
    brand: "Saans",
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

export function Layout({ children, aside, wide, beforeVoiceChange, voiceBusy }: {
  children: ReactNode; aside?: ReactNode; wide?: boolean; beforeVoiceChange?: () => void; voiceBusy?: boolean;
}) {
  const [settings, showSettings] = useState(false);
  const { gnani, polly } = useVoiceSettings();
  const t = useT(S);
  const { lang, setLang } = useLang();
  const { me, signOut } = useAuth();
  const { visitId = "" } = useParams();
  const {drafts,broken} = useDrafts();
  const draft = drafts[visitId];
  const result = useLocation().pathname.endsWith("/result");
  const blocked = !result && (broken.includes(visitId) || (draft && finished(draft.base) && pending(draft)));
  return (
    <div className="page">
      <header className="topbar noprint">
        <Link to={me ? (["MO","DOCTOR"].includes(me.worker.role) ? "/board" : "/find") : "/"} className="brand" aria-label={t.brand}>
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
        <button type="button" className={gnani || polly ? "lg on" : "lg"} aria-expanded={settings}
          onClick={() => showSettings(!settings)}>
          <span aria-hidden="true">⚙ </span>{lang === "hi" ? "आवाज़ की सेटिंग" : "Voice settings"}
        </button>
        <div role="group" aria-label={t.langLabel} className="langs">
          <button type="button" className={`lg ${lang === "hi" ? "on" : ""}`} aria-pressed={lang === "hi"} lang="hi" onClick={() => setLang("hi")}>
            हिन्दी
          </button>
          <button type="button" className={`lg ${lang === "en" ? "on" : ""}`} aria-pressed={lang === "en"} lang="en" onClick={() => setLang("en")}>
            English
          </button>
        </div>
        {settings && (
          <section className="voice-settings" aria-label={lang === "hi" ? "आवाज़ की सेटिंग" : "Voice settings"}>
            {(["gnani", "polly"] as const).map(provider => {
              const input = provider === "gnani";
              const enabled = input ? gnani : polly;
              const name = input ? "Gnani" : "Amazon Polly";
              const title = input
                ? lang === "hi" ? "बोली पहचानें" : "Speech recognition"
                : lang === "hi" ? "पढ़कर सुनाएँ" : "Voice playback";
              return (
                <label key={provider}>
                  <input role="switch" type="checkbox" checked={enabled} disabled={voiceBusy}
                    aria-label={title + " · " + name}
                    onChange={e => { beforeVoiceChange?.(); setVoiceProvider(provider, e.target.checked); }} />
                  <span>
                    {title}
                    <small>{lang === "hi" ? "डिवाइस" : "Native"} / {name}</small>
                  </span>
                  <strong>{enabled ? name : lang === "hi" ? "डिवाइस" : "Native"}</strong>
                </label>
              );
            })}
            <span>{lang === "hi"
              ? "डिवाइस पर सुनना और बोलना डिफ़ॉल्ट है। अनुमति लेकर ही क्लाउड चुनें। Gnani को रिकॉर्डिंग और Amazon Polly को पढ़ने का पाठ भेजा जाता है। दोनों सेटिंग इस ब्राउज़र में सेव रहती हैं।"
              : "Both default to your device. With permission, turn on Gnani to send recordings for recognition or Amazon Polly to send text for playback. This browser remembers each choice."}</span>
          </section>
        )}
      </header>
      <main className="content" style={wide ? { maxWidth: "none" } : undefined}>
        <div className="col">{me && !["MO","DOCTOR"].includes(me.worker.role) && <DraftStatus />}{!blocked && children}</div>
        {!blocked && aside}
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
