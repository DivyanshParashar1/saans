// Pieces shared by the Exam steps and the Review screen: yes/no buttons, source tag, keypad,
// the "take a reading" dialog (mock device or keypad), and the numeric facts' rules.
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { FindingSource } from "../../api/types";
import { useT } from "../../i18n";
import { FACTS } from "../../labels";

// ---------- which facts exist, and their ranges ----------

export interface NumericSpec {
  /** digits after the implied decimal point on the keypad ("76" -> 7.6) */
  dec: number;
  /** most digits the keypad accepts */
  digits: number;
  min: number;
  max: number;
  unit: string;
  /** a plausible value for the mock device; no mock when absent */
  mock?: () => number;
}

const rnd = (lo: number, hi: number, dec: number) => Number((lo + Math.random() * (hi - lo)).toFixed(dec));

export const NUMERIC: Record<string, NumericSpec> = {
  weight_kg: { dec: 1, digits: 3, min: 1, max: 40, unit: "kg", mock: () => rnd(5, 12, 1) },
  temp_c: { dec: 1, digits: 3, min: 30, max: 43, unit: "°C", mock: () => rnd(36.4, 38.8, 1) },
  spo2: { dec: 0, digits: 3, min: 50, max: 100, unit: "%", mock: () => rnd(90, 99, 0) },
  breath_rate: { dec: 0, digits: 3, min: 5, max: 150, unit: "/min" },
  cough_days: { dec: 0, digits: 3, min: 0, max: 365, unit: "" },
};

export interface FactGroup {
  id: "measure" | "cough" | "chest" | "danger" | "red" | "infant";
  keys: string[];
}

/** Every fact the exam must record, grouped. Infant signs only under 2 months. */
export function factGroups(ageMonths: number): FactGroup[] {
  const pick = (prefix: string) => Object.keys(FACTS).filter((k) => k.startsWith(prefix));
  const groups: FactGroup[] = [
    { id: "measure", keys: ["weight_kg", "temp_c", "spo2", "breath_rate"] },
    { id: "cough", keys: ["cough_days"] },
    { id: "chest", keys: ["chest_indrawing"] },
    { id: "danger", keys: pick("danger_signs.") },
    { id: "red", keys: pick("red_flags.") },
  ];
  if (ageMonths < 2) groups.push({ id: "infant", keys: pick("infant_signs.") });
  return groups;
}

export function sourceFor(label: string): FindingSource {
  return FACTS[label]?.by === "mother" ? "CAREGIVER_ANSWER" : "WORKER_OBSERVED";
}

// ---------- strings ----------

const S = {
  hi: {
    yes: "हाँ",
    no: "नहीं",
    unanswered: "जवाब बाकी",
    close: "बंद करें",
    clear: "सब मिटाएँ",
    del: "एक मिटाएँ",
    readDev: "डिवाइस से पढ़ें",
    enterMan: "हाथ से डालें",
    connecting: "डिवाइस से जुड़ रहा है...",
    reading: "पढ़ रहा है... स्थिर रखें",
    mockDev: "नकली डिवाइस (डेमो)",
    useValue: "यह मान इस्तेमाल करें",
    tapNums: "नीचे के नंबर दबाइए",
    range: "{min} से {max} के बीच का मान डालिए",
    saving: "सहेज रहे हैं...",
    src_COUNTED: "गिनती (टाइमर)",
    src_DEVICE: "डिवाइस",
    src_MANUAL: "हाथ से डाला",
    src_WORKER_OBSERVED: "स्वास्थ्यकर्मी ने देखा",
    src_CAREGIVER_ANSWER: "माँ ने बताया",
    src_AGENT_SUGGESTED_CONFIRMED: "बातचीत से, पुष्ट",
  },
  en: {
    yes: "Yes",
    no: "No",
    unanswered: "Not answered",
    close: "Close",
    clear: "Clear all",
    del: "Delete one",
    readDev: "Read from device",
    enterMan: "Enter manually",
    connecting: "Connecting to device...",
    reading: "Reading... hold still",
    mockDev: "mock device (demo)",
    useValue: "Use this value",
    tapNums: "Tap the numbers below",
    range: "Enter a value between {min} and {max}",
    saving: "Saving...",
    src_COUNTED: "Counted (timer)",
    src_DEVICE: "Device",
    src_MANUAL: "Typed in",
    src_WORKER_OBSERVED: "Worker observed",
    src_CAREGIVER_ANSWER: "Mother said",
    src_AGENT_SUGGESTED_CONFIRMED: "From the talk, confirmed",
  },
};

export function useExamCommon() {
  return useT(S);
}

export function fmtValue(v: number, dec: number): string {
  return dec ? v.toFixed(dec) : String(v);
}

// ---------- small components ----------

export function SourceTag({ source }: { source: FindingSource }) {
  const t = useT(S);
  return <span className="tag tg">{t[`src_${source}` as keyof typeof t]}</span>;
}

export function UnansweredTag() {
  const t = useT(S);
  return (
    <span className="tag" style={{ background: "#FFE0A8", color: "#6B3000", fontWeight: 700 }}>
      {t.unanswered}
    </span>
  );
}

const CHECK = <path d="M5 13l4 4L19 7" />;
const CROSS = <path d="M6 6l12 12M18 6L6 18" />;

function Ico({ size, children }: { size: number; children: ReactNode }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
      {children}
    </svg>
  );
}

/** Explicit yes/no. `value` undefined = unanswered: neither button is pressed. */
export function ExamYesNo({
  value,
  onChange,
  size = "mid",
  label,
  disabled,
}: {
  value: boolean | undefined;
  onChange: (v: boolean) => void;
  size?: "big" | "mid" | "small";
  label: string;
  disabled?: boolean;
}) {
  const t = useT(S);
  const dim = { big: [132, 52, 56], mid: [84, 38, 36], small: [60, 24, 26] }[size];
  const btn = (v: boolean, text: string, icon: ReactNode) => {
    const on = value === v;
    return (
      <button
        type="button"
        aria-pressed={on}
        aria-label={`${label}: ${text}`}
        disabled={disabled}
        onClick={() => onChange(v)}
        style={{
          flex: `1 1 ${size === "small" ? 120 : 200}px`,
          minHeight: dim[0],
          borderRadius: size === "big" ? 28 : 20,
          border: "4px solid #0F6B6B",
          background: on ? "#0F6B6B" : "#fff",
          color: on ? "#fff" : "#0B5555",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 12,
          font: `700 ${dim[1]}px/1 'Baloo 2',sans-serif`,
          cursor: disabled ? "wait" : "pointer",
        }}
      >
        <Ico size={dim[2]}>{icon}</Ico>
        <span>{text}</span>
      </button>
    );
  };
  return (
    <div role="group" aria-label={label} style={{ display: "flex", flexWrap: "wrap", gap: size === "big" ? 18 : 12 }}>
      {btn(true, t.yes, CHECK)}
      {btn(false, t.no, CROSS)}
    </div>
  );
}

export function ExamKeypad({ onDigit, onBack, onClear }: { onDigit: (d: string) => void; onBack: () => void; onClear: () => void }) {
  const t = useT(S);
  const keys: { label: string; aria: string; press: () => void }[] = [];
  for (let i = 1; i <= 9; i++) keys.push({ label: String(i), aria: String(i), press: () => onDigit(String(i)) });
  keys.push({ label: "C", aria: t.clear, press: onClear }, { label: "0", aria: "0", press: () => onDigit("0") }, { label: "←", aria: t.del, press: onBack });
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 10, maxWidth: 360 }}>
      {keys.map((k) => (
        <button key={k.aria} type="button" className="key" aria-label={k.aria} onClick={k.press}>
          {k.label}
        </button>
      ))}
    </div>
  );
}

type DevicePhase = "idle" | "connecting" | "reading" | "done";

export const DEVICE_DELAYS = { connect: 1200, read: 1600 };

/**
 * "Take a reading" dialog: a mock device (demo) or the on-screen keypad. Out-of-range values are refused
 * with a message. Calls onSave(value, "DEVICE" | "MANUAL"); throws from onSave are shown and the dialog stays open.
 */
export function ExamReadingDialog({
  title,
  label,
  spec,
  allowDevice = true,
  onSave,
  onClose,
}: {
  title: string;
  label: string;
  spec: NumericSpec;
  allowDevice?: boolean;
  onSave: (value: number, source: "DEVICE" | "MANUAL") => Promise<void>;
  onClose: () => void;
}) {
  const t = useT(S);
  const [phase, setPhase] = useState<DevicePhase>("idle");
  const [devValue, setDevValue] = useState<number | null>(null);
  const [digits, setDigits] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  const hasDevice = allowDevice && !!spec.mock;
  const manual = digits ? Number(digits) / 10 ** spec.dec : null;
  const shown = manual === null ? "—" : fmtValue(manual, spec.dec);

  const startDevice = () => {
    setPhase("connecting");
    timers.current.push(
      setTimeout(() => setPhase("reading"), DEVICE_DELAYS.connect),
      setTimeout(() => {
        setDevValue(spec.mock!());
        setPhase("done");
      }, DEVICE_DELAYS.connect + DEVICE_DELAYS.read),
    );
  };

  const save = async (value: number, source: "DEVICE" | "MANUAL") => {
    if (!(value >= spec.min && value <= spec.max)) {
      setErr(t.range.replace("{min}", String(spec.min)).replace("{max}", String(spec.max)) + (spec.unit ? ` ${spec.unit}` : ""));
      return;
    }
    setErr(null);
    setBusy(true);
    try {
      await onSave(value, source);
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const spin = (c: string) => (
    <svg className="spin" aria-hidden="true" width="40" height="40" viewBox="0 0 40 40" fill="none" stroke={c} strokeWidth="5" strokeLinecap="round">
      <path d="M20 4a16 16 0 0116 16" />
    </svg>
  );

  return (
    <div style={{ position: "fixed", inset: 0, background: "rgba(43,33,24,.62)", display: "flex", alignItems: "center", justifyContent: "center", padding: 20, zIndex: 50 }}>
      <div role="dialog" aria-modal="true" aria-label={title} style={{ background: "#FFF8EC", borderRadius: 28, width: "100%", maxWidth: 1040, maxHeight: "100%", overflow: "auto", padding: "24px 28px", display: "flex", flexDirection: "column", gap: 18 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
          <h2 style={{ fontSize: 32 }}>{title}</h2>
          <button type="button" className="btn sec" onClick={onClose}>
            <Ico size={24}>{CROSS}</Ico>
            <span>{t.close}</span>
          </button>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(400px,100%),1fr))", gap: 20 }}>
          {hasDevice && (
            <section className="card" style={{ display: "flex", flexDirection: "column", gap: 14, alignItems: "flex-start" }}>
              <h3 style={{ fontSize: 28 }}>{t.readDev}</h3>
              {phase === "idle" && (
                <button type="button" className="btn tl" style={{ minHeight: 72, fontSize: 26 }} onClick={startDevice}>
                  {t.readDev}
                </button>
              )}
              {(phase === "connecting" || phase === "reading") && (
                <div role="status" style={{ display: "flex", alignItems: "center", gap: 14, fontSize: 24, fontWeight: 700 }}>
                  {spin(phase === "connecting" ? "#B45309" : "#0F6B6B")}
                  {phase === "connecting" ? t.connecting : t.reading}
                </div>
              )}
              {phase === "done" && devValue !== null && (
                <div style={{ display: "flex", flexDirection: "column", gap: 12, alignItems: "flex-start" }}>
                  <div className="hd" style={{ fontSize: 48, color: "#0B5555" }} data-testid="device-value">
                    {fmtValue(devValue, spec.dec)} {spec.unit}
                  </div>
                  <span className="tag tg">{t.mockDev}</span>
                  <button type="button" className="btn pri" disabled={busy} onClick={() => save(devValue, "DEVICE")}>
                    <Ico size={26}>{CHECK}</Ico>
                    <span>{t.useValue}</span>
                  </button>
                </div>
              )}
            </section>
          )}
          <section className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <h3 style={{ fontSize: 28 }}>{t.enterMan}</h3>
            <div className="muted">{t.tapNums}</div>
            <div style={{ display: "flex", alignItems: "baseline", gap: 10, padding: "8px 16px", border: "3px solid #0F6B6B", borderRadius: 16, background: "#fff" }}>
              <span className="muted" style={{ fontSize: 18, flex: 1 }}>
                {label}
              </span>
              <span className="hd" style={{ fontSize: 48 }} role="status" aria-label={label} data-testid="manual-value">
                {shown}
              </span>
              <span style={{ fontSize: 20 }}>{spec.unit}</span>
            </div>
            <ExamKeypad
              onDigit={(d) => setDigits((s) => (s.length < spec.digits ? s + d : s))}
              onBack={() => setDigits((s) => s.slice(0, -1))}
              onClear={() => setDigits("")}
            />
            <button type="button" className="btn pri" disabled={manual === null || busy} onClick={() => save(manual!, "MANUAL")}>
              <Ico size={26}>{CHECK}</Ico>
              <span>{busy ? t.saving : t.useValue}</span>
            </button>
          </section>
        </div>
        {err && (
          <div className="err" role="alert">
            {err}
          </div>
        )}
      </div>
    </div>
  );
}

/** The visit's recorded number for a fact, as text with unit. */
export function recordedText(label: string, value: number): string {
  const spec = NUMERIC[label];
  return spec ? `${fmtValue(value, spec.dec)} ${spec.unit}`.trim() : String(value);
}
