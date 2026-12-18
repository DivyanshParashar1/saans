// Talk to Didi (docs/VOICE_MODE.md): one tap on Start, then hands-free. Voice-activity detection ends the
// mother's turn after a pause and sends it to POST /visits/{id}/talk; Didi's reply plays back, and if the
// mother speaks over it the audio stops at once and the server learns how much of it was heard.
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { TalkLanguage, TalkRequest, TalkResponse, Understood } from "../api/types";
import { PATHS } from "../App";
import { createReplyAudio, playedChars, type AudioFactory, type ReplyAudio } from "../audio/player";
import { createMicVad, samplesToWavBase64, type VadFactory, type VoiceDetector } from "../audio/vad";
import { ErrorBox, Layout } from "../components/Layout";
import { useLang, useT } from "../i18n";
import { Captions, DidiCircle, UnderstoodPanel, type Caption, type TalkPhase } from "./parts/TalkParts";

const S = {
  hi: {
    title: "दीदी से बात कीजिए",
    sub: "शुरू दबाइए, फिर आराम से बोलिए। दीदी सुनेगी और जवाब देगी।",
    start: "शुरू करें",
    starting: "शुरू हो रहा है...",
    idle: "तैयार",
    listening: "सुन रही हूँ",
    thinking: "सोच रही हूँ",
    speaking: "बोल रही हूँ",
    paused: "रुका हुआ",
    hintIdle: "शुरू दबाने पर माइक और आवाज़ चालू होंगे।",
    hintListening: "बोलिए। रुकने पर दीदी जवाब देगी।",
    hintThinking: "थोड़ा रुकिए...",
    hintSpeaking: "बीच में बोलकर दीदी को रोक सकते हैं।",
    hintPaused: "माइक बंद है। जारी रखने के लिए दबाइए।",
    capTitle: "बातचीत",
    capEmpty: "बातचीत यहाँ दिखेगी।",
    mother: "माँ",
    didi: "दीदी",
    sorry: "माफ़ कीजिए, सुनाई नहीं दिया। कृपया फिर से बोलिए।",
    undTitle: "दीदी ने क्या समझा",
    undEmpty: "अभी कुछ नहीं।",
    checking: "जाँच रही हूँ…",
    no: "नहीं",
    days: "दिन",
    pause: "रोकें",
    resume: "जारी रखें",
    type: "बोलने की जगह लिखें",
    typeLbl: "माँ ने जो कहा, यहाँ लिखिए",
    send: "भेजें",
    end: "बातचीत खत्म करें",
    retry: "फिर कोशिश करें",
    micDenied: "माइक चालू नहीं हो सका। आप नीचे लिखकर जवाब भेज सकते हैं।",
    langLabel: "बातचीत की भाषा",
  },
  en: {
    title: "Talk to Didi",
    sub: "Press Start, then just speak calmly. Didi listens and answers.",
    start: "Start",
    starting: "Starting...",
    idle: "Ready",
    listening: "Listening",
    thinking: "Thinking",
    speaking: "Speaking",
    paused: "Paused",
    hintIdle: "Start turns on the microphone and sound.",
    hintListening: "Speak. Didi answers when you pause.",
    hintThinking: "One moment...",
    hintSpeaking: "You can speak over Didi to stop her.",
    hintPaused: "Microphone is off. Press Resume to continue.",
    capTitle: "Conversation",
    capEmpty: "The conversation will appear here.",
    mother: "Mother",
    didi: "Didi",
    sorry: "Sorry, I didn't catch that, please say it again",
    undTitle: "What Didi understood",
    undEmpty: "Nothing yet.",
    checking: "checking…",
    no: "No",
    days: "days",
    pause: "Pause",
    resume: "Resume",
    type: "Type instead",
    typeLbl: "Type what the mother said",
    send: "Send",
    end: "End conversation",
    retry: "Try again",
    micDenied: "The microphone could not be started. You can type the answer below.",
    langLabel: "Conversation language",
  },
};

export interface TalkProps {
  createVad?: VadFactory;
  createAudio?: AudioFactory;
}

export default function Talk({ createVad = createMicVad, createAudio = createReplyAudio }: TalkProps) {
  const t = useT(S);
  const { lang } = useLang();
  const navigate = useNavigate();
  const { visitId = "" } = useParams();

  const [phase, setPhaseState] = useState<TalkPhase>("idle");
  const [starting, setStarting] = useState(false);
  const [captions, setCaptions] = useState<Caption[]>([]);
  const [understood, setUnderstood] = useState<Understood[]>([]);
  const [talkLang, setTalkLang] = useState<TalkLanguage>("en");
  const [typing, setTyping] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [micDenied, setMicDenied] = useState(false);

  const phaseRef = useRef<TalkPhase>("idle");
  const vad = useRef<VoiceDetector | null>(null);
  const audio = useRef<ReplyAudio | null>(null);
  const lastReply = useRef<{ eventId: string; text: string } | null>(null);
  const interrupted = useRef<{ eventId: string; playedChars: number } | null>(null);
  const langPending = useRef<TalkLanguage | null>(null);
  const inFlight = useRef(false);
  const done = useRef(false);
  const lastBody = useRef<TalkRequest | null>(null);
  const captionId = useRef(0);
  const alive = useRef(true);

  const setPhase = useCallback((p: TalkPhase) => {
    phaseRef.current = p;
    setPhaseState(p);
  }, []);
  const toExam = useCallback(() => navigate(PATHS.exam(visitId)), [navigate, visitId]);
  const caption = useCallback((who: Caption["who"], text: string) => {
    if (text) setCaptions((c) => [...c, { id: ++captionId.current, who, text }]);
  }, []);

  /** Stop Didi's audio now. If she was cut off mid-reply, remember how much was heard. */
  const stopPlayback = useCallback(() => {
    const a = audio.current;
    if (!a) return;
    audio.current = null;
    a.onended = a.onerror = null;
    a.pause();
    const r = lastReply.current;
    if (r) interrupted.current = { eventId: r.eventId, playedChars: playedChars(r.text, a.currentTime, a.duration) };
  }, []);

  const afterReply = useCallback(() => {
    audio.current = null;
    if (done.current) {
      toExam();
      return;
    }
    if (phaseRef.current === "speaking") setPhase("listening");
  }, [setPhase, toExam]);

  const handleResponse = useCallback(
    (res: TalkResponse, typedText?: string) => {
      setTalkLang(res.language);
      if (typedText) caption("mother", typedText);
      else if (res.transcript) caption("mother", res.transcript);
      if (res.understood) setUnderstood(res.understood);
      if (res.done) done.current = true;

      if (res.error === "speech_unavailable" || (!res.heard && !res.reply && !typedText && !res.done)) {
        caption("didi", t.sorry);
        setPhase(phaseRef.current === "paused" ? "paused" : "listening");
        return;
      }
      if (res.reply) {
        lastReply.current = res.reply;
        caption("didi", res.reply.text);
      }
      const canPlay = res.replyAudioBase64 && phaseRef.current !== "paused";
      if (canPlay) {
        const a = createAudio(res.replyAudioBase64!);
        audio.current = a;
        a.onended = a.onerror = afterReply;
        setPhase("speaking");
        a.play().catch(afterReply);
        return;
      }
      if (phaseRef.current !== "paused") setPhase("listening");
      if (res.done) toExam();
    },
    [afterReply, caption, createAudio, setPhase, t.sorry, toExam],
  );

  const doSend = useCallback(
    async (body: TalkRequest, typedText?: string) => {
      inFlight.current = true;
      lastBody.current = body;
      setError(null);
      if (phaseRef.current !== "paused") setPhase("thinking");
      try {
        const res = await api.talk(visitId, body);
        if (!alive.current) return;
        if (body.language && langPending.current === body.language) langPending.current = null;
        if (body.interrupted) interrupted.current = null;
        lastBody.current = null;
        handleResponse(res, typedText);
      } catch (e) {
        if (!alive.current) return;
        if (e instanceof ApiError && e.status === 400) toExam();
        else setError(e);
        setPhase(phaseRef.current === "paused" ? "paused" : "listening");
      } finally {
        inFlight.current = false;
      }
    },
    [handleResponse, setPhase, toExam, visitId],
  );

  const send = useCallback(
    (input: { text?: string; audioBase64?: string }) => {
      if (inFlight.current) return;
      const body: TalkRequest = { ...input };
      if (langPending.current) body.language = langPending.current;
      if (interrupted.current) body.interrupted = interrupted.current;
      void doSend(body, input.text);
    },
    [doSend],
  );

  // VAD callbacks always call the latest handlers
  const onSpeechStart = useRef<() => void>(() => {});
  const onSpeechEnd = useRef<(a: Float32Array) => void>(() => {});
  onSpeechStart.current = () => {
    if (phaseRef.current === "speaking" && !done.current) {
      stopPlayback();
      setPhase("listening");
    }
  };
  onSpeechEnd.current = (samples) => {
    const p = phaseRef.current;
    if (inFlight.current || p === "paused" || p === "idle") return;
    if (p === "speaking") {
      if (done.current) return;
      stopPlayback();
    }
    send({ audioBase64: samplesToWavBase64(samples) });
  };

  const start = async () => {
    setStarting(true);
    setMicDenied(false);
    try {
      vad.current = await createVad({ onSpeechStart: () => onSpeechStart.current(), onSpeechEnd: (a) => onSpeechEnd.current(a) });
      await vad.current.start();
    } catch {
      vad.current = null;
      setMicDenied(true);
      setTyping(true);
    }
    setStarting(false);
    setPhase("listening");
    send({});
  };

  const pause = () => {
    stopPlayback();
    void vad.current?.pause();
    setPhase("paused");
  };
  const resume = () => {
    void vad.current?.start();
    setPhase("listening");
  };
  const end = () => {
    stopPlayback();
    toExam();
  };
  const sendTyped = () => {
    const text = typed.trim();
    if (!text || inFlight.current) return;
    stopPlayback();
    setTyped("");
    send({ text });
  };
  const chooseLang = (l: TalkLanguage) => {
    setTalkLang(l);
    langPending.current = l;
  };

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      stopPlayback();
      void vad.current?.destroy();
    };
  }, [stopPlayback]);

  const began = phase !== "idle";
  const label = t[phase];
  const hint = { idle: t.hintIdle, listening: t.hintListening, thinking: t.hintThinking, speaking: t.hintSpeaking, paused: t.hintPaused }[phase];

  return (
    <Layout>
      <div>
        <h1 style={{ fontSize: 44 }}>{t.title}</h1>
        <p style={{ margin: "6px 0 0", color: "#5C4B38" }}>{t.sub}</p>
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
        <div role="group" aria-label={t.langLabel} className="langs">
          <button type="button" className={`lg ${talkLang === "en" ? "on" : ""}`} aria-pressed={talkLang === "en"} lang="en" onClick={() => chooseLang("en")}>
            EN
          </button>
          <button type="button" className={`lg ${talkLang === "hi" ? "on" : ""}`} aria-pressed={talkLang === "hi"} lang="hi" onClick={() => chooseLang("hi")}>
            हिं
          </button>
        </div>
      </div>

      <ErrorBox error={error} />
      {Boolean(error) && lastBody.current && (
        <div>
          <button type="button" className="btn pri" onClick={() => lastBody.current && void doSend(lastBody.current)}>
            {t.retry}
          </button>
        </div>
      )}
      {micDenied && (
        <div className="err" role="alert">
          {t.micDenied}
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(340px,100%),1fr))", gap: 24, alignItems: "start" }}>
        <section className="card" style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 18 }}>
          <DidiCircle phase={phase} label={label} hint={hint} />
          {!began ? (
            <button type="button" className="btn pri" style={{ minHeight: 76, fontSize: 30, padding: "0 48px" }} onClick={start} disabled={starting}>
              {starting ? t.starting : t.start}
            </button>
          ) : (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12, justifyContent: "center" }}>
              {phase === "paused" ? (
                <button type="button" className="btn pri" onClick={resume}>
                  {t.resume}
                </button>
              ) : (
                <button type="button" className="btn sec" onClick={pause}>
                  {t.pause}
                </button>
              )}
              <button type="button" className="btn sec" aria-pressed={typing} onClick={() => setTyping((v) => !v)}>
                {t.type}
              </button>
              <button type="button" className="btn tl" onClick={end}>
                {t.end}
              </button>
            </div>
          )}
          {began && typing && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12, width: "100%" }}>
              <label htmlFor="talk-typed" style={{ fontWeight: 700, fontSize: 20, width: "100%" }}>
                {t.typeLbl}
              </label>
              <input
                id="talk-typed"
                type="text"
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && sendTyped()}
                style={{ flex: "1 1 220px", minHeight: 60, borderRadius: 16, border: "3px solid #D9C39A", padding: "0 16px", font: "600 22px Mukta,sans-serif", color: "#2B2118" }}
              />
              <button type="button" className="btn tl" disabled={!typed.trim()} onClick={sendTyped}>
                {t.send}
              </button>
            </div>
          )}
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          <Captions items={captions} title={t.capTitle} empty={t.capEmpty} mother={t.mother} didi={t.didi} />
          <UnderstoodPanel items={understood} lang={lang} t={{ title: t.undTitle, empty: t.undEmpty, checking: t.checking, no: t.no, days: t.days }} />
        </div>
      </div>
    </Layout>
  );
}
