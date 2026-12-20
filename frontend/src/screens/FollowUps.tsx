import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PATHS } from "../App";
import { api, ApiError } from "../api/client";
import type { FollowUpOutcome, FollowUpSummary } from "../api/types";
import { ErrorBox, Layout } from "../components/Layout";
import { useLang } from "../i18n";
import { CLASS_INFO } from "../labels";
import { outcomes } from "./parts/ChildHistory";

export default function FollowUps() {
  const { lang } = useLang();
  const hi = lang === "hi";
  const [rows, setRows] = useState<FollowUpSummary[]>();
  const [saving, setSaving] = useState(false);
  const [reload, setReload] = useState(0);
  const [error, setError] = useState<unknown>();
  const [saved, setSaved] = useState(false);
  const [confirm, setConfirm] = useState<{ visit: FollowUpSummary; outcome: FollowUpOutcome }>();
  const [choices, setChoices] = useState<Record<string, FollowUpOutcome>>({});
  const stale = error instanceof ApiError && error.status === 409;
  const today = new Date().toLocaleDateString("sv-SE", {timeZone: "Asia/Kolkata"});

  useEffect(() => {
    let active = true;
    setError(undefined);
    setRows(undefined);
    setSaved(false);
    setChoices({});
    api.followUps().then(data => {
      if (active) setRows(data.filter(v => v.followUp && !v.followUp.doneAt)
        .sort((a,b) => a.followUp!.dueDate.localeCompare(b.followUp!.dueDate)));
    }).catch(e => { if (active) setError(e); });
    return () => { active = false; };
  }, [reload]);

  async function record() {
    if (!confirm || saving) return;
    const {visit, outcome} = confirm;
    setSaving(true);
    setSaved(false);
    setError(undefined);
    try {
      await api.recordFollowUp(visit.visitId, outcome, visit.version);
      setRows(list => list?.filter(row => row.visitId !== visit.visitId));
      setSaved(true);
    } catch (e) { setError(e); }
    finally { setSaving(false); setConfirm(undefined); }
  }

  return <Layout>
    <h1>{hi ? "बाकी फ़ॉलो-अप" : "Due follow-ups"}</h1>
    <div className="navrow">
      {!saving && !confirm && <Link to={PATHS.find} className="btn sec">{hi ? "बच्चे की खोज पर वापस" : "Back to search"}</Link>}
      <button className="btn sec" disabled={!!confirm || (!rows && !error)} onClick={() => setReload(r => r+1)}>{hi ? "ताज़ा करें" : "Refresh"}</button>
    </div>
    {stale ? <div role="alert" className="err">{hi ? "रिकॉर्ड बदल गया है। सूची ताज़ा करें।" : "This record changed. Refresh the list."}</div> : <ErrorBox error={error} />}
    {saved && <div role="status">{hi ? "स्थिति सेव हो गई।" : "Outcome saved."}</div>}
    {!rows && !error && <p role="status">{hi ? "लोड हो रहा है…" : "Loading…"}</p>}
    {rows && <strong>{hi ? "आज तक के बाकी मामले" : "Open cases through today"} · {rows.length}</strong>}
    {rows?.length === 0 && <p>{hi ? "आज तक के सभी फ़ॉलो-अप पूरे हैं।" : "No follow-ups due."}</p>}
    {rows?.map(v => {
      const selected = choices[v.visitId];
      const date = v.followUp!.dueDate;
      const name = (hi ? v.display?.childNameHi : undefined) ?? v.display?.childName ?? v.visitId.slice(-6);
      return <article className="card" key={v.visitId} style={{display:"grid", gap:12}}>
        <h2>{name} · {v.ageMonths} {hi ? "महीने" : "months"}</h2>
        <div>{v.display?.fromFacilityName} · #{v.visitId.slice(-6)} · {hi ? "जाँच की तारीख" : "Visit date"} · {v.visitDate}</div>
        {v.rules && <strong>{CLASS_INFO[v.rules.riskClass]?.[lang]}</strong>}
        <strong style={{color: date < today ? "#923814" : "#0B5555"}}>
          {date < today ? hi ? "तारीख निकल गई" : "Overdue" : hi ? "फ़ॉलो-अप की तारीख" : "Due date"} · {date}
        </strong>
        {confirm?.visit.visitId === v.visitId ? <div role="group" aria-label={hi ? "फ़ॉलो-अप पूरा करें?" : "Complete follow-up?"}>
          <strong>{hi ? "फ़ॉलो-अप पूरा करें?" : "Complete follow-up?"} · {name} · {outcomes[confirm.outcome][lang]}</strong>
          <p>{hi ? "सेव करने के बाद इसे बदल नहीं सकेंगे।" : "You cannot edit this outcome after saving."}</p>
          <div className="navrow">
            <button className="btn sec" disabled={saving} onClick={() => setConfirm(undefined)}>{hi ? "वापस" : "Cancel"}</button>
            <button className="btn tl" disabled={saving} onClick={record}>{hi ? "सेव करें" : "Save outcome"}</button>
          </div>
        </div> : <>
          <label>{hi ? "स्थिति चुनें" : "Select outcome"}
            <select value={selected ?? ""} disabled={!!confirm || stale} style={{width:"100%", minHeight:56, fontSize:20}}
              onChange={e => setChoices({...choices,[v.visitId]:e.target.value as FollowUpOutcome})}>
              <option value="">{hi ? "चुनें" : "Choose"}</option>
              {Object.entries(outcomes).map(([code, label]) => <option key={code} value={code}>{label[lang]}</option>)}
            </select>
          </label>
          <button className="btn tl" disabled={!selected || !!confirm || stale}
            onClick={() => { setSaved(false); setConfirm({visit:v, outcome:selected}); }}>
            {hi ? "स्थिति दर्ज करें" : "Record outcome"}
          </button>
        </>}
      </article>;
    })}
  </Layout>;
}
