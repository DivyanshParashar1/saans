// The four Exam steps (ui/StepCount, StepNumber, StepPicture, StepAsk). Each saves through `save`, which
// calls api.setFinding and refreshes the visit; recorded values show with their source.
import { useEffect, useRef, useState } from "react";
import { ExamVisuals } from "./ExamVisuals";
import { ReviewFactRow } from "./ReviewParts";
import { useConfirmed } from "./useConfirmed";
import type { FindingSource, Visit } from "../../api/types";
import { useSpeech } from "../../components/Didi";
import { SpeakerIcon } from "../../components/icons";
import { fmt, useLang, useT } from "../../i18n";
import { FACTS, factLabel, findingFor } from "../../labels";
import { ExamReadingDialog, ExamYesNo, NUMERIC, SourceTag, UnansweredTag, factGroups, sourceFor, recordedText } from "./ExamParts";

export type Save = (field: string, value: number | boolean, source: FindingSource) => Promise<void>;
export interface StepProps {
  visit: Visit;
  name: string;
  save: Save;
}

const Check = ({ size = 26 }: { size?: number }) => (
  <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
    <path d="M5 13l4 4L19 7" />
  </svg>
);

// ---------------- count ----------------

const SC = {
  hi: {
    title: "एक मिनट साँस गिनिए",
    instr: "बच्चा शांत हो, छाती खुली हो। जब भी छाती ऊपर उठे, एक बार दबाइए।",
    tapStart: "60 सेकंड शुरू करें",
    interrupted: "गिनती बीच में रुक गई। पूरे 60 सेकंड फिर से गिनें।",
    confirm: "गिनती सेव करें",
    cancel: "रद्द करें",
    tap: "दबाइए",
    secs: "सेकंड बचे",
    rateRes: "दर्ज की गई साँस की दर",
    perMin: "प्रति मिनट",
    enterMan: "हाथ से डालें",
    mTitle: "साँस की दर",
    again: "दोबारा गिनें",
    counted: "गिनती",
  },
  en: {
    title: "Count breaths for one minute",
    instr: "Child should be calm, chest uncovered. Tap each time the chest rises.",
    tapStart: "Start 60 seconds",
    interrupted: "Count interrupted. Start a new 60-second count.",
    confirm: "Save count",
    cancel: "Cancel",
    tap: "Tap",
    secs: "seconds left",
    rateRes: "Recorded breath rate",
    perMin: "per minute",
    enterMan: "Enter manually",
    mTitle: "Breath rate",
    again: "Count again",
    counted: "Count",
  },
};

export function CountStep({ visit, save, onActive }: StepProps & { onActive: (active: boolean) => void }) {
  const t = useT(SC);
  const { lang } = useLang();
  const [phase, setPhase] = useState<"idle" | "running" | "done" | "interrupted">("idle");
  const [count, setCount] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [manual, setManual] = useState(false);
  const [saving, setSaving] = useState(false);
  const deadline = useRef(0);
  const rec = visit.findings.breathRate;

  useEffect(() => {
    onActive(phase === "running" || phase === "done");
    return () => onActive(false);
  }, [phase, onActive]);

  const reset = (interrupted = false) => {
    deadline.current = 0;
    setCount(0);
    setElapsed(0);
    setPhase(interrupted ? "interrupted" : "idle");
  };

  useEffect(() => {
    if (phase !== "running") return;
    const interrupt = () => { if (deadline.current) reset(true); };
    const hide = () => { if (document.hidden) interrupt(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", interrupt);
    window.addEventListener("blur", interrupt);
    let wake: WakeLockSentinel | undefined;
    let disposed = false;
    navigator.wakeLock?.request("screen").then((lock) => {
      if (disposed) void lock.release();
      else wake = lock;
    }).catch(() => {});
    const timer = setInterval(() => {
      if (!deadline.current) return;
      if (document.hidden) return interrupt();
      const remaining = deadline.current - performance.now();
      if (remaining <= 0) {
        deadline.current = 0;
        setPhase("done");
        setElapsed(60);
      } else setElapsed(60 - remaining / 1000);
    }, 200);
    return () => {
      disposed = true;
      void wake?.release();
      clearInterval(timer);
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", interrupt);
      window.removeEventListener("blur", interrupt);
    };
  }, [phase]);

  const tap = () => {
    if (phase === "done") return;
    if (phase === "running") {
      if (!document.hidden && performance.now() < deadline.current) setCount((n) => n + 1);
      return;
    }
    deadline.current = performance.now() + 60_000;
    setPhase("running");
  };
  const confirm = async () => {
    setSaving(true);
    try {
      await save("breath_rate", count, "COUNTED");
      reset();
    } catch {
      // Keep the full count available for retry. Exam displays the save error.
    } finally { setSaving(false); }
  };

  const bg = phase === "done" ? "#5C4B38" : phase === "running" ? "#0F6B6B" : "#B45309";
  const label = phase === "done" ? t.counted : phase === "running" ? t.tap : t.tapStart;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(380px,100%),1fr))", gap: 24, alignItems: "stretch" }}>
      <section className="card" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <h1 style={{ fontSize: 40 }}>{t.title}</h1>
        <p style={{ margin: 0, fontSize: 26, fontWeight: 600 }}>{t.instr}</p>
        {phase !== "running" && <ExamVisuals field="breath_rate" />}
        {phase === "interrupted" && <p role="alert">{t.interrupted}</p>}
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginTop: "auto" }}>
          {phase === "running" ? (
            <button type="button" className="btn sec" onClick={() => reset()}>{t.cancel}</button>
          ) : phase === "done" ? <>
            <button type="button" className="btn pri" disabled={saving} onClick={confirm}>{t.confirm} · {count}</button>
            <button type="button" className="btn sec" disabled={saving} onClick={() => reset()}>{t.again}</button>
          </> : <button type="button" className="btn sec" onClick={() => setManual(true)}>{t.enterMan}</button>}
        </div>
      </section>
      <section className="card" style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 14 }}>
        <div style={{ position: "relative", width: "100%", maxWidth: 300, aspectRatio: "1" }}>
          <svg aria-hidden="true" width="100%" height="100%" viewBox="0 0 300 300" style={{ position: "absolute", top: 0, left: 0 }}>
            <circle cx="150" cy="150" r="136" fill="none" stroke="#EAD9BC" strokeWidth="16" />
            <circle cx="150" cy="150" r="136" fill="none" stroke="#0F6B6B" strokeWidth="16" strokeLinecap="round" strokeDasharray="854.5" strokeDashoffset={(854.5 * (1 - elapsed / 60)).toFixed(1)} transform="rotate(-90 150 150)" />
          </svg>
          <button type="button" onClick={tap} aria-label={label} disabled={phase === "done"} style={{ position: "absolute", top: "13%", left: "13%", width: "74%", height: "74%", borderRadius: "50%", border: 0, background: bg, color: "#fff", cursor: "pointer", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center" }}>
            <span className="hd" style={{ fontSize: 84, lineHeight: 1 }} data-testid="tap-count">
              {count}
            </span>
            <span style={{ fontSize: 22, fontWeight: 700 }}>{label}</span>
          </button>
        </div>
        <div role="status" className="hd" style={{ fontSize: 26, color: "#0B5555" }}>
          {Math.ceil(60 - elapsed)} {t.secs}
        </div>
        {rec && phase === "idle" && (
          <div role="status" style={{ display: "flex", alignItems: "center", gap: 14, width: "100%", padding: "14px 18px", borderRadius: 18, background: "#E3F3F1", color: "#0B4F4F", border: "3px solid #0B4F4F" }}>
            <Check size={44} />
            <div>
              <div style={{ fontSize: 18, fontWeight: 600 }}>{t.rateRes}</div>
              <div className="hd" style={{ fontSize: 36 }}>
                {rec.value} <span style={{ fontSize: 20 }}>{t.perMin}</span>
              </div>
              <SourceTag source={rec.source} />
            </div>
          </div>
        )}
      </section>
      {manual && (
        <ExamReadingDialog
          title={t.mTitle}
          label={factLabel("breath_rate", lang)}
          spec={NUMERIC.breath_rate}
          onClose={() => setManual(false)}
          onSave={async (v) => {
            await save("breath_rate", v, "MANUAL");
            reset();
          }}
        />
      )}
    </div>
  );
}

// ---------------- number ----------------

const SN = {
  hi: {
    title: "मशीन का नंबर पढ़िए",
    reading: "आपकी रीडिंग",
    none: "अभी रीडिंग नहीं ली",
    enter: "रीडिंग लें",
    change: "रीडिंग बदलें",
    mT_weight_kg: "वज़न की रीडिंग",
    mT_temp_c: "तापमान की रीडिंग",
    mT_spo2: "SpO2 की रीडिंग",
    tab_weight_kg: "वज़न",
    tab_temp_c: "तापमान",
    tab_spo2: "SpO2",
  },
  en: {
    title: "Read the number from the device",
    reading: "Your reading",
    none: "No reading yet",
    enter: "Take reading",
    change: "Change reading",
    mT_weight_kg: "Weight reading",
    mT_temp_c: "Temperature reading",
    mT_spo2: "SpO2 reading",
    tab_weight_kg: "Weight",
    tab_temp_c: "Temperature",
    tab_spo2: "SpO2",
  },
};

const NUM_TABS = ["weight_kg", "temp_c", "spo2"] as const;

export function NumberStep({ visit, save }: StepProps) {
  const t = useT(SN);
  const { lang } = useLang();
  const [tab, setTab] = useState<(typeof NUM_TABS)[number]>("weight_kg");
  const [open, setOpen] = useState(false);
  const spec = NUMERIC[tab];
  const rec = findingFor(visit.findings, tab) as { value: number; source: FindingSource } | undefined;
  return (
    <>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }} role="group" aria-label={t.title}>
        {NUM_TABS.map((k) => {
          const on = k === tab;
          const done = !!findingFor(visit.findings, k);
          return (
            <button key={k} type="button" aria-pressed={on} onClick={() => setTab(k)} style={{ flex: "1 1 200px", minHeight: 64, borderRadius: 18, border: "3px solid #0F6B6B", background: on ? "#0F6B6B" : "#fff", color: on ? "#fff" : "#0B5555", display: "flex", alignItems: "center", justifyContent: "center", gap: 10, font: "700 22px Mukta,sans-serif", cursor: "pointer" }}>
              {done && <Check size={22} />}
              <span>{t[`tab_${k}`]}</span>
            </button>
          );
        })}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(380px,100%),1fr))", gap: 24, alignItems: "stretch" }}>
        <section className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <h1 style={{ fontSize: 36 }}>{t[`tab_${tab}`]}</h1>
          <ExamVisuals field={tab} />
        </section>
        <section className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <h2 style={{ fontSize: 28, color: "#0B5555" }}>{t.reading}</h2>
          {!rec && <div style={{ fontSize: 24, color: "#5C4B38", minHeight: 120, display: "flex", alignItems: "center" }}>{t.none}</div>}
          {rec && (
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12, padding: "12px 16px", borderRadius: 18, background: "#FFF8EC" }}>
              <span style={{ fontSize: 20, fontWeight: 600, flex: "1 1 160px" }}>{factLabel(tab, lang)}</span>
              <span className="hd" style={{ fontSize: 44 }} data-testid={`value-${tab}`}>
                {recordedText(tab, rec.value)}
              </span>
              <SourceTag source={rec.source} />
            </div>
          )}
          <button type="button" className="btn pri" style={{ marginTop: "auto" }} onClick={() => setOpen(true)}>
            {rec ? t.change : t.enter}
          </button>
        </section>
      </div>
      {open && (
        <ExamReadingDialog
          title={t[`mT_${tab}`]}
          label={factLabel(tab, lang)}
          spec={spec}
          onClose={() => setOpen(false)}
          onSave={(v, src) => save(tab, v, src)}
        />
      )}
    </>
  );
}

// ---------------- picture ----------------

const SP = {
  hi: {
    title: "छाती का धँसना",
    q: "{name} के साँस अंदर लेते समय निचली छाती को देखिए। क्या वह अंदर खिंचती है?",
    pick: "अपना जवाब दबाइए",
    chosen: "चुना गया",
    yes: "हाँ",
    no: "नहीं",
  },
  en: {
    title: "Chest indrawing",
    q: "Look at {name}'s lower chest when the child breathes in. Does it pull in?",
    pick: "Tap your answer",
    chosen: "Chosen",
    yes: "Yes",
    no: "No",
  },
};

export function PictureStep({ visit, name, save }: StepProps) {
  const t = useT(SP);
  const rec = visit.findings.chestIndrawing;
  const [busy, setBusy] = useState(false);
  const answer = async (v: boolean) => {
    if (rec?.value === v) return;
    setBusy(true);
    try {
      await save("chest_indrawing", v, "WORKER_OBSERVED");
    } catch {
      /* shown by the frame */
    } finally {
      setBusy(false);
    }
  };
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(380px,100%),1fr))", gap: 24, alignItems: "stretch" }}>
      <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <h1 style={{ fontSize: 36 }}>{t.title}</h1>
        <ExamVisuals field="chest_indrawing" />
      </section>
      <section className="card" style={{ display: "flex", flexDirection: "column", gap: 20, justifyContent: "center" }}>
        <p style={{ margin: 0, fontSize: 32, fontWeight: 700, fontFamily: "'Baloo 2','Mukta',sans-serif", lineHeight: 1.35 }}>{fmt(t.q, { name })}</p>
        <div className="muted">{t.pick}</div>
        <ExamYesNo size="big" label={t.title} value={rec?.value} onChange={answer} disabled={busy} />
        {rec && (
          <div role="status" className="tag tg" style={{ fontSize: 20, alignSelf: "flex-start" }}>
            <Check size={22} />
            <span>
              {t.chosen}: {rec.value ? t.yes : t.no}
            </span>
            <SourceTag source={rec.source} />
          </div>
        )}
      </section>
    </div>
  );
}

// ---------------- ask ----------------

const SA = {
  hi: {
    title: "माँ से पूछिए और बच्चे को देखिए",
    mom: "माँ का जवाब",
    inst: "माँ का जवाब सुनिए, फिर नीचे उसका जवाब दबाइए।",
    look: "आप खुद देखकर बताइए",
    hear: "सवाल सुनें",
    left: "{n} जवाब बाकी",
    allDone: "सब जवाब दर्ज हैं",
    g_danger: "ख़तरे के चिह्न",
    g_red: "गंभीर चेतावनी के संकेत",
    g_infant: "2 महीने से छोटे बच्चे के चिह्न",
    said: "माँ ने कहा",
    saw: "आपने देखा",
  },
  en: {
    title: "Ask the mother and look at the child",
    mom: "Mother's answer",
    inst: "Listen to the mother's answer, then tap it below.",
    look: "You look and tell",
    hear: "Hear the question",
    left: "{n} still to answer",
    allDone: "All answers recorded",
    g_danger: "Danger signs",
    g_red: "Red flags",
    g_infant: "Signs for a child under 2 months",
    said: "Mother said",
    saw: "You saw",
  },
};

/** Labels asked in the ask step, grouped. */
export function askGroups(ageMonths: number) {
  return factGroups(ageMonths).filter((g) => g.id === "danger" || g.id === "red" || g.id === "infant");
}

export function AskStep({ visit, save, onFocusFact }: StepProps & { onFocusFact: (question: string) => void }) {
  const t = useT(SA);
  const { lang } = useLang();
  const { say } = useSpeech();
  const [busy, setBusy] = useState<string | null>(null);
  const confirmed = useConfirmed(visit);
  const ask = (field: string) => !confirmed.some((s) => s.label === field);
  const groups = askGroups(visit.ageMonths).map((group) => ({...group, keys: group.keys.filter(ask)}));
  const askDays = ask("cough_days");
  const left = [...groups.flatMap((g) => g.keys), "cough_days"].filter((k) => !findingFor(visit.findings, k)).length;

  const answer = async (key: string, v: boolean) => {
    if (findingFor(visit.findings, key)?.value === v) return;
    setBusy(key);
    try {
      await save(key, v, sourceFor(key));
    } catch {
      /* shown by the frame */
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <div className="card" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 16, padding: "20px 28px" }}>
        <div style={{ flex: "1 1 320px" }}>
          <h1 style={{ fontSize: 30, color: "#0B5555" }}>{t.title}</h1>
          <div className="muted">{t.inst}</div>
        </div>
        <span role="status" className="tag" style={left ? { background: "#FFE0A8", color: "#6B3000", fontSize: 20 } : { fontSize: 20 }} data-testid="left-count">
          {left ? fmt(t.left, { n: left }) : t.allDone}
        </span>
      </div>
      {askDays && <>
        <ReviewFactRow label="cough_days" visit={visit} save={save} />
        <ExamVisuals field="cough_days" />
      </>}
      {groups.map((g) => (
        <section key={g.id} className="card" style={{ display: "flex", flexDirection: "column", gap: 16 }} aria-label={t[`g_${g.id}` as "g_danger"]}>
          <h2 style={{ fontSize: 28 }}>{t[`g_${g.id}` as "g_danger"]}</h2>
          {g.keys.map((k) => {
            const f = FACTS[k];
            const rec = findingFor(visit.findings, k);
            const mother = f.by === "mother";
            const q = (mother ? (lang === "hi" ? f.askHi : f.askEn) : null) ?? factLabel(k, lang);
            return (
              <div
                key={k}
                data-testid={`fact-${k}`}
                data-answered={rec ? "yes" : "no"}
                style={{ display: "flex", flexDirection: "column", gap: 10, padding: 16, borderRadius: 20, background: rec ? "#fff" : "#FFF8EC", border: rec ? "2px solid #F0E0C2" : "3px dashed #D99A2B" }}
              >
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12 }}>
                  {mother && (
                    <button type="button" className="btn tl" aria-label={`${t.hear}: ${q}`} onClick={() => { onFocusFact(q); say(q, undefined, lang); }} style={{ width: 60, padding: 0, flex: "none" }}>
                      <SpeakerIcon />
                    </button>
                  )}
                  <div style={{ flex: "1 1 260px" }}>
                    <div className="muted" style={{ fontSize: 17, fontWeight: 600 }}>
                      {mother ? t.mom : t.look}
                    </div>
                    <div lang={lang} style={{ fontSize: 26, fontWeight: 700, fontFamily: "'Baloo 2','Mukta',sans-serif", lineHeight: 1.3 }}>
                      {q}
                    </div>
                    {mother && <div className="muted" style={{ fontSize: 17 }}>{factLabel(k, lang)}</div>}
                  </div>
                  {rec ? <SourceTag source={rec.source} /> : <UnansweredTag />}
                </div>
                <ExamVisuals field={k} />
                <ExamYesNo size="mid" label={factLabel(k, lang)} value={rec?.value as boolean | undefined} onChange={(v) => answer(k, v)} disabled={busy === k} />
              </div>
            );
          })}
        </section>
      ))}
    </>
  );
}

