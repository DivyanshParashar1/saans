// Saans Didi: the AI helper who speaks to the mother. Plays the backend's Polly audio when there is a
// link (questionAudioUrl); otherwise the browser's own Hindi voice (local dev has no S3).
import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "../i18n";
import { DidiFigure, SpeakerIcon } from "./icons";

const S = {
  hi: { replay: "फिर से सुनें", label: "AI सहायक · कंप्यूटर आवाज़", name: "सांस दीदी" },
  en: { replay: "Hear again", label: "AI helper · computer voice", name: "Saans Didi" },
};

export function useSpeech() {
  const [talking, setTalking] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);

  const stop = useCallback(() => {
    audio.current?.pause();
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    setTalking(false);
  }, []);

  const say = useCallback(
    (text: string, audioUrl?: string | null) => {
      stop();
      if (!text && !audioUrl) return;
      if (audioUrl) {
        const a = new Audio(audioUrl);
        audio.current = a;
        a.onplay = () => setTalking(true);
        a.onended = a.onerror = a.onpause = () => setTalking(false);
        a.play().catch(() => setTalking(false));
        return;
      }
      if (!("speechSynthesis" in window)) return;
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "hi-IN";
      u.rate = 0.9;
      const hindi = window.speechSynthesis.getVoices().find((v) => v.lang.startsWith("hi"));
      if (hindi) u.voice = hindi;
      u.onstart = () => setTalking(true);
      u.onend = u.onerror = () => setTalking(false);
      window.speechSynthesis.speak(u);
    },
    [stop],
  );

  useEffect(() => stop, [stop]);
  return { say, stop, talking };
}

/** Side panel with Didi, her current line, and a replay button. Speaks `line` whenever it changes. */
export function Didi({ line, audioUrl, autoSpeak = true }: { line: string; audioUrl?: string | null; autoSpeak?: boolean }) {
  const t = useT(S);
  const { say, talking } = useSpeech();
  useEffect(() => {
    if (autoSpeak && line) say(line, audioUrl);
  }, [line, audioUrl, autoSpeak, say]);
  return (
    <aside aria-label={t.name} className="didi noprint">
      <div className="bubble" role="status" lang="hi">
        {line}
      </div>
      <div style={{ display: "flex", alignItems: "flex-end", gap: 14 }}>
        <DidiFigure talking={talking} />
        <button
          type="button"
          className="btn sec"
          style={{ minWidth: 60, padding: "0 14px", gap: 8, fontSize: 18 }}
          aria-label={t.replay}
          onClick={() => say(line, audioUrl)}
        >
          <SpeakerIcon />
          <span>{t.replay}</span>
        </button>
      </div>
      <div style={{ fontSize: 16, fontWeight: 600, color: "#5C4B38" }}>{t.label}</div>
    </aside>
  );
}
