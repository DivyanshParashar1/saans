// 13 PHC board for the MO (ui/Board.dc.html): today's referrals, mark received, record the MO review.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { MoDiagnosis, MoDisposition, RiskClass, Visit } from "../api/types";
import { ErrorBox, Layout } from "../components/Layout";
import { fmt, useLang, useT } from "../i18n";
import { CLASS_INFO } from "../labels";

const S = {
  hi: {
    title: "आज के केस",
    view: "डॉक्टर का दृश्य · चिकित्सा अधिकारी (PHC)",
    sub: "सब-सेंटरों से आए केस, सबसे ज़रूरी ऊपर।",
    date: "तारीख",
    refresh: "ताज़ा करें",
    loading: "लोड हो रहा है...",
    empty: "इस तारीख को कोई रेफ़र किया केस नहीं।",
    cases: "केस",
    at: "समय",
    from: "कहाँ से",
    recv: "मिल गया — तैयार",
    reviewBtn: "समीक्षा लिखें",
    diagnosis: "निदान",
    disposition: "आगे क्या हुआ",
    note: "टिप्पणी (वैकल्पिक)",
    choose: "चुनिए",
    save: "समीक्षा सेव करें",
    saving: "सेव हो रहा है...",
    cancel: "रद्द करें",
    reviewed: "डॉक्टर की समीक्षा",
    SENT: "भेजा गया",
    RECEIVED: "मिल गया",
    ARRIVED: "पहुँच गया",
    months: "{n} महीने",
    years: "{n} साल",
  },
  en: {
    title: "Today's cases",
    view: "Doctor's view · Medical Officer (PHC)",
    sub: "Cases from the sub-centres, most urgent first.",
    date: "Date",
    refresh: "Refresh",
    loading: "Loading...",
    empty: "No referred cases on this date.",
    cases: "cases",
    at: "Time",
    from: "From",
    recv: "Received — ready",
    reviewBtn: "Write review",
    diagnosis: "Diagnosis",
    disposition: "Disposition",
    note: "Note (optional)",
    choose: "Choose",
    save: "Save review",
    saving: "Saving...",
    cancel: "Cancel",
    reviewed: "Doctor's review",
    SENT: "Sent",
    RECEIVED: "Received",
    ARRIVED: "Arrived",
    months: "{n} months",
    years: "{n} years",
  },
};

const DIAG: Record<MoDiagnosis, { hi: string; en: string }> = {
  PNEUMONIA: { hi: "निमोनिया", en: "Pneumonia" },
  SEVERE_PNEUMONIA: { hi: "गंभीर निमोनिया", en: "Severe pneumonia" },
  BRONCHIOLITIS: { hi: "ब्रोंकियोलाइटिस", en: "Bronchiolitis" },
  ASTHMA_WHEEZE: { hi: "दमा / घरघराहट", en: "Asthma / wheeze" },
  TB_SUSPECTED: { hi: "टीबी का शक", en: "TB suspected" },
  URTI_COLD: { hi: "सर्दी-ज़ुकाम", en: "Cold (URTI)" },
  OTHER: { hi: "अन्य", en: "Other" },
};
const DISP: Record<MoDisposition, { hi: string; en: string }> = {
  ADMITTED: { hi: "भर्ती किया", en: "Admitted" },
  TREATED_SENT_HOME: { hi: "इलाज करके घर भेजा", en: "Treated and sent home" },
  REFERRED_HIGHER: { hi: "बड़े अस्पताल भेजा", en: "Referred higher" },
  LEFT_AGAINST_ADVICE: { hi: "सलाह के बिना चले गए", en: "Left against advice" },
  OTHER: { hi: "अन्य", en: "Other" },
};

const URGENCY: Record<RiskClass, number> = { REFER_URGENT: 0, REFER_NOW: 1, REFER_EVAL: 2, TREAT: 3, HOME_CARE: 4, OUT_OF_SCOPE: 5 };

/** Today in India (the backend's visit days are India calendar days). */
function indiaToday(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}
function clock(iso?: string): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" });
}
const referredAt = (v: Visit) => v.referral?.referredAt ?? v.startedAt;

export function sortBoard(visits: Visit[]): Visit[] {
  return [...visits].sort(
    (a, b) =>
      (URGENCY[a.rules?.riskClass ?? "OUT_OF_SCOPE"] - URGENCY[b.rules?.riskClass ?? "OUT_OF_SCOPE"]) ||
      referredAt(b).localeCompare(referredAt(a)),
  );
}

function BoardReviewForm({ visit, onSaved, onCancel }: { visit: Visit; onSaved: (v: Visit) => void; onCancel: () => void }) {
  const t = useT(S);
  const { lang } = useLang();
  const [diagnosis, setDiagnosis] = useState("");
  const [disposition, setDisposition] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const id = visit.visitId;
  const field = { minHeight: 56, fontSize: 20, borderRadius: 12, border: "2px solid #D9C39A", padding: "0 12px", width: "100%", boxSizing: "border-box" as const, fontFamily: "inherit" };

  const save = async () => {
    setBusy(true);
    setErr(null);
    try {
      const v = await api.moReview(id, { diagnosis: diagnosis as MoDiagnosis, disposition: disposition as MoDisposition, ...(note.trim() ? { note: note.trim() } : {}) });
      onSaved(v);
    } catch (e) {
      setErr(e);
      setBusy(false);
    }
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
      style={{ display: "flex", flexDirection: "column", gap: 10 }}
    >
      <label style={{ fontWeight: 700 }}>
        {t.diagnosis}
        <select value={diagnosis} onChange={(e) => setDiagnosis(e.target.value)} style={field} required>
          <option value="">{t.choose}</option>
          {(Object.keys(DIAG) as MoDiagnosis[]).map((k) => (
            <option key={k} value={k}>
              {DIAG[k][lang]}
            </option>
          ))}
        </select>
      </label>
      <label style={{ fontWeight: 700 }}>
        {t.disposition}
        <select value={disposition} onChange={(e) => setDisposition(e.target.value)} style={field} required>
          <option value="">{t.choose}</option>
          {(Object.keys(DISP) as MoDisposition[]).map((k) => (
            <option key={k} value={k}>
              {DISP[k][lang]}
            </option>
          ))}
        </select>
      </label>
      <label style={{ fontWeight: 700 }}>
        {t.note}
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} style={{ ...field, padding: 12 }} />
      </label>
      <ErrorBox error={err} />
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
        <button type="submit" className="btn tl" disabled={!diagnosis || !disposition || busy}>
          {busy ? t.saving : t.save}
        </button>
        <button type="button" className="btn sec" onClick={onCancel}>
          {t.cancel}
        </button>
      </div>
    </form>
  );
}

const TITLE = { SISTER: { hi: "सिस्टर", en: "Sister" }, DR: { hi: "डॉ.", en: "Dr" } } as Record<string, { hi: string; en: string }>;

function BoardCard({ visit, onChange }: { visit: Visit; onChange: (v: Visit) => void }) {
  const t = useT(S);
  const { lang } = useLang();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const cls = visit.rules?.riskClass ?? "OUT_OF_SCOPE";
  const info = CLASS_INFO[cls];
  const status = visit.referral?.status ?? "SENT";
  const d = visit.display;
  const name = d?.childName ? (lang === "hi" ? (d.childNameHi ?? d.childName) : d.childName) : "…";
  const worker = d?.workerName
    ? [d.workerTitle ? TITLE[d.workerTitle]?.[lang] : "", lang === "hi" ? (d.workerNameHi ?? d.workerName) : d.workerName].filter(Boolean).join(" ")
    : visit.workerId;
  const fromPlace = d?.fromFacilityName ? ` (${d.fromFacilityName})` : "";
  const m = visit.ageMonths;
  const age = m < 24 ? fmt(t.months, { n: m }) : fmt(t.years, { n: Math.floor(m / 12) });
  const review = visit.moReview;

  const received = async () => {
    setBusy(true);
    setErr(null);
    try {
      onChange(await api.received(visit.visitId));
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="card" data-testid="board-card" style={{ display: "flex", flexDirection: "column", gap: 8, padding: 18, border: `3px solid ${info.bg}` }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
        <span className="hd" style={{ fontSize: 32 }}>{name}</span>
        <span style={{ fontSize: 22, fontWeight: 600 }}>{age}</span>
        <span className="tag tg" style={{ marginLeft: "auto" }}>{t[status as "SENT" | "RECEIVED" | "ARRIVED"] ?? status}</span>
      </div>
      <div>
        <span className="hd" style={{ fontSize: 22, padding: "2px 12px", borderRadius: 12, background: info.bg, color: info.color }}>{info[lang]}</span>
      </div>
      <div style={{ fontSize: 19 }}>
        {t.at}: {clock(referredAt(visit))} · {t.from}: {worker}{fromPlace}
      </div>
      <ul style={{ margin: 0, paddingLeft: 22, fontSize: 19 }}>
        {visit.rules?.firedRules.map((r) => (
          <li key={r.id}>{lang === "hi" ? r.reasonHi : r.reasonEn}</li>
        ))}
      </ul>
      <ErrorBox error={err} />
      {status === "SENT" && (
        <button type="button" className="btn tl" style={{ minHeight: 64 }} onClick={received} disabled={busy}>
          {t.recv}
        </button>
      )}
      {review ? (
        <div role="status" style={{ padding: "10px 16px", borderRadius: 18, background: "#E3F4E8", color: "#124D29", border: "3px solid #124D29", fontWeight: 700, fontSize: 20 }}>
          {t.reviewed}: {DIAG[review.diagnosis]?.[lang] ?? review.diagnosis} · {DISP[review.disposition]?.[lang] ?? review.disposition}
          {review.note ? ` — ${review.note}` : ""}
        </div>
      ) : open ? (
        <BoardReviewForm
          visit={visit}
          onCancel={() => setOpen(false)}
          onSaved={(v) => {
            setOpen(false);
            onChange(v);
          }}
        />
      ) : (
        <button type="button" className="btn sec" style={{ minHeight: 60 }} onClick={() => setOpen(true)}>
          {t.reviewBtn}
        </button>
      )}
    </article>
  );
}

export default function Board() {
  const t = useT(S);
  const [date, setDate] = useState(indiaToday);
  const [visits, setVisits] = useState<Visit[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      const v = await api.board({ date });
      setVisits(v);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [date]);

  useEffect(() => {
    setVisits(null);
    void load();
  }, [load]);

  const replace = (v: Visit) =>
    setVisits((list) => list?.map((x) => (x.visitId === v.visitId ? { ...v, display: v.display ?? x.display } : x)) ?? list);

  return (
    <Layout wide>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "flex-end", justifyContent: "space-between", gap: 12 }}>
        <div>
          <h1 style={{ fontSize: 44 }}>{t.title}</h1>
          <p style={{ margin: "4px 0 0", color: "#5C4B38" }}>{t.sub}</p>
        </div>
        <div style={{ display: "flex", gap: 12, alignItems: "flex-end", flexWrap: "wrap" }}>
          <label style={{ fontWeight: 700, display: "flex", flexDirection: "column" }}>
            {t.date}
            <input
              type="date"
              value={date}
              onChange={(e) => e.target.value && setDate(e.target.value)}
              style={{ minHeight: 56, fontSize: 20, borderRadius: 12, border: "2px solid #D9C39A", padding: "0 12px" }}
            />
          </label>
          <button type="button" className="btn sec" onClick={() => void load()}>
            {t.refresh}
          </button>
        </div>
      </div>
      <span className="tag tg" style={{ alignSelf: "flex-start", fontSize: 19, minHeight: 40 }}>{t.view}</span>

      <ErrorBox error={error} />
      {visits === null && !error && <p role="status">{t.loading}</p>}
      {visits && visits.length === 0 && <p role="status">{t.empty}</p>}
      {visits && visits.length > 0 && (
        <>
          <div role="status" style={{ fontWeight: 700 }}>
            {visits.length} {t.cases}
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(330px,100%),1fr))", gap: 20, alignItems: "start" }}>
            {sortBoard(visits).map((v) => (
              <BoardCard key={v.visitId} visit={v} onChange={replace} />
            ))}
          </div>
        </>
      )}
    </Layout>
  );
}
