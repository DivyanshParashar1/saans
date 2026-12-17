// Yellow suggestion chips (Speak.dc.html). They are only suggestions: the worker confirms or dismisses each.
import type { Suggestion } from "../../api/types";
import { fmt, useLang, useT } from "../../i18n";
import { factLabel } from "../../labels";
import { CheckIcon, CrossIcon } from "./SignInKeypad";

const S = {
  hi: {
    title: "सुझाव (जाँचने के लिए)",
    note: "ये सिर्फ़ सुझाव हैं। ये कोई निर्णय नहीं लेते।",
    confirm: "सही है",
    dismiss: "हटाएँ",
    confirmed: "पुष्ट किया",
    dismissed: "हटाया गया",
    yes: "हाँ",
    no: "नहीं",
    days: "{n} दिन",
    said: "माँ ने कहा",
  },
  en: {
    title: "Suggestions (to check)",
    note: "These are only suggestions. They never decide anything.",
    confirm: "Confirm",
    dismiss: "Dismiss",
    confirmed: "Confirmed",
    dismissed: "Dismissed",
    yes: "yes",
    no: "no",
    days: "{n} days",
    said: "Mother said",
  },
};

export function SpeakChips({ chips, pending, onDecide }: { chips: Suggestion[]; pending: string | null; onDecide: (s: Suggestion, d: "CONFIRMED" | "DISMISSED") => void }) {
  const t = useT(S);
  const { lang } = useLang();
  if (chips.length === 0) return null;
  const valueText = (s: Suggestion) =>
    typeof s.value === "boolean" ? (s.value ? t.yes : t.no) : s.label === "cough_days" ? fmt(t.days, { n: s.value }) : String(s.value);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <h2 style={{ fontSize: 26 }}>{t.title}</h2>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 10 }}>
        {chips.map((c) => {
          const open = c.status === "SUGGESTED";
          return (
            <li key={c.eventId} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12, padding: "12px 16px", borderRadius: 18, background: "#FFF0B8", border: "2px solid #C9A227", opacity: c.status === "DISMISSED" ? 0.55 : 1 }}>
              <span style={{ flex: "1 1 220px", fontSize: 21, fontWeight: 700, color: "#2B2118" }}>
                {factLabel(c.label, lang)}: {valueText(c)}
                {c.quote && (
                  <span style={{ display: "block", fontSize: 18, fontWeight: 600, color: "#5C4B38" }}>
                    {t.said}: &ldquo;{c.quote}&rdquo;
                  </span>
                )}
              </span>
              {open ? (
                <>
                  <button type="button" className="btn tl" style={{ minHeight: 56, fontSize: 20 }} disabled={pending === c.eventId} onClick={() => onDecide(c, "CONFIRMED")}>
                    <CheckIcon size={22} />
                    <span>{t.confirm}</span>
                  </button>
                  <button type="button" className="btn sec" style={{ minHeight: 56, fontSize: 20 }} disabled={pending === c.eventId} onClick={() => onDecide(c, "DISMISSED")}>
                    <CrossIcon />
                    <span>{t.dismiss}</span>
                  </button>
                </>
              ) : (
                <span className="tag tg" style={{ fontSize: 18 }}>
                  {c.status === "CONFIRMED" ? t.confirmed : t.dismissed}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <div style={{ fontSize: 18, color: "#5C4B38" }}>{t.note}</div>
    </div>
  );
}
