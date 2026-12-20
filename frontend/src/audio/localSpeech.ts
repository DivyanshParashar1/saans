// Never let a browser pick an unspecified cloud recognizer for a child's history.
// Only an explicit switch to cloud voice permits sending recordings.
import type { TalkLanguage } from "../api/types";
import type { VoiceDetector } from "./vad";
import type { ReplyAudio } from "./player";

type Recognition = {
  lang: string;
  processLocally: boolean;
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  abort(): void;
  onspeechstart: (() => void) | null;
  onresult: ((e: { resultIndex: number; results: SpeechRecognitionResultList }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
};
type Engine = {
  new (): Recognition;
  available?(options: { langs: string[]; processLocally: true }): Promise<string>;
};

function locale(language: TalkLanguage) {
  return language === "hi" ? "hi-IN" : "en-IN";
}

export async function localRecognition(language: TalkLanguage, handlers: {
  speech: () => void;
  transcript: (text: string) => void;
  failed: () => void;
}): Promise<VoiceDetector | null> {
  const browser = window as Window & { SpeechRecognition?: Engine; webkitSpeechRecognition?: Engine };
  const Recognizer = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
  if (!Recognizer?.available) return null;
  const lang = locale(language);
  try {
    if (await Recognizer.available({ langs: [lang], processLocally: true }) !== "available") return null;
    if (!("processLocally" in new Recognizer())) return null;
  } catch {
    return null;
  }
  const EngineClass = Recognizer;
  let active: Recognition | null = null;
  let restart: number | undefined;
  let enabled = false;
  function listen() {
    if (!enabled || active || document.hidden) return;
    try {
      const mic = new EngineClass();
      active = mic;
      mic.processLocally = true;
      mic.lang = lang;
      mic.continuous = false;
      mic.interimResults = false;
      let delivered = false;
      mic.onspeechstart = () => { if (mic === active) handlers.speech(); };
      mic.onresult = ({ results, resultIndex }) => {
        if (mic !== active || delivered || document.hidden) return;
        const final = Array.from(results).slice(resultIndex).filter(r => r.isFinal)
          .map(r => r[0]?.transcript).join(" ").trim();
        if (!final) return;
        delivered = true;
        handlers.transcript(final);
      };
      mic.onend = () => {
        if (mic !== active) return;
        active = null;
        restart = window.setTimeout(listen, 250);
      };
      mic.onerror = ({ error }) => {
        if (mic !== active || error === "no-speech") return;
        void stop();
        handlers.failed();
      };
      mic.start();
    } catch {
      void stop();
      handlers.failed();
    }
  }
  async function stop() {
    enabled = false;
    window.clearTimeout(restart);
    const mic = active;
    active = null;
    try { mic?.abort(); } catch { /* Already stopped by the browser. */ }
  }
  return { start: async () => { enabled = true; listen(); }, pause: stop, destroy: stop };
}

export function localVoice(language: TalkLanguage): SpeechSynthesisVoice | undefined {
  if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
  const voices = speechSynthesis.getVoices().filter(v => v.localService);
  const tag = (v: SpeechSynthesisVoice) => v.lang.replace("_", "-").toLowerCase();
  return voices.find(v => tag(v) === locale(language).toLowerCase())
    ?? voices.find(v => tag(v).split("-")[0] === language);
}

// Boundary offsets are conservative. No boundary event means no confirmed characters.
export function localReply(text: string, language: TalkLanguage): ReplyAudio | null {
  const voice = localVoice(language);
  if (!voice) return null;
  const synthesis = window.speechSynthesis;
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = locale(language);
  utterance.voice = voice;
  const audio: ReplyAudio = {
    duration: text.length,
    currentTime: 0,
    onended: null,
    onerror: null,
    play: async () => synthesis.speak(utterance),
    pause: () => {
      utterance.onend = utterance.onerror = utterance.onboundary = null;
      synthesis.cancel();
    },
  };
  utterance.onboundary = event => { audio.currentTime = event.charIndex; };
  utterance.onend = () => audio.onended?.();
  utterance.onerror = () => audio.onerror?.();
  return audio;
}
