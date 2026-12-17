// The four Exam steps (ui/StepCount, StepNumber, StepPicture, StepAsk). Each saves through `save`, which
// calls api.setFinding and refreshes the visit; recorded values show with their source.
import { useEffect, useRef, useState } from "react";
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

/** Fast-breathing cut-off by age, shown as information only (WHO/IMNCI). The backend's rules decide the class. */
function cutoff(ageMonths: number): { n: number; range: { hi: string; en: string } } {
  if (ageMonths < 2) return { n: 60, range: { hi: "2 महीने से छोटे", en: "under 2 months" } };
  if (ageMonths < 12) return { n: 50, range: { hi: "2–11 महीने की उम्र", en: "age 2–11 months" } };
  return { n: 40, range: { hi: "12–59 महीने की उम्र", en: "age 12–59 months" } };
}

// ---------------- count ----------------

const SC = {
  hi: {
    title: "एक मिनट साँस गिनिए",
    instr: "बच्चा शांत हो, छाती खुली हो। जब भी छाती ऊपर उठे, एक बार दबाइए।",
    cutoff: "{name} ({age} महीने) के लिए: {n} या ज़्यादा साँस प्रति मिनट = तेज़ ({range})। यह सिर्फ़ जानकारी है।",
    tapStart: "दबाकर शुरू करें",
    tap: "दबाइए",
    secs: "सेकंड बचे",
    rateRes: "दर्ज की गई साँस की दर",
    perMin: "प्रति मिनट",
    enterMan: "हाथ से डालें",
    mTitle: "साँस की दर",
    demoSkip: "डेमो: 60 सेकंड पूरे करें",
    again: "दोबारा गिनें",
    counted: "गिनती",
    zero: "पहले कम से कम एक साँस गिनिए।",
  },
  en: {
    title: "Count breaths for one minute",
    instr: "Child should be calm, chest uncovered. Tap each time the chest rises.",
    cutoff: "For {name} ({age} months): {n} or more breaths per minute = fast ({range}). For information only.",
    tapStart: "Tap to start",
    tap: "Tap",
    secs: "seconds left",
    rateRes: "Recorded breath rate",
    perMin: "per minute",
    enterMan: "Enter manually",
    mTitle: "Breath rate",
    demoSkip: "Demo: finish the 60 seconds",
    again: "Count again",
    counted: "Count",
    zero: "Count at least one breath first.",
  },
};

export function CountStep({ visit, name, save }: StepProps) {
  const t = useT(SC);
  const { lang } = useLang();
  const [phase, setPhase] = useState<"idle" | "running" | "done">("idle");
  const [count, setCount] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [manual, setManual] = useState(false);
  const countRef = useRef(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const startedAt = useRef(0);
  const saveRef = useRef(save);
  saveRef.current = save;
  const rec = visit.findings.breathRate;
  const co = cutoff(visit.ageMonths);

  useEffect(() => () => void (timer.current && clearInterval(timer.current)), []);

  const finish = () => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    setPhase("done");
    setElapsed(60);
    void saveRef.current("breath_rate", countRef.current, "COUNTED").catch(() => {});
  };

  const tap = () => {
    if (phase === "done") return;
    if (phase === "idle") {
      countRef.current = 1;
      setCount(1);
      setElapsed(0);
      setPhase("running");
      startedAt.current = Date.now();
      timer.current = setInterval(() => {
        const e = (Date.now() - startedAt.current) / 1000;
        if (e >= 60) finish();
        else setElapsed(e);
      }, 250);
    } else {
      countRef.current += 1;
      setCount(countRef.current);
    }
  };

  const reset = () => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    countRef.current = 0;
    setCount(0);
    setElapsed(0);
    setPhase("idle");
  };

  const bg = phase === "done" ? "#5C4B38" : phase === "running" ? "#0F6B6B" : "#B45309";
  const label = phase === "done" ? t.counted : phase === "running" ? t.tap : t.tapStart;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(380px,100%),1fr))", gap: 24, alignItems: "stretch" }}>
      <section className="card" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <h1 style={{ fontSize: 40 }}>{t.title}</h1>
        <p style={{ margin: 0, fontSize: 26, fontWeight: 600 }}>{t.instr}</p>
        <div style={{ padding: "14px 16px", borderRadius: 16, background: "#D6EFEC", color: "#0B4F4F", fontWeight: 600 }}>
          {fmt(t.cutoff, { name, age: visit.ageMonths, n: co.n, range: co.range[lang] })}
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginTop: "auto" }}>
          <button type="button" className="btn sec" onClick={() => setManual(true)}>
            {t.enterMan}
          </button>
          <button type="button" className="btn sec" onClick={reset}>
            {t.again}
          </button>
          {phase === "running" && (
            <button type="button" className="btn sec" style={{ fontSize: 18 }} onClick={finish}>
              {t.demoSkip}
            </button>
          )}
        </div>
      </section>
      <section className="card" style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 14 }}>
        <div style={{ position: "relative", width: 300, height: 300 }}>
          <svg aria-hidden="true" width="300" height="300" viewBox="0 0 300 300" style={{ position: "absolute", top: 0, left: 0 }}>
            <circle cx="150" cy="150" r="136" fill="none" stroke="#EAD9BC" strokeWidth="16" />
            <circle cx="150" cy="150" r="136" fill="none" stroke="#0F6B6B" strokeWidth="16" strokeLinecap="round" strokeDasharray="854.5" strokeDashoffset={(854.5 * (1 - elapsed / 60)).toFixed(1)} transform="rotate(-90 150 150)" />
          </svg>
          <button type="button" onClick={tap} aria-label={t.tap} style={{ position: "absolute", top: 40, left: 40, width: 220, height: 220, borderRadius: "50%", border: 0, background: bg, color: "#fff", cursor: "pointer", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center" }}>
            <span className="hd" style={{ fontSize: 84, lineHeight: 1 }} data-testid="tap-count">
              {count}
            </span>
            <span style={{ fontSize: 22, fontWeight: 700 }}>{label}</span>
          </button>
        </div>
        <div role="status" className="hd" style={{ fontSize: 26, color: "#0B5555" }}>
          {Math.ceil(60 - elapsed)} {t.secs}
        </div>
        {rec && (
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
          allowDevice={false}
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
    low: "कम: 92% या उससे नीचे",
    ranges: "सही सीमा: {min}–{max} {unit}",
    i_weight_kg: "बच्चे को तराज़ू पर रखिए। स्क्रीन पर रुका हुआ नंबर पढ़िए।",
    i_temp_c: "थर्मामीटर बगल में लगाइए। बीप के बाद स्क्रीन का नंबर पढ़िए।",
    i_spo2: "बच्चे की उँगली ऑक्सीमीटर में लगाइए। स्क्रीन पर SpO2 (%) का नंबर पढ़िए।",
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
    low: "Low: at or below 92%",
    ranges: "Valid range: {min}–{max} {unit}",
    i_weight_kg: "Place the child on the scale. Read the steady number on the screen.",
    i_temp_c: "Place the thermometer under the arm. After the beep, read the number on the screen.",
    i_spo2: "Clip the child's finger into the oximeter. Read the SpO2 (%) number on the screen.",
    mT_weight_kg: "Weight reading",
    mT_temp_c: "Temperature reading",
    mT_spo2: "SpO2 reading",
    tab_weight_kg: "Weight",
    tab_temp_c: "Temperature",
    tab_spo2: "SpO2",
  },
};

const NUM_TABS = ["weight_kg", "temp_c", "spo2"] as const;

function DeviceArt({ kind }: { kind: (typeof NUM_TABS)[number] }) {
  const common = { role: "img", width: "100%", viewBox: "0 0 360 200", style: { maxWidth: 420, alignSelf: "center" as const } };
  const arrow = { stroke: "#B45309", strokeWidth: 4, fill: "none", strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  if (kind === "spo2")
    return (
      <svg {...common} aria-label="Pulse oximeter">
        <rect x="40" y="50" width="280" height="110" rx="34" fill="#E4ECF7" stroke="#1E4FA3" strokeWidth="4" />
        <rect x="100" y="66" width="170" height="78" rx="14" fill="#12202E" />
        <text x="132" y="112" fontFamily="Baloo 2,sans-serif" fontSize="40" fontWeight="700" fill="#7CF0B0">--</text>
        <text x="190" y="112" fontSize="18" fill="#C9D6E6">%</text>
        <path d="M40 105h-30" stroke="#1E4FA3" strokeWidth="4" strokeLinecap="round" />
        <path d="M290 105h-14M283 99l-7 6 7 6" {...arrow} />
        <text x="296" y="111" fontSize="20" fontWeight="700" fill="#7A3704" fontFamily="Mukta,sans-serif">SpO2</text>
      </svg>
    );
  if (kind === "temp_c")
    return (
      <svg {...common} aria-label="Digital thermometer">
        <rect x="30" y="70" width="270" height="60" rx="30" fill="#E4ECF7" stroke="#1E4FA3" strokeWidth="4" />
        <rect x="60" y="80" width="110" height="40" rx="10" fill="#12202E" />
        <text x="68" y="111" fontFamily="Baloo 2,sans-serif" fontSize="30" fontWeight="700" fill="#7CF0B0">--</text>
        <text x="140" y="111" fontSize="14" fill="#C9D6E6">°C</text>
        <circle cx="320" cy="100" r="14" fill="#B45309" />
        <path d="M180 100h12M205 100h10" stroke="#1E4FA3" strokeWidth="3" />
        <path d="M115 60v14M108 66l7 8 7-8" {...arrow} />
      </svg>
    );
  return (
    <svg {...common} aria-label="Weighing scale">
      <rect x="50" y="60" width="260" height="110" rx="26" fill="#E4ECF7" stroke="#1E4FA3" strokeWidth="4" />
      <rect x="110" y="76" width="140" height="56" rx="12" fill="#12202E" />
      <text x="124" y="118" fontFamily="Baloo 2,sans-serif" fontSize="40" fontWeight="700" fill="#7CF0B0">--</text>
      <text x="200" y="118" fontSize="18" fill="#C9D6E6">kg</text>
      <path d="M180 40v22M173 54l7 8 7-8" {...arrow} />
      <rect x="80" y="145" width="200" height="12" rx="6" fill="#C9D6E6" />
    </svg>
  );
}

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
          <p style={{ margin: 0, fontSize: 24, fontWeight: 600 }}>{t[`i_${tab}`]}</p>
          <DeviceArt kind={tab} />
          <div className="muted" style={{ fontSize: 18 }}>
            {fmt(t.ranges, { min: spec.min, max: spec.max, unit: spec.unit })}
          </div>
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
              {tab === "spo2" && rec.value <= 92 && (
                <span className="tag" style={{ background: "#FDECEA", color: "#8A1C13" }}>
                  {t.low}
                </span>
              )}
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
    lower: "निचली छाती",
    pullin: "अंदर खिंचती है",
    cap: "तस्वीर: तीर दिखाते हैं कि निचली छाती साँस लेते समय अंदर की ओर खिंच रही है।",
    yes: "हाँ",
    no: "नहीं",
  },
  en: {
    title: "Chest indrawing",
    q: "Look at {name}'s lower chest when the child breathes in. Does it pull in?",
    pick: "Tap your answer",
    chosen: "Chosen",
    lower: "Lower chest",
    pullin: "pulls in",
    cap: "Picture: the arrows show the lower chest pulling inward as the child breathes in.",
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
        <svg role="img" aria-label="Illustration of a child's chest with arrows showing the lower chest pulling in" width="100%" viewBox="0 0 420 360" style={{ maxWidth: 460, alignSelf: "center" }}>
          <circle cx="210" cy="52" r="38" fill="#F0BD94" />
          <path d="M174 46C174 14 246 14 246 46 238 32 182 32 174 46z" fill="#2B1A12" />
          <circle cx="196" cy="54" r="3.5" fill="#2B1A12" />
          <circle cx="224" cy="54" r="3.5" fill="#2B1A12" />
          <path d="M200 70q10 7 20 0" stroke="#8A2D2D" strokeWidth="3" fill="none" strokeLinecap="round" />
          <rect x="192" y="86" width="36" height="24" fill="#E2A67C" />
          <path d="M110 130C110 112 150 104 210 104s100 8 100 26l-10 190H120z" fill="#F0BD94" stroke="#B9835A" strokeWidth="3" />
          <g stroke="#B9835A" strokeWidth="3" fill="none" strokeLinecap="round">
            <path d="M138 160q72 22 144 0M142 188q68 20 136 0M150 216q60 16 120 0" />
            <path d="M210 130v90" />
          </g>
          <path d="M132 250q8-10 78-10t78 10" fill="none" stroke="#B45309" strokeWidth="3" strokeDasharray="8 7" />
          <path d="M128 226C150 242 150 268 160 300M292 226C270 242 270 268 260 300" fill="none" stroke="#7A3704" strokeWidth="5" strokeLinecap="round" />
          <g stroke="#B42318" strokeWidth="7" fill="none" strokeLinecap="round" strokeLinejoin="round">
            <path d="M66 262h46M98 248l14 14-14 14" />
            <path d="M354 262h-46M322 248l-14 14 14 14" />
          </g>
          <text x="210" y="338" textAnchor="middle" fontFamily="Mukta,sans-serif" fontSize="22" fontWeight="700" fill="#2B2118">
            {t.lower}: {t.pullin}
          </text>
        </svg>
        <div className="muted" style={{ fontSize: 18 }}>
          {t.cap}
        </div>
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

export function AskStep({ visit, save, onFocusFact }: StepProps & { onFocusFact: (askHi: string) => void }) {
  const t = useT(SA);
  const { lang } = useLang();
  const { say } = useSpeech();
  const [busy, setBusy] = useState<string | null>(null);
  const groups = askGroups(visit.ageMonths);
  const left = groups.flatMap((g) => g.keys).filter((k) => !findingFor(visit.findings, k)).length;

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
      {groups.map((g) => (
        <section key={g.id} className="card" style={{ display: "flex", flexDirection: "column", gap: 16 }} aria-label={t[`g_${g.id}` as "g_danger"]}>
          <h2 style={{ fontSize: 28 }}>{t[`g_${g.id}` as "g_danger"]}</h2>
          {g.keys.map((k) => {
            const f = FACTS[k];
            const rec = findingFor(visit.findings, k);
            const mother = f.by === "mother";
            const q = mother ? (lang === "hi" ? f.askHi : f.askEn) : factLabel(k, lang);
            return (
              <div
                key={k}
                data-testid={`fact-${k}`}
                data-answered={rec ? "yes" : "no"}
                style={{ display: "flex", flexDirection: "column", gap: 10, padding: 16, borderRadius: 20, background: rec ? "#fff" : "#FFF8EC", border: rec ? "2px solid #F0E0C2" : "3px dashed #D99A2B" }}
              >
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12 }}>
                  {mother && (
                    <button type="button" className="btn tl" aria-label={`${t.hear}: ${q}`} onClick={() => { onFocusFact(f.askHi ?? f.hi); say(f.askHi ?? f.hi); }} style={{ width: 60, padding: 0, flex: "none" }}>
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
                <ExamYesNo size="mid" label={factLabel(k, lang)} value={rec?.value as boolean | undefined} onChange={(v) => answer(k, v)} disabled={busy === k} />
              </div>
            );
          })}
        </section>
      ))}
    </>
  );
}

