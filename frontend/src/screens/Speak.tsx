// 4 Speak (ui/Speak.dc.html): Saans Didi asks, the mother answers by voice (or the worker types it),
// the system proposes chips, the worker confirms or dismisses each.
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { IntakeResponse, Suggestion, Turn, Visit } from "../api/types";
import { PATHS } from "../App";
import { startRecording, type Recording } from "../audio/recorder";
import { Didi } from "../components/Didi";
import { ErrorBox, Layout } from "../components/Layout";
import { childName, useVisit } from "../useVisit";
import { useLang, useT } from "../i18n";
import { ArrowLeft, ArrowRight } from "./parts/SignInKeypad";
import { SpeakChips } from "./parts/SpeakChips";
import { SpeakMic, type MicState } from "./parts/SpeakMic";

const S = {
  hi: {
    title: "माँ बताइए, क्या हो रहा है",
    sub: "माइक दबाकर आराम से बोलिए।",
    idle: "माइक दबाइए और बोलिए",
    listening: "सुन रही हूँ... पूरा होने पर फिर दबाइए",
    sending: "समझ रही हूँ...",
    done: "हो गया। दोबारा बोलने के लिए दबाइए",
    micAria: "माइक",
    trTitle: "माँ ने कहा",
    trEmpty: "यहाँ माँ की बात लिखी दिखेगी।",
    typeLbl: "माँ ने जो कहा, यहाँ लिखिए",
    typeBtn: "भेजें",
    typeHint: "आवाज़ काम न करे तो यहाँ लिखकर भेजें।",
    unavailable: "आवाज़ पहचान अभी उपलब्ध नहीं है। कृपया माँ का जवाब लिखिए।",
    micDenied: "माइक की अनुमति नहीं मिली। कृपया माँ का जवाब लिखिए।",
    repeat: "माफ़ कीजिए, सुनाई नहीं दिया। कृपया फिर से बोलिए।",
    back: "पीछे",
    next: "आगे",
    pendingNote: "पहले ऊपर के सुझाव जाँच लीजिए, फिर आगे बढ़िए।",
    loading: "लोड हो रहा है...",
  },
  en: {
    title: "Mother, tell us what is happening",
    sub: "Press the microphone and speak calmly.",
    idle: "Press the mic and speak",
    listening: "Listening... press again when done",
    sending: "Understanding...",
    done: "Done. Press to speak again",
    micAria: "Microphone",
    trTitle: "Mother said",
    trEmpty: "The mother's words will appear here.",
    typeLbl: "Type what the mother said",
    typeBtn: "Send",
    typeHint: "If the voice does not work, type the answer here.",
    unavailable: "Speech recognition is unavailable right now. Please type the mother's answer.",
    micDenied: "Microphone permission was not given. Please type the mother's answer.",
    repeat: "माफ़ कीजिए, सुनाई नहीं दिया। कृपया फिर से बोलिए।",
    back: "Back",
    next: "Next",
    pendingNote: "Check the suggestions above first, then continue.",
    loading: "Loading...",
  },
};

export default function Speak() {
  const t = useT(S);
  const { lang } = useLang();
  const navigate = useNavigate();
  const { visitId, visit, setVisit, child, error: loadError } = useVisit();

  const [question, setQuestion] = useState<{ hi: string; audioUrl: string | null }>({ hi: "", audioUrl: null });
  const [chips, setChips] = useState<Suggestion[]>([]);
  const [transcript, setTranscript] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [ready, setReady] = useState(false);
  const [mic, setMic] = useState<MicState>("idle");
  const [level, setLevel] = useState(0);
  const [typed, setTyped] = useState("");
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState<"unavailable" | "denied" | "repeat" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [deciding, setDeciding] = useState<string | null>(null);
  const rec = useRef<{ stop: () => Recording; cancel: () => void } | null>(null);
  const started = useRef<string | null>(null);
  const typedBox = useRef<HTMLInputElement>(null);

  const toExam = useCallback(() => navigate(PATHS.exam(visitId)), [navigate, visitId]);

  const mergeChips = (incoming: Suggestion[]) =>
    setChips((cur) => {
      const m = new Map(cur.map((c) => [c.eventId, c]));
      for (const s of incoming) m.set(s.eventId, { ...m.get(s.eventId), ...s });
      return [...m.values()];
    });

  const apply = useCallback(
    (r: Partial<IntakeResponse>) => {
      if (r.visit) setVisit(r.visit);
      if (r.questionHi) setQuestion({ hi: r.questionHi, audioUrl: r.questionAudioUrl ?? null });
      if (r.suggestions?.length) mergeChips(r.suggestions);
      if (r.done) setDone(true);
    },
    [setVisit],
  );

  const intakeFailed = useCallback(
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 400) toExam();
      else setError(e);
    },
    [toExam],
  );

  // first load: ask the first question, or restore the conversation so far
  useEffect(() => {
    if (!visit || started.current === visit.visitId) return;
    started.current = visit.visitId;
    if (visit.intake.done) setDone(true);
    (async () => {
      try {
        if (visit.intake.turns === 0) {
          apply(await api.intake(visit.visitId));
        } else {
          const [sug, turns] = await Promise.all([api.events(visit.visitId, "SUGGESTION"), api.events(visit.visitId, "TURN")]);
          mergeChips(sug as Suggestion[]);
          const agent = (turns as Turn[]).filter((x) => x.speaker === "AGENT").at(-1);
          if (agent) setQuestion({ hi: agent.textHi, audioUrl: null });
          if (visit.complaint?.transcript) setTranscript(visit.complaint.transcript);
        }
      } catch (e) {
        intakeFailed(e);
      } finally {
        setReady(true);
      }
    })();
  }, [visit, apply, intakeFailed]);

  useEffect(() => () => rec.current?.cancel(), []);

  const unresolved = chips.filter((c) => c.status === "SUGGESTED").length;
  // when the intake is over, go to the exam as soon as every suggestion has been decided
  useEffect(() => {
    if (ready && done && unresolved === 0 && !sending) toExam();
  }, [ready, done, unresolved, sending, toExam]);

  const send = async (r: Recording) => {
    rec.current = null;
    setMic("sending");
    setSending(true);
    setError(null);
    try {
      const res = await api.intakeAudio(visitId, r.wavBase64);
      if (res.error === "speech_unavailable") {
        setNotice("unavailable");
      } else if (!res.heard || !res.transcript) {
        setNotice("repeat");
        setTranscript("");
      } else {
        setNotice(null);
        setTranscript(res.transcript);
        apply(res);
      }
    } catch (e) {
      intakeFailed(e);
    } finally {
      setMic("idle");
      setSending(false);
    }
  };

  const micTap = async () => {
    if (mic === "recording" && rec.current) {
      send(rec.current.stop());
      return;
    }
    setError(null);
    try {
      setLevel(0);
      rec.current = await startRecording({ onLevel: setLevel, onAutoStop: (r) => void send(r) });
      setMic("recording");
    } catch {
      setNotice("denied");
    }
  };

  const sendTyped = async () => {
    const text = typed.trim();
    if (!text) return;
    setSending(true);
    setError(null);
    try {
      const res = await api.intake(visitId, text);
      setTranscript(text);
      setTyped("");
      setNotice(null);
      apply(res);
    } catch (e) {
      intakeFailed(e);
    } finally {
      setSending(false);
    }
  };

  const decide = async (s: Suggestion, d: "CONFIRMED" | "DISMISSED") => {
    setDeciding(s.eventId);
    setError(null);
    try {
      const v: Visit = await api.decideSuggestion(visitId, s.eventId, d);
      setVisit(v);
      setChips((cur) => cur.map((c) => (c.eventId === s.eventId ? { ...c, status: d } : c)));
    } catch (e) {
      setError(e);
    } finally {
      setDeciding(null);
    }
  };

  const typedProminent = notice === "unavailable" || notice === "denied";
  useEffect(() => {
    if (typedProminent) typedBox.current?.focus();
  }, [typedProminent]);
  const didiLine = notice === "repeat" ? t.repeat : question.hi;
  const micText = mic === "recording" ? t.listening : mic === "sending" ? t.sending : transcript ? t.done : t.idle;

  return (
    <Layout aside={<Didi line={didiLine} audioUrl={notice === "repeat" ? null : question.audioUrl} />}>
      <div>
        <h1 style={{ fontSize: 44 }}>{t.title}</h1>
        <p style={{ margin: "6px 0 0", color: "#5C4B38" }}>
          {childName(child, lang) && <span className="tag tg" style={{ marginRight: 10 }}>{childName(child, lang)}</span>}
          {t.sub}
        </p>
      </div>
      <ErrorBox error={loadError ?? error} />
      {!visit && !loadError && <div role="status">{t.loading}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(340px,100%),1fr))", gap: 24, alignItems: "stretch" }}>
        <SpeakMic state={mic} level={level} onTap={micTap} text={micText} aria={t.micAria} disabled={!visit || (sending && mic !== "recording")} />
        <section style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 130 }}>
            <h2 style={{ fontSize: 26, color: "#0B5555" }}>{t.trTitle}</h2>
            <div lang="hi" style={{ fontSize: 28, fontWeight: 600, lineHeight: 1.5, whiteSpace: "pre-line" }}>
              {transcript || <span className="muted" style={{ fontSize: 22 }}>{t.trEmpty}</span>}
            </div>
          </div>

          {notice && (
            <div className="err" role="alert">
              {notice === "unavailable" ? t.unavailable : notice === "denied" ? t.micDenied : t.repeat}
            </div>
          )}

          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10, border: typedProminent ? "4px solid #B45309" : undefined }}>
            <label htmlFor="speak-typed" style={{ fontWeight: 700, fontSize: 22 }}>
              {t.typeLbl}
            </label>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
              <input
                id="speak-typed"
                type="text"
                lang="hi"
                value={typed}
                ref={typedBox}
                onChange={(e) => setTyped(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && sendTyped()}
                style={{ flex: "1 1 240px", minHeight: 60, borderRadius: 16, border: "3px solid #D9C39A", padding: "0 16px", font: "600 24px Mukta,sans-serif", color: "#2B2118" }}
              />
              <button type="button" className="btn tl" disabled={!typed.trim() || sending || !visit} onClick={sendTyped}>
                {t.typeBtn}
              </button>
            </div>
            <div className="muted" style={{ fontSize: 18 }}>
              {t.typeHint}
            </div>
          </div>

          <SpeakChips chips={chips} pending={deciding} onDecide={decide} />
          {done && unresolved > 0 && (
            <div role="status" style={{ fontWeight: 700, color: "#7A3704" }}>
              {t.pendingNote}
            </div>
          )}
        </section>
      </div>

      <div className="navrow">
        <button type="button" className="btn sec" onClick={() => navigate(PATHS.find)}>
          <ArrowLeft />
          <span>{t.back}</span>
        </button>
        <button type="button" className="btn pri" onClick={toExam} disabled={!visit}>
          <span>{t.next}</span>
          <ArrowRight />
        </button>
      </div>
    </Layout>
  );
}
