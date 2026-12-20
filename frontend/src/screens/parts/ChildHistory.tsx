import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { PATHS } from "../../App";
import { api } from "../../api/client";
import type { Child, FollowUpOutcome, Visit } from "../../api/types";
import { ErrorBox, Layout } from "../../components/Layout";
import { rememberVisit } from "../../drafts";
import { useLang } from "../../i18n";
import { DIAG } from "./BoardLabels";
import { CLASS_INFO } from "../../labels";

type Label = { hi: string; en: string };
export const conditions: Record<string, Label> = {
  premature: { hi: "समय से पहले जन्म", en: "Premature birth" },
  heart_disease: { hi: "दिल की बीमारी", en: "Heart disease" },
  previous_pneumonia_admission: { hi: "निमोनिया के लिए पहले भर्ती", en: "Prior pneumonia admission" },
  severe_malnutrition_history: { hi: "पहले गंभीर कुपोषण", en: "Previous severe malnutrition" },
};
export const outcomes: Record<FollowUpOutcome, Label> = {
  BETTER: { hi: "पहले से बेहतर", en: "Better" },
  SAME: { hi: "कोई बदलाव नहीं", en: "Unchanged" },
  WORSE: { hi: "पहले से बदतर", en: "Worse" },
  ADMITTED: { hi: "अस्पताल में भर्ती", en: "Admitted" },
  DIED: { hi: "मृत्यु", en: "Died" },
  LOST_TO_FOLLOW_UP: { hi: "संपर्क नहीं हो पाया", en: "Lost to follow-up" },
};
export async function visitPath(visit: Visit) {
  if (visit.status === "ABANDONED") return null;
  // A cache write must never cause a new visit to be created on retry.
  await rememberVisit(visit).catch(() => undefined);
  switch (visit.status) {
    case "INTAKE": return PATHS.talk(visit.visitId);
    case "EXAM":
    case "REVIEW": return PATHS.review(visit.visitId);
    case "ASSESSED":
    case "CLOSED": return PATHS.result(visit.visitId);
    default: return null;
  }
}

export function ChildHistory({ child, back }: { child: Child; back: () => void }) {
  const { lang } = useLang();
  const hi = lang === "hi";
  const navigate = useNavigate();
  const [rows, setRows] = useState<Visit[]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [reload, setReload] = useState(0);
  const unavailable = hi ? "यह जाँच उपलब्ध नहीं है।" : "This visit is unavailable.";
  useEffect(() => {
    let active = true;
    setError(undefined);
    api.childVisits(child.childId, 5).then(list => {
      if (active) setRows(list.filter(v => v.childId === child.childId));
    }).catch(e => { if (active) setError(e); });
    return () => { active = false; };
  }, [child.childId, reload]);

  async function resume(id: string) {
    setBusy(true);
    setError(undefined);
    try {
      const current = await api.getVisit(id);
      if (current.childId !== child.childId || current.visitId !== id) throw new Error(unavailable);
      const path = await visitPath(current);
      if (!path) throw new Error(unavailable);
      navigate(path);
    } catch (e) { setError(e); }
    finally { setBusy(false); }
  }

  return <Layout>
    <button className="btn sec" disabled={busy} onClick={back}>{hi ? "बच्चे की खोज पर वापस" : "Back to search"}</button>
    <h1>{hi ? child.nameHi ?? child.name : child.name}</h1>
    <div>{hi ? "जन्म तिथि" : "Born"} · {child.dateOfBirth}</div>
    {child.conditions.map(({code}) => <div key={code}>{conditions[code]?.[lang] ?? code}</div>)}
    <strong>{hi ? "पिछली जाँचें" : "Visits"} · {child.historySummary?.visitCount ?? 0} · {hi ? "भर्ती" : "Admissions"} · {child.historySummary?.admissions ?? 0}</strong>
    <ErrorBox error={error} />
    {!rows && (error ? <button className="btn sec" onClick={() => setReload(n => n+1)}>{hi ? "फिर कोशिश करें" : "Retry"}</button>
      : <p role="status">{hi ? "लोड हो रहा है…" : "Loading…"}</p>)}
    {rows?.length === 0 && <p>{hi ? "कोई जाँच नहीं मिली।" : "No visits found."}</p>}
    {rows?.map(v => {
      const done = v.status === "ASSESSED" || v.status === "CLOSED";
      return <article key={v.visitId} className="card" style={{ display: "grid", gap: 10 }}>
        <strong>{v.visitDate} · #{v.visitId.slice(-6)}</strong>
        {v.rules && <div>{CLASS_INFO[v.rules.riskClass]?.[lang]}</div>}
        {v.moReview && <div>{hi ? "डॉक्टर का निदान" : "Doctor’s diagnosis"} · {DIAG[v.moReview.diagnosis]?.[lang] ?? v.moReview.diagnosis}</div>}
        {v.followUp?.outcome ? <div>{hi ? "फ़ॉलो-अप" : "Follow-up"} · {outcomes[v.followUp.outcome]?.[lang]}</div>
          : v.followUp && <div>{hi ? "फ़ॉलो-अप की तारीख" : "Follow-up due"} · {v.followUp.dueDate}</div>}
        {v.status === "ABANDONED" ? <span>{hi ? "जाँच बीच में छोड़ी गई" : "Visit abandoned"}</span>
          : <button className={done ? "btn sec" : "btn tl"} disabled={busy} onClick={() => resume(v.visitId)}>
            {done ? hi ? "नतीजा देखें" : "View result" : hi ? "अधूरी जाँच जारी रखें" : "Resume unfinished check"}
          </button>}
      </article>;
    })}
  </Layout>;
}
