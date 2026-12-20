import { api } from "../api/client";
import { localVoice } from "../audio/localSpeech";
import { useVoiceSettings } from "../audio/voiceSettings";
import { useCallback, useEffect, useRef, useState } from "react";
import { useLang, useT } from "../i18n";
import { DidiFigure, SpeakerIcon } from "./icons";

const S = {
  hi: { replay: "फिर से सुनें", label: "AI सहायक · कंप्यूटर आवाज़", name: "सांस दीदी", unavailable: "आवाज़ उपलब्ध नहीं है। कृपया संदेश पढ़ें।" },
  en: { replay: "Hear again", label: "AI helper · computer voice", name: "Saans Didi", unavailable: "Audio is unavailable. Please read the message." },
};

export function useSpeech() {
  const { polly } = useVoiceSettings();
  const { lang } = useLang();
  const [talking, setTalking] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);

  const [failed, setFailed] = useState(false);
  const generation = useRef(0);

  const stop = useCallback(() => {
    generation.current++;
    audio.current?.pause();
    audio.current = null;
    window.speechSynthesis?.cancel();
    setTalking(false);
  }, []);

  const say = useCallback((text: string, audioUrl?: string | null, language: "hi" | "en" = "hi") => {
    stop();
    setFailed(false);
    const current = generation.current;
    const finish = (failed: boolean) => {
      if (generation.current !== current) return;
      setTalking(false);
      setFailed(failed);
    };
    if (!polly) {
      if (!text || !window.speechSynthesis || !window.SpeechSynthesisUtterance) return finish(true);
      const u = new SpeechSynthesisUtterance(text);
      u.lang = language + "-IN";
      u.rate = 0.9;
      // Never send a child's details to a browser-selected cloud voice.
      const voice = localVoice(language);
      if (!voice) return finish(true);
      u.voice = voice;
      u.onend = () => finish(false);
      u.onerror = () => finish(true);
      setTalking(true);
      try { window.speechSynthesis.speak(u); } catch { finish(true); }
      return;
    }
    setTalking(true);
    const play = (url: string) => {
      if (generation.current !== current) return;
      try {
        const a = new Audio(url);
        audio.current = a;
        a.onended = () => finish(false);
        a.onerror = () => finish(true);
        a.play().catch(() => finish(true));
      } catch { finish(true); }
    };
    if (audioUrl) play(audioUrl);
    else void api.polly(text, language).then(({ audioBase64 }) => {
      if (!audioBase64) return finish(true);
      play("data:audio/mpeg;base64," + audioBase64);
    }).catch(() => finish(true));
  }, [polly, stop]);

  useEffect(() => {
    const onHide = () => { if (document.hidden) stop(); };
    document.addEventListener("visibilitychange", onHide);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      stop();
    };
  }, [lang, polly, stop]);
  return { say, stop, talking, failed };
}

/** Side panel with Didi, her current line, and a replay button. Speaks `line` whenever it changes. */
export function Didi({ line, audioUrl, autoSpeak = true }: { line: string; audioUrl?: string | null; autoSpeak?: boolean }) {
  const t = useT(S);
  const { say, talking, failed } = useSpeech();
  const { lang: language } = useLang();
  useEffect(() => {
    if (autoSpeak && line) say(line, audioUrl, language);
  }, [line, audioUrl, autoSpeak, say, language]);
  return (
    <aside aria-label={t.name} className="didi noprint">
      <div className="bubble" role="status" lang={language}>
        {line}
      </div>
      <div style={{ display: "flex", alignItems: "flex-end", gap: 14 }}>
        <DidiFigure talking={talking} />
        <button
          type="button"
          className="btn sec"
          style={{ minWidth: 60, padding: "0 14px", gap: 8, fontSize: 18 }}
          aria-label={t.replay}
          onClick={() => say(line, audioUrl, language)}
        >
          <SpeakerIcon />
          <span>{t.replay}</span>
        </button>
      </div>
      <div style={{ fontSize: 16, fontWeight: 600, color: "#5C4B38" }}>{failed ? t.unavailable : t.label}</div>
    </aside>
  );
}
