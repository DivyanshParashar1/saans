import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { changeDraft, useDrafts } from "../drafts";
import { conflicts, finished, pending } from "../visitSync";
import { factLabel, findingFor } from "../labels";
import { useLang } from "../i18n";

export function DraftStatus() {
  const { drafts, broken, failed, writing } = useDrafts();
  const { visitId = "" } = useParams();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { lang } = useLang();
  const t = (hi:string,en:string) => lang === "hi" ? hi : en;
  const [online,setOnline] = useState(navigator.onLine);
  useEffect(()=>{
    const refresh = ()=>setOnline(navigator.onLine);
    window.addEventListener("online",refresh);
    window.addEventListener("offline",refresh);
    return ()=>{window.removeEventListener("online",refresh);window.removeEventListener("offline",refresh);};
  },[]);
  const discard = async (id:string) => {
    if (!window.confirm(t("इस डिवाइस की कॉपी मिटाएँ? बिना भेजे जवाब खो जाएँगे।","Discard this device copy? Unsent answers will be lost."))) return;
    try {
      await changeDraft(id,()=>undefined,true);
      if (visitId === id) navigate("/find",{replace:true});
    } catch { /* storage warning remains visible */ }
  };
  const draft = drafts[visitId];
  const queue = draft ? Object.keys(draft.edits) : [];
  const terminal = draft && finished(draft.base);
  const choice = (field:string,local:boolean) => {
    void changeDraft(visitId,old=>{
      if (!old || finished(old.base) || !old.edits[field]) return old;
      const edits = {...old.edits};
      if (local) edits[field] = {...edits[field],before:findingFor(old.base.findings,field)};
      else delete edits[field];
      return {...old,edits};
    }).catch(()=>{});
  };
  const display = (value?:boolean|number) => typeof value === "boolean" ?
    (value ? t("हाँ","Yes") : t("नहीं","No")) : value ?? "—";
  const steps = ["find","talk","exam","review","result"];
  const current = steps.indexOf(pathname.split("/")[visitId ? 3 : 1]);
  const labels = lang === "hi" ? ["खोज","बातचीत","जाँच","समीक्षा","नतीजा"] : ["Find","Talk","Exam","Review","Result"];
  return <div className="draft-status noprint">
    {current>=0 && <ol className="visit-path">{labels.map((item,i)=><li key={i} aria-current={i===current?"step":undefined}
      className={i<=current?"reached":""}>{item}</li>)}</ol>}
    {!online && <strong>{t("ऑफ़लाइन · भेजने के लिए इंटरनेट चाहिए।","Offline · Connect to send changes.")}</strong>}
    {failed && <div className="err" role="alert">{t("डिवाइस पर सेव करने में समस्या। इंटरनेट से जुड़कर रिकॉर्ड जाँचें।","Device storage failed. Reconnect and verify the server record.")}</div>}
    {broken.map(id=><div key={id} className="err">{t("ड्राफ़्ट नहीं खुला","Unreadable draft")} · #{id.slice(-6)}
      <button className="lg" onClick={()=>discard(id)}>{t("स्थानीय कॉपी हटाएँ","Discard local copy")}</button></div>)}
    {pathname === "/find" && Object.values(drafts).sort((a,b)=>b.updated-a.updated).map(d=>{
      const v = d.base;
      const target = finished(v) ? "result" : d.reply || (v.status==="INTAKE" && !pending(d)) ? "talk" : "review";
      return <div className="draft-row card" key={v.visitId}>
        <strong>{(lang==="hi" && v.display?.childNameHi) || v.display?.childName || "#"+v.visitId.slice(-6)} · {v.visitDate}</strong>
        {pending(d) && <span>{t("भेजना बाकी","Pending sync")}</span>}
        <Link className="btn tl" to={`/visits/${v.visitId}/${target}`}>{t("जाँच फिर खोलें","Resume visit")}</Link>
        <button className="lg" onClick={()=>discard(v.visitId)}>{t("स्थानीय कॉपी हटाएँ","Discard local copy")}</button>
      </div>;
    })}
    {draft && <>
      {!failed && !terminal && <small aria-live="polite">{writing ? t("सेव हो रहा है…","Saving…") :
        queue.length ? t("डिवाइस पर सेव · समीक्षा में भेजें","Saved on device · Sync in review")+" ("+queue.length+")" :
        t("डिवाइस पर ड्राफ़्ट सेव है","Draft saved on device")}</small>}
      {terminal && pending(draft) && <div className="err" role="alert">
        {t("सर्वर पर जाँच पूरी या रद्द हुई। स्थानीय जवाब नहीं भेजे गए।","Visit completed or cancelled on the server. Local changes were not sent.")}
        {draft.reply && <p>{draft.reply}</p>}
        <button className="lg" onClick={()=>discard(visitId)}>{t("स्थानीय कॉपी हटाएँ","Discard local copy")}</button>
      </div>}
      {!terminal && draft.reply.trim() && !pathname.endsWith("/talk") &&
        <Link to={`/visits/${visitId}/talk`}>{t("बचा जवाब देखें","Review unsent reply")}</Link>}
      {conflicts(draft).map(field=><div className="draft-row card" key={field}>
        <strong>{factLabel(field,lang)}</strong>
        {([false,true] as const).map(local=><button key={String(local)} disabled={terminal} className="btn sec" onClick={()=>choice(field,local)}>
          {local ? t("इस डिवाइस पर","On device") : t("सर्वर पर","On server")} · {display(local ? draft.edits[field].value : findingFor(draft.base.findings,field)?.value)}
        </button>)}
        {!terminal && <span>{t("रखने के लिए एक जवाब चुनें।","Choose which answer to keep.")}</span>}
      </div>)}
    </>}
  </div>;
}
