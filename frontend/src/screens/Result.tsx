// The visit contains the complete protocol decision. Only the server can change it.
import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { ErrorBox, Layout } from "../components/Layout";
import { PATHS } from "../App";
import { fmt, useLang, useT } from "../i18n";
import { CLASS_INFO, ESCALATION_HI } from "../labels";
import { useDrafts } from "../drafts";
import { pending } from "../visitSync";
import { useVisit } from "../useVisit";
import { handover, unresolved } from "./parts/Handover";
import { familyInstructions, hasVerifiedSlip } from "./parts/verifiedSlip";

const S = {
  hi: {
    loading: "लोड हो रहा है...",
    retry: "फिर से लोड करें",
    incomplete: "पूरा नतीजा उपलब्ध नहीं है।",
    whyT: "लागू नियम",
    explT: "स्पष्टीकरण",
    slipFailedT: "पर्ची नहीं बन सकी",
    slipFailed: "ऊपर का नतीजा प्रोटोकॉल के नियमों से है और लागू है। समझाने वाला पाठ और परिवार के निर्देश नहीं बने।",
    slipRetry: "पर्ची फिर से बनाएँ",
    outputsFailed: "परिवार की आवाज़ और क्यूआर पेज नहीं बने।",
    outputsRetry: "फिर से बनाएँ",
    outOfScope: "यह बच्चा प्रोटोकॉल की उम्र में नहीं है, इसलिए पर्ची नहीं बनी।",
    mgT: "MedGemma सलाह",
    mgOff: "MedGemma अभी जुड़ा नहीं है।",
    mgFailed: "MedGemma से सलाह नहीं मिली।",
    working: "बन रहा है...",
    escT: "ध्यान दीजिए",
    discuss: "इस केस पर PHC के चिकित्सा अधिकारी (डॉक्टर) से बात कीजिए।",
    destination: "रेफ़रल केंद्र",
    show: "माँ को दिखाएँ",
    print: "पर्ची छापें",
    followUp: "फ़ॉलो-अप की तारीख · {date}",
    completed: "फ़ॉलो-अप पूरा हुआ · {date}",
    finish: "खत्म करें",
    finishing: "बंद हो रहा है...",
    back: "बच्चे की खोज पर वापस",
    opDiffers: "सहायक राय अलग है। प्रोटोकॉल का नतीजा लागू है।",
    final: "अंतिम निर्णय स्वास्थ्यकर्मी या डॉक्टर लें।",
  },
  en: {
    loading: "Loading...",
    retry: "Reload visit",
    incomplete: "The complete result is unavailable.",
    whyT: "Protocol rules that fired",
    explT: "Explanation",
    slipFailedT: "The slip could not be written",
    slipFailed: "The result above comes from the protocol rules and stands. The explanation and family instructions were not written.",
    slipRetry: "Write the slip again",
    outputsFailed: "Family audio and QR page were not made.",
    outputsRetry: "Make them again",
    outOfScope: "This child is outside the protocol age, so no slip is written.",
    mgT: "MedGemma opinion",
    mgOff: "MedGemma is not connected yet.",
    mgFailed: "MedGemma did not give an opinion.",
    working: "Working...",
    escT: "Please note",
    discuss: "Discuss this case with the Medical Officer at the PHC.",
    destination: "Referral centre",
    show: "Show to mother",
    print: "Print slip",
    followUp: "Follow-up date · {date}",
    completed: "Follow-up completed · {date}",
    finish: "Finish",
    finishing: "Closing...",
    back: "Back to child search",
    opDiffers: "The advisory opinion differs. The protocol result stands.",
    final: "The health worker or doctor makes the final decision.",
  },
};

function niceDate(iso: string, lang: "hi" | "en") {
  const d = new Date(iso.length === 10 ? iso + "T00:00:00+05:30" : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(lang === "hi" ? "hi-IN" : "en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric" });
}

export default function Result() {
  const t = useT(S);
  const { lang } = useLang();
  const nav = useNavigate();
  const { visitId, visit, setVisit, error, reload } = useVisit();
  const {drafts, broken} = useDrafts();
  const conflict = broken.includes(visitId) || (drafts[visitId] && pending(drafts[visitId]));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);

  if (!visit) return <Layout>{error ? <ErrorBox error={error} /> : <p role="status">{t.loading}</p>}</Layout>;
  if (visit.status === "ABANDONED") return <Navigate to={PATHS.find} replace />;
  if (!visit.rules || !visit.assessment) {
    if (visit.status !== "ASSESSED" && visit.status !== "CLOSED") return <Navigate to={PATHS.review(visitId)} replace />;
    return (
      <Layout>
        <p role="alert">{t.incomplete}</p>
        <ErrorBox error={error} />
        <button type="button" className="btn pri" onClick={() => void reload()}>{t.retry}</button>
        <Link className="btn sec" to={PATHS.find}>{t.back}</Link>
      </Layout>
    );
  }

  const { rules, assessment, followUp, version } = visit;
  const info = CLASS_INFO[rules.riskClass];
  const { reasons } = handover(visit, lang);
  const destination = visit.display?.toFacilityName;
  const routingIssue = visit.referralRouting === "UNRESOLVED" || (info.refer && !visit.referral);
  const flags = assessment.escalations;
  const discuss = rules.discussWithMo && !flags.some((f) => f.code === "DISCUSS_WITH_MO");
  const caution = rules.cautionReason && !flags.some((f) => f.reasonEn === rules.cautionReason) ? rules.cautionReason : null;
  const disagrees = assessment.clinicalOpinion?.consistentWithRules === false;
  const slipStatus = assessment.slipStatus === "not_applicable" ? "not_applicable"
    : hasVerifiedSlip(assessment) ? "ok" : "failed";
  const familyReady = !!familyInstructions(assessment, lang);
  const canRetry = !conflict && visit.status === "ASSESSED";
  const retrySlip = async () => {
    setBusy(true);
    setErr(null);
    try {
      setVisit(await api.retrySlip(visitId, version));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await reload();
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const finish = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.setStatus(visitId, "CLOSED", version);
      nav(PATHS.find, { replace: true });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await reload();
      setErr(e);
      setBusy(false);
    }
  };

  return (
    <Layout>
      <section aria-label={info[lang]} data-risk-class={rules.riskClass}
        style={{ padding: "26px 30px", borderRadius: 28, background: info.bg, color: info.color }}>
        <h1 style={{ fontSize: "clamp(34px, 6vw, 56px)", lineHeight: 1.2 }}>{info[lang]}</h1>
        {!routingIssue && destination && <strong>{t.destination} · {destination}</strong>}
        {followUp?.dueDate && <p>{fmt(followUp.doneAt ? t.completed : t.followUp, { date: niceDate(followUp.doneAt || followUp.dueDate, lang) })}</p>}
        <div style={{ fontSize: 18 }}>{t.final}</div>
      </section>
      {(flags.length > 0 || discuss || caution || disagrees || routingIssue) && (
        <section aria-label={t.escT} role="alert"
          style={{ background: "#FFF0B8", border: "4px solid #7A3704", borderRadius: 20, padding: "16px 20px" }}>
          <h2 style={{ fontSize: 26, color: "#5A3A00" }}>{t.escT}</h2>
          <ul style={{ margin: "8px 0 0", paddingLeft: 24, fontSize: 22, fontWeight: 700 }}>
            {routingIssue && <li>{unresolved[lang]}</li>}
            {discuss && <li>{t.discuss}</li>}
            {caution && <li>{caution}</li>}
            {flags.map((e) => (
              <li key={e.code}>
                {lang === "hi" && ESCALATION_HI[e.code] && <div lang="hi">{ESCALATION_HI[e.code]}</div>}
                <span lang="en">{e.reasonEn || e.code}</span>
              </li>
            ))}
            {disagrees && <li>{t.opDiffers}</li>}
          </ul>
        </section>
      )}
      {!conflict && reasons.length > 0 && (
        <section className="card">
          <h2 style={{ fontSize: 28 }}>{t.whyT}</h2>
          <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
        </section>
      )}
      {!conflict && slipStatus === "failed" && (
        <section className="card" role="alert" style={{ border: "4px solid #9A2E00" }}>
          <h2 style={{ fontSize: 28, color: "#9A2E00" }}>{t.slipFailedT}</h2>
          <p>{t.slipFailed}</p>
          <p lang="en" style={{ color: "#9A2E00" }}>{assessment.slipError}</p>
          {canRetry && <button type="button" className="btn pri" disabled={busy} onClick={() => void retrySlip()}>
            {busy ? t.working : t.slipRetry}
          </button>}
        </section>
      )}
      {slipStatus === "not_applicable" && <p role="note">{t.outOfScope}</p>}
      {!conflict && slipStatus === "ok" && assessment.nurseExplanation && (
        <section className="card">
          <h2 style={{ fontSize: 28 }}>{t.explT}</h2>
          <p lang="en" style={{ whiteSpace: "pre-line" }}>{assessment.nurseExplanation}</p>
        </section>
      )}
      {!conflict && slipStatus === "ok" && !familyReady && (
        <section className="card" role="note">
          <p>English instructions are unavailable for this visit. Select हिन्दी to view the saved Hindi instructions.</p>
          {canRetry && !assessment.outputsError && (
            <button type="button" className="btn sec" disabled={busy} onClick={() => void retrySlip()}>
              {busy ? t.working : "Generate English instructions"}
            </button>
          )}
        </section>
      )}
      {!conflict && slipStatus === "ok" && assessment.outputsError && (
        <section className="card" role="alert">
          <p style={{ color: "#9A2E00", fontWeight: 700 }}>{t.outputsFailed}</p>
          <p lang="en">{assessment.outputsError}</p>
          {canRetry && <button type="button" className="btn sec" disabled={busy} onClick={() => void retrySlip()}>
            {busy ? t.working : t.outputsRetry}
          </button>}
        </section>
      )}
      {!conflict && <section className="card" aria-label={t.mgT}>
        <h2 style={{ fontSize: 24 }}>{t.mgT}</h2>
        {assessment.clinicalStatus === "ok" && assessment.clinicalOpinion ? (
          <>
            {assessment.clinicalOpinion.predictedRisk && (
              <p className="muted">{lang === "hi" ? "प्रोटोकॉल का नतीजा दिखाए बिना किया गया आकलन" : "Assessed without the protocol result"}</p>
            )}
            <p lang="en"><strong>{assessment.clinicalOpinion.probableCondition}</strong></p>
            <p lang="en">{assessment.clinicalOpinion.reasoning}</p>
          </>
        ) : assessment.clinicalStatus === "failed" ? (
          <>
            <p style={{ color: "#9A2E00" }}>{t.mgFailed}</p>
            <p lang="en">{assessment.clinicalError}</p>
          </>
        ) : <p className="muted">{t.mgOff}</p>}
      </section>}
      <ErrorBox error={err} />
      {conflict ? <Link className="btn sec" to={PATHS.find}>{t.back}</Link> :
      <div style={{ display: "flex", flexWrap: "wrap", gap: 16 }}>
        {familyReady && <Link className="btn pri" to={PATHS.mother(visitId)}>{t.show}</Link>}
        {slipStatus === "ok" && <Link className="btn sec" to={PATHS.slip(visitId)}>{t.print}</Link>}
        {visit.status === "ASSESSED" ? (
          <button type="button" className="btn tl" onClick={finish} disabled={busy}>{busy ? t.finishing : t.finish}</button>
        ) : <Link className="btn tl" to={PATHS.find}>{t.back}</Link>}
      </div>}
    </Layout>
  );
}
