// 10 Result (ui/Result.dc.html). Shows what the rules decided and why; the app never computes the class.
import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { ErrorBox, Layout } from "../components/Layout";
import { PATHS } from "../App";
import { fmt, useLang, useT } from "../i18n";
import { CLASS_INFO, ESCALATION_HI } from "../labels";
import { childName, useVisit } from "../useVisit";

const S = {
  hi: {
    loading: "लोड हो रहा है...",
    whyT: "ये नियम लगे",
    proto: "निर्णय भारत के बच्चों के निमोनिया प्रोटोकॉल (नियमों) से आया है, AI से नहीं।",
    aiTag: "AI की व्याख्या (MedGemma) — सिर्फ़ समझाती है, निर्णय नहीं लेती",
    fallback: "यहाँ AI की जगह पहले से जाँचा हुआ तय टेक्स्ट दिखाया गया है।",
    escT: "ध्यान दीजिए",
    discuss: "इस केस पर PHC के चिकित्सा अधिकारी (डॉक्टर) से बात कीजिए।",
    referSub: "{name} को आज ही PHC / अस्पताल भेजिए।",
    show: "माँ को दिखाएँ",
    print: "पर्ची छापें",
    followUp: "फ़ॉलो-अप की तारीख: {date}",
    finish: "खत्म करें",
    finishing: "बंद हो रहा है...",
    child: "बच्चा",
    opTitle: "MedGemma की राय (सिर्फ़ सलाह — निर्णय प्रोटोकॉल का है)",
    opCond: "संभावित स्थिति",
    opWhy: "कारण",
    opCare: "सावधानियाँ",
    opDiffers: "यह प्रोटोकॉल के नतीजे से अलग है — प्रोटोकॉल का नतीजा ही मान्य है",
  },
  en: {
    loading: "Loading...",
    whyT: "Rules that fired",
    proto: "Decision from India's child pneumonia protocol (rules), not from AI.",
    aiTag: "AI explanation (MedGemma) — explains only, does not decide",
    fallback: "The pre-approved standard text is shown here instead of AI text.",
    escT: "Please note",
    discuss: "Discuss this case with the Medical Officer at the PHC.",
    referSub: "Send {name} to the PHC / hospital today.",
    show: "Show to mother",
    print: "Print slip",
    followUp: "Follow-up date: {date}",
    finish: "Finish",
    finishing: "Closing...",
    child: "the child",
    opTitle: "MedGemma's view (advisory — the protocol decides)",
    opCond: "Probable condition",
    opWhy: "Reasoning",
    opCare: "Precautions",
    opDiffers: "Differs from the protocol result — protocol result stands",
  },
};

function niceDate(iso: string, lang: "hi" | "en") {
  const d = new Date(iso + "T00:00:00");
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(lang === "hi" ? "hi-IN" : "en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export default function Result() {
  const t = useT(S);
  const { lang } = useLang();
  const nav = useNavigate();
  const { visitId, visit, child, error } = useVisit();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);

  if (error && !visit)
    return (
      <Layout>
        <ErrorBox error={error} />
      </Layout>
    );
  if (!visit)
    return (
      <Layout>
        <p role="status">{t.loading}</p>
      </Layout>
    );
  if (!visit.rules || !visit.assessment) return <Navigate to={PATHS.review(visitId)} replace />;

  const { rules, assessment } = visit;
  const info = CLASS_INFO[rules.riskClass];
  const other = lang === "hi" ? "en" : "hi";
  const name = childName(child, lang) || t.child;
  const showFollowUp = (rules.riskClass === "TREAT" || rules.riskClass === "HOME_CARE") && visit.followUp?.dueDate;

  const finish = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.setStatus(visitId, "CLOSED");
      nav(PATHS.find);
    } catch (e) {
      setErr(e);
      setBusy(false);
    }
  };

  return (
    <Layout>
      <section
        aria-label={info[lang]}
        data-risk-class={rules.riskClass}
        style={{ padding: "26px 30px", borderRadius: 28, background: info.bg, color: info.color }}
      >
        <h1 style={{ fontSize: 56, lineHeight: 1.1 }}>{info[lang]}</h1>
        <div className="hd" style={{ fontSize: 28, opacity: 0.95 }} lang={other}>
          {info[other]}
        </div>
        {info.refer && <div style={{ fontSize: 22, fontWeight: 600, marginTop: 6 }}>{fmt(t.referSub, { name })}</div>}
      </section>

      {assessment.escalations.length > 0 && (
        <section
          aria-label={t.escT}
          role="alert"
          style={{ background: "#FFF0B8", border: "4px solid #7A3704", borderRadius: 20, padding: "16px 20px" }}
        >
          <h2 style={{ fontSize: 26, color: "#5A3A00" }}>⚠ {t.escT}</h2>
          <ul style={{ margin: "8px 0 0", paddingLeft: 24, fontSize: 24, fontWeight: 700, color: "#2B2118" }}>
            {assessment.escalations.map((e) => (
              <li key={e.code}>
                {lang === "hi" && ESCALATION_HI[e.code] ? (
                  <>
                    <span lang="hi">{ESCALATION_HI[e.code]}</span>
                    <div lang="en" style={{ fontSize: 18, fontWeight: 600, color: "#5C4B38" }}>
                      {e.reasonEn}
                    </div>
                  </>
                ) : (
                  <span lang="en">{e.reasonEn}</span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {rules.discussWithMo && (
        <div
          role="status"
          style={{ background: "#E3F3F1", border: "3px solid #0F6B6B", borderRadius: 16, padding: "12px 18px", fontSize: 22, fontWeight: 700, color: "#0B4F4F" }}
        >
          {t.discuss}
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(380px,100%),1fr))", gap: 20, alignItems: "stretch" }}>
        <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <h2 style={{ fontSize: 28 }}>{t.whyT}</h2>
          <ul style={{ margin: 0, padding: "0 0 0 24px", display: "flex", flexDirection: "column", gap: 10 }}>
            {rules.firedRules.map((r) => (
              <li key={r.id} lang={lang} style={{ fontSize: 22, fontWeight: 600 }}>
                {lang === "hi" ? r.reasonHi : r.reasonEn}
              </li>
            ))}
          </ul>
          <div style={{ fontSize: 19, color: "#0B4F4F", fontWeight: 600 }}>{t.proto}</div>
        </section>
        <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <span className="tag tg" style={{ alignSelf: "flex-start" }}>
            {t.aiTag}
          </span>
          <p lang="en" style={{ margin: 0, fontSize: 22, lineHeight: 1.5, whiteSpace: "pre-line" }}>
            {assessment.nurseExplanation}
          </p>
          {assessment.fallbackUsed && (
            <div role="note" style={{ fontSize: 16, color: "#5C4B38", fontWeight: 600 }}>
              {t.fallback}
            </div>
          )}
        </section>
      </div>

      {assessment.clinicalOpinion && (
        <section aria-label={t.opTitle} data-testid="clinical-opinion" className="card" style={{ display: "flex", flexDirection: "column", gap: 10, border: "3px solid #0F6B6B" }}>
          <h2 style={{ fontSize: 26 }}>{t.opTitle}</h2>
          {!assessment.clinicalOpinion.consistentWithRules && (
            <div role="alert" style={{ background: "#FFF0B8", border: "3px solid #7A3704", borderRadius: 12, padding: "10px 14px", fontSize: 20, fontWeight: 700, color: "#5A3A00" }}>
              {t.opDiffers}
            </div>
          )}
          <div style={{ fontSize: 22 }} lang="en">
            <strong>{t.opCond}:</strong> {assessment.clinicalOpinion.probableCondition}
          </div>
          <div style={{ fontSize: 20 }} lang="en">
            <strong>{t.opWhy}:</strong> {assessment.clinicalOpinion.reasoning}
          </div>
          {assessment.clinicalOpinion.precautions.length > 0 && (
            <div style={{ fontSize: 20 }}>
              <strong>{t.opCare}:</strong>
              <ul lang="en" style={{ margin: "4px 0 0", paddingLeft: 24 }}>
                {assessment.clinicalOpinion.precautions.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {showFollowUp && (
        <div role="status" className="card" style={{ fontSize: 22, fontWeight: 700 }}>
          {fmt(t.followUp, { date: niceDate(visit.followUp!.dueDate, lang) })}
        </div>
      )}

      <ErrorBox error={err} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: 16 }}>
        <Link className="btn pri" to={PATHS.mother(visitId)} style={{ minHeight: 68 }}>
          {t.show}
        </Link>
        {visit.referral && (
          <Link className="btn sec" to={PATHS.slip(visitId)} style={{ minHeight: 68 }}>
            {t.print}
          </Link>
        )}
        <button type="button" className="btn tl" style={{ minHeight: 68 }} onClick={finish} disabled={busy}>
          {busy ? t.finishing : t.finish}
        </button>
      </div>
    </Layout>
  );
}
