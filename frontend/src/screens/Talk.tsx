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
import { useVoiceSettings } from "../audio/voiceSettings";
import { localRecognition, localReply } from "../audio/localSpeech";
import { currentDrafts, rememberVisit, useReplyDraft } from "../drafts";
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
    continued: "जवाब दर्ज हुआ। अब और बताइए या जाँच शुरू करें।",
    undTitle: "दीदी ने क्या समझा",
    undEmpty: "अभी कुछ नहीं।",
    checking: "जाँच रही हूँ…",
    yes: "हाँ",
    no: "नहीं",
    confirm: "सही है",
    dismiss: "हटाएँ",
    dismissed: "हटाया गया",
    days: "दिन",
    pause: "रोकें",
    resume: "जारी रखें",
    interrupt: "बीच में रोककर बोलें",
    replay: "फिर सुनें",
    noAudio: "आवाज़ उपलब्ध नहीं है। कृपया दीदी का जवाब पढ़कर सुनाएँ।",
    reload: "बातचीत फिर से लोड करें",
    unsent: "जाँच पर जाने से पहले लिखा हुआ जवाब भेजें या मिटाएँ।",
    typeLbl: "माँ ने जो कहा, यहाँ लिखिए",
    send: "भेजें",
    skip: "सीधे जाँच करें",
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
    continued: "Answer saved. Keep talking or end the conversation to start the exam.",
    undTitle: "What Didi understood",
    undEmpty: "Nothing yet.",
    checking: "checking…",
    yes: "Yes",
    no: "No",
    confirm: "Confirm",
    dismiss: "Dismiss",
    dismissed: "Dismissed",
    days: "days",
    pause: "Pause",
    resume: "Resume",
    interrupt: "Interrupt and speak",
    replay: "Replay",
    noAudio: "Voice is unavailable. Please read Didi’s reply aloud.",
    reload: "Reload conversation",
    unsent: "Send or clear the typed reply before going to the exam.",
    typeLbl: "Type what the mother said",
    send: "Send",
    skip: "Continue to exam",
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

export default function Talk(props: TalkProps) {
  const { visitId = "" } = useParams();
  return <Conversation key={visitId} {...props} visitId={visitId} />;
}

function Conversation({ visitId, createVad = createMicVad, createAudio = createReplyAudio }: TalkProps & { visitId: string }) {
  const t = useT(S);
  const { lang } = useLang();
  const navigate = useNavigate();
  const { gnani, polly } = useVoiceSettings();

  const [phase, setPhaseState] = useState<TalkPhase>("idle");
  const [starting, setStarting] = useState(false);
  const [captions, setCaptions] = useState<Caption[]>([]);
  const [understood, setUnderstood] = useState<Understood[]>([]);
  const [talkLang, setTalkLang] = useState<TalkLanguage>(lang);
  const [typed, setTyped, draftReady] = useReplyDraft(visitId);
  const [conflict, setConflict] = useState(false);
  const [sending, setSending] = useState(false);
  const version = useRef<number | undefined>(currentDrafts().drafts[visitId]?.base.version);
  useEffect(() => {
    if (!draftReady || !currentDrafts().store) return;
    const stored = currentDrafts().drafts[visitId];
    if (stored) {
      version.current ??= stored.base.version;
      return;
    }
    // A direct link may be the first time this worker sees this visit on this browser.
    let active = true;
    void api.getVisit(visitId).then(visit => {
      if (!active || currentDrafts().drafts[visitId]) return;
      version.current ??= visit.version;
      return rememberVisit(visit);
    }).catch(() => {});
    return () => { active = false; };
  }, [draftReady, visitId]);
  const micGeneration = useRef(0);
  const editing = useRef(false);
  const [error, setError] = useState<unknown>(null);
  const [deciding, setDeciding] = useState(false);
  const [micDenied, setMicDenied] = useState(false);
  const [voiceFailed, setVoiceFailed] = useState(false);

  const phaseRef = useRef<TalkPhase>("idle");
  const vad = useRef<VoiceDetector | null>(null);
  const audio = useRef<ReplyAudio | null>(null);
  const lastReply = useRef<{ eventId: string; text: string } | null>(null);
  const replayAudio = useRef<(() => ReplyAudio | null) | null>(null);
  const heardEventId = useRef<string | null>(null);
  const interrupted = useRef<{ eventId: string; playedChars: number } | null>(null);
  const langPending = useRef<TalkLanguage | null>(lang);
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

  const afterReply = useCallback((player: ReplyAudio, completed: boolean) => {
    // A rejected play() promise can arrive after the user has already interrupted this player.
    if (!alive.current || audio.current !== player) return;
    player.onended = player.onerror = null;
    if (completed && !document.hidden && phaseRef.current === "speaking") {
      heardEventId.current = lastReply.current?.eventId ?? null;
      interrupted.current = null;
      audio.current = null;
    } else {
      if (!completed) setVoiceFailed(true);
      stopPlayback();
    }
    if (done.current) {
      toExam();
      return;
    }
    if (phaseRef.current === "speaking") setPhase("listening");
  }, [setPhase, stopPlayback, toExam]);

  const playReply = useCallback(() => {
    const player = replayAudio.current?.();
    heardEventId.current = null;
    setVoiceFailed(!player);
    if (!player) return false;
    audio.current = player;
    player.onended = () => afterReply(player, true);
    player.onerror = () => afterReply(player, false);
    setPhase("speaking");
    player.play().catch(() => afterReply(player, false));
    return true;
  }, [afterReply, setPhase]);

  const handleResponse = useCallback(
    (res: TalkResponse, typedText?: string) => {
      if (res.language) setTalkLang(res.language);
      if (typedText) caption("mother", typedText);
      else if (res.transcript) caption("mother", res.transcript);
      if (res.understood) setUnderstood(res.understood);
      if (res.done) done.current = true;

      if (res.error === "speech_unavailable" || (!res.heard && !res.reply && !typedText && !res.done)) {
        caption("didi", t.sorry);
        setPhase(phaseRef.current === "paused" ? "paused" : "listening");
        return;
      }
      const { reply, replyAudioBase64, language } = res;
      lastReply.current = reply;
      replayAudio.current = null;
      setVoiceFailed(false);
      if (reply) {
        caption("didi", reply.text);
        replayAudio.current = () => polly
          ? (replyAudioBase64 ? createAudio(replyAudioBase64) : null)
          : localReply(reply.text, language);
        if (!document.hidden && phaseRef.current !== "paused" && playReply()) return;
      }
      if (phaseRef.current !== "paused") setPhase("listening");
      if (res.done) toExam();
    },
    [polly, caption, createAudio, playReply, setPhase, t.sorry, toExam],
  );

  const doSend = useCallback(
    async (body: TalkRequest, typedText?: string) => {
      if (inFlight.current) return;
      if (body.audioBase64 && !gnani) return;
      body = { ...body, replyAudio: polly };
      inFlight.current = true;
      setSending(true);
      lastBody.current = { ...body };
      setError(null);
      if (phaseRef.current !== "paused") setPhase("thinking");
      try {
        const res = await api.talk(visitId, body);
        if (!alive.current) return;
        // The transcription failure response deliberately has no visit or version.
        if (res.visit) {
          version.current = res.visit.version;
          setConflict(false);
          if (body.language && langPending.current === body.language) langPending.current = null;
          if (typedText) setTyped("");
          await rememberVisit(res.visit).catch(() => {});
          if (!alive.current) return;
        }
        if (body.interrupted && res.visit) interrupted.current = null;
        lastBody.current = null;
        handleResponse(res, typedText);
      } catch (e) {
        if (!alive.current) return;
        if (e instanceof ApiError && e.status === 400 && e.message.includes("intake is over")) {
          if (!typed.trim()) toExam();
          else setError(e);
        } else {
          if (e instanceof ApiError && e.status === 409) {
            lastBody.current = null;
            setConflict(true);
          }
          setError(e);
        }
        setPhase(phaseRef.current === "paused" ? "paused" : "listening");
      } finally {
        inFlight.current = false;
        if (alive.current) setSending(false);
      }
    },
    [gnani, polly, handleResponse, setPhase, setTyped, toExam, typed, visitId],
  );

  const send = useCallback(
    (input: { text?: string; audioBase64?: string }, spoken = false) => {
      if (inFlight.current || conflict) return;
      const body: TalkRequest = { ...input };
      if (version.current !== undefined) body.expectedVersion = version.current;
      if (input.text) body.language = talkLang;
      if (langPending.current) body.language = langPending.current;
      if (interrupted.current) body.interrupted = interrupted.current;
      else if (heardEventId.current && !document.hidden && (input.audioBase64 || spoken)) {
        body.heardEventId = heardEventId.current;
      }
      heardEventId.current = null;
      void doSend(body, input.text);
    },
    [conflict, doSend, talkLang],
  );

  // Ignore callbacks from a previous microphone, an in-flight turn, or a paused screen.
  const speechStart = useRef(() => {});
  const speechEnd = useRef<(input: Float32Array | string) => void>(() => {});
  const canListen = () => !inFlight.current && !conflict && !error && !editing.current && !typed.trim()
    && !done.current && !document.hidden && ["listening", "speaking"].includes(phaseRef.current);
  speechStart.current = () => {
    if (canListen() && phaseRef.current === "speaking") {
      stopPlayback();
      setPhase("listening");
    }
  };
  speechEnd.current = (input) => {
    if (!canListen()) return;
    if (phaseRef.current === "speaking") stopPlayback();
    if (typeof input === "string" && lastReply.current) {
      const normalize = (s: string) => s.toLowerCase().replace(/[\s\p{P}]/gu, "");
      const phrase = normalize(input);
      if (phrase && phrase === normalize(lastReply.current.text)) return;
    }
    if (typeof input === "string") send({ text: input }, true);
    else send({ audioBase64: samplesToWavBase64(input) });
  };

  const openMic = async (language: TalkLanguage) => {
    const generation = ++micGeneration.current;
    const active = () => alive.current && !document.hidden && generation === micGeneration.current
      && phaseRef.current !== "paused";
    const old = vad.current;
    vad.current = null;
    await old?.destroy().catch(() => {});
    if (!active()) return;
    setMicDenied(false);
    const failed = () => {
      if (!active()) return;
      setMicDenied(true);
      void vad.current?.destroy();
      vad.current = null;
    };
    // A delayed final result from speech that started while sending a previous turn
    // must not be attributed to the new read-back.
    let ignoreTurn = false;
    const onSpeechStart = () => {
      ignoreTurn = inFlight.current || phaseRef.current === "idle" || editing.current;
      if (active() && !ignoreTurn) speechStart.current();
    };
    const onSpeechEnd = (input: string | Float32Array) => {
      if (active() && !ignoreTurn) speechEnd.current(input);
      ignoreTurn = false;
    };
    try {
      const detector = gnani
        ? await createVad({ onSpeechStart, onSpeechEnd })
        : await localRecognition(language, { speech: onSpeechStart, transcript: onSpeechEnd, failed });
      if (!detector) return failed();
      if (!active()) { await detector.destroy(); return; }
      vad.current = detector;
      await detector.start();
      if (!active()) {
        if (vad.current === detector) vad.current = null;
        await detector.destroy();
      }
    } catch { failed(); }
  };

  const start = async () => {
    setStarting(true);
    const opening = openMic(talkLang);
    const generation = micGeneration.current;
    await opening;
    if (!alive.current || generation !== micGeneration.current) return;
    setStarting(false);
    if (document.hidden) return;
    setPhase("listening");
    send({});
  };

  const pause = useCallback(() => {
    heardEventId.current = null;
    if (lastBody.current) delete lastBody.current.heardEventId;
    if (phaseRef.current === "idle") {
      ++micGeneration.current;
      setStarting(false);
      void vad.current?.destroy();
      vad.current = null;
      return;
    }
    setPhase("paused");
    stopPlayback();
    void vad.current?.pause();
  }, [setPhase, stopPlayback]);
  const resume = () => {
    if (done.current) return toExam();
    setPhase("listening");
    if (vad.current) void vad.current.start().catch(() => setMicDenied(true));
    else void openMic(talkLang);
  };
  const end = () => {
    stopPlayback();
    toExam();
  };
  const sendTyped = () => {
    const text = typed.trim();
    if (!text || inFlight.current || done.current || conflict) return;
    editing.current = false;
    stopPlayback();
    if (phaseRef.current === "idle") setPhase("paused");
    send({ text });
  };
  const decide = async (item: Understood, confirmed: boolean) => {
    if (inFlight.current || done.current || item.status !== "PENDING") return;
    inFlight.current = true;
    setDeciding(true);
    setError(null);
    lastBody.current = null;
    heardEventId.current = null;
    stopPlayback();
    if (phaseRef.current === "speaking") setPhase("listening");
    try {
      const visit = await api.decideSuggestion(visitId, item.eventId, confirmed ? "CONFIRMED" : "DISMISSED", version.current);
      if (!alive.current) return;
      version.current = visit.version;
      interrupted.current = null;
      await rememberVisit(visit).catch(() => {});
      if (!alive.current) return;
      lastReply.current = null;
      replayAudio.current = null;
      setVoiceFailed(false);
      setCaptions((items) => items.at(-1)?.who === "didi" ? items.slice(0, -1) : items);
      caption("didi", t.continued);
      setUnderstood((items) => items.map((u) =>
        u.eventId === item.eventId ? { ...u, status: confirmed ? "CONFIRMED" : "DENIED" } : u,
      ));
    } catch (e) {
      if (alive.current) {
        if (e instanceof ApiError && e.status === 409) setConflict(true);
        setError(e);
      }
    } finally {
      inFlight.current = false;
      if (alive.current) setDeciding(false);
    }
  };
  const chooseLang = (l: TalkLanguage) => {
    if (l === talkLang || starting || inFlight.current) return;
    if (vad.current && phaseRef.current !== "paused") {
      stopPlayback();
      setPhase("listening");
      void openMic(l);
    } else if (vad.current) {
      ++micGeneration.current;
      void vad.current.destroy();
      vad.current = null;
    }
    heardEventId.current = null;
    replayAudio.current = null;
    setVoiceFailed(false);
    setTalkLang(l);
    langPending.current = l;
  };

  useEffect(() => {
    alive.current = true;
    const onVisibility = () => { if (document.hidden) pause(); };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", pause);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", pause);
      alive.current = false;
      ++micGeneration.current;
      stopPlayback();
      void vad.current?.destroy();
    };
  }, [pause, stopPlayback]);

  const began = phase !== "idle";
  const label = micDenied && phase === "listening" ? t.paused : t[phase];
  const hint = micDenied && phase === "listening" ? t.typeLbl : { idle: t.hintIdle, listening: t.hintListening, thinking: t.hintThinking, speaking: t.hintSpeaking, paused: t.hintPaused }[phase];

  return (
    <Layout voiceBusy={sending || deciding} beforeVoiceChange={() => {
      pause();
      ++micGeneration.current;
      void vad.current?.destroy();
      vad.current = null;
      lastBody.current = null;
      replayAudio.current = null;
      setStarting(false);
      setMicDenied(false);
      setVoiceFailed(false);
      if (!conflict) setError(null);
    }}>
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
      {conflict && (
        <button type="button" className="btn sec" disabled={sending} onClick={() => {
          stopPlayback();
          heardEventId.current = null;
          interrupted.current = null;
          void doSend({ language: talkLang });
        }}>{t.reload}</button>
      )}
      {Boolean(error) && lastBody.current && !conflict && (
        <div>
          <button type="button" className="btn pri" onClick={() => lastBody.current && void doSend(lastBody.current, lastBody.current.text)}>
            {t.retry}
          </button>
        </div>
      )}
      {micDenied && (
        <div className="err" role="alert">
          {t.micDenied}
          <button type="button" className="btn sec" disabled={sending || deciding} onClick={resume}>{t.retry}</button>
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(340px,100%),1fr))", gap: 24, alignItems: "start" }}>
        <section className="card" style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 18 }}>
          <DidiCircle phase={phase} label={label} hint={hint} />
          {voiceFailed && <p role="alert">{t.noAudio}</p>}
          {phase === "listening" && replayAudio.current && !conflict && !error && !done.current && (
            <button type="button" className="btn sec" disabled={sending || deciding}
              onClick={() => { if (!inFlight.current && !document.hidden) playReply(); }}>
              {t.replay}
            </button>
          )}
          {!began ? (
            <>
            <button type="button" className="btn pri" style={{ minHeight: 76, fontSize: 30, padding: "0 48px" }} onClick={start} disabled={starting || !draftReady || !!typed.trim()}>
              {starting ? t.starting : t.start}
            </button>
            <button type="button" className="btn sec" disabled={starting || !draftReady || !!typed.trim()} onClick={end}>{t.skip}</button>
            </>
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
              {phase === "speaking" && !done.current && (
                <button type="button" className="btn sec" onClick={() => {
                  stopPlayback();
                  setPhase("listening");
                  if (!vad.current) void openMic(talkLang);
                }}>{t.interrupt}</button>
              )}
              <button type="button" className="btn tl" disabled={sending || deciding || !draftReady || !!typed.trim()} onClick={end}>
                {t.end}
              </button>
            </div>
          )}
          {typed.trim() && !sending && <div role="note">{t.unsent}</div>}
          {!done.current && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12, width: "100%" }}>
              <label htmlFor="talk-typed" style={{ fontWeight: 700, fontSize: 20, width: "100%" }}>
                {t.typeLbl}
              </label>
              <input
                id="talk-typed"
                type="text"
                value={typed}
                disabled={!draftReady || deciding || sending}
                autoComplete="off"
                spellCheck={false}
                onFocus={() => {
                  // Permission prompts can stay unanswered indefinitely. Typing cancels setup.
                  if (starting) pause();
                  editing.current = true;
                  if (phaseRef.current === "speaking") {
                    stopPlayback();
                    setPhase("listening");
                  }
                }}
                onBlur={() => { editing.current = false; }}
                onChange={(e) => {
                  lastBody.current = null;
                  setTyped(e.target.value);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.nativeEvent.isComposing && typed.trim()) {
                    e.currentTarget.blur();
                    sendTyped();
                  }
                }}
                style={{ flex: "1 1 220px", minHeight: 60, borderRadius: 16, border: "3px solid #D9C39A", padding: "0 16px", font: "600 22px Mukta,sans-serif", color: "#2B2118" }}
              />
              <button type="button" className="btn tl" disabled={!typed.trim() || !draftReady || deciding || sending || starting || conflict} onClick={sendTyped}>
                {t.send}
              </button>
            </div>
          )}
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          <UnderstoodPanel
            items={understood}
            lang={lang}
            t={{ title: t.undTitle, empty: t.undEmpty, checking: t.checking, yes: t.yes, no: t.no,
              days: t.days, confirm: t.confirm, dismiss: t.dismiss, dismissed: t.dismissed }}
            disabled={deciding || sending || conflict || done.current}
            decide={decide}
          />
          <Captions items={captions} title={t.capTitle} empty={t.capEmpty} mother={t.mother} didi={t.didi} />
        </div>
      </div>
    </Layout>
  );
}
