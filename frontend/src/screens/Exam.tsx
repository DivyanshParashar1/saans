// 5-8 Exam steps: count -> number -> picture -> ask, then Review (ui/StepCount, StepNumber, StepPicture, StepAsk).
import { useCallback, useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import type { FindingSource } from "../api/types";
import { Didi } from "../components/Didi";
import { ErrorBox, Layout } from "../components/Layout";
import { fmt, useLang, useT } from "../i18n";
import { PATHS } from "../App";
import { childName, useVisit } from "../useVisit";
import { AskStep, CountStep, NumberStep, PictureStep } from "./parts/ExamSteps";

const STEPS = ["count", "number", "picture", "ask"] as const;
type Step = (typeof STEPS)[number];

const S = {
  hi: {
    step: "चरण {n} / {total}",
    back: "पीछे",
    next: "आगे",
    review: "समीक्षा",
    loading: "लोड हो रहा है...",
    didi_count: "{name} की छाती देखिए। हर साँस पर एक बार दबाइए। मैं 60 सेकंड गिनूँगी।",
    didi_number: "मशीन की स्क्रीन पर जो नंबर दिखे, वही दर्ज करें।",
    didi_picture: "{name} जब साँस अंदर ले, तब निचली छाती देखिए। क्या वह अंदर खिंचती है?",
    didi_ask: "एक-एक सवाल माँ से पूछिए, फिर उसका जवाब दबाइए।",
  },
  en: {
    step: "Step {n} of {total}",
    back: "Back",
    next: "Next",
    review: "Review",
    loading: "Loading...",
    didi_count: "Watch {name}'s chest. Tap once for every breath. I will time 60 seconds.",
    didi_number: "Enter each reading exactly as shown on the device.",
    didi_picture: "When {name} breathes in, look at the lower chest. Does it pull in?",
    didi_ask: "Ask the mother one question at a time, then tap her answer.",
  },
};

const Arrow = ({ d }: { d: string }) => (
  <svg aria-hidden="true" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
    <path d={d} />
  </svg>
);

export default function Exam() {
  const t = useT(S);
  const { lang } = useLang();
  const { step } = useParams();
  const { visitId, visit, setVisit, child, error, saveFinding } = useVisit();
  const [countActive, setCountActive] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [askLine, setAskLine] = useState<{ lang: string; text: string } | null>(null);

  const save = useCallback(
    async (field: string, value: number | boolean, source: FindingSource) => {
      setSaving(true);
      try {
        const v = await saveFinding(field, value, source);
        setVisit(v);
        setSaveError(null);
      } catch (e) {
        setSaveError(e);
        throw e;
      } finally { setSaving(false); }
    },
    [saveFinding, setVisit],
  );

  const idx = step ? STEPS.indexOf(step as Step) : 0;
  if (idx < 0) return <Navigate to={PATHS.exam(visitId, STEPS[0])} replace />;
  const cur = STEPS[idx];

  if (!visit) {
    return (
      <Layout>
        <ErrorBox error={error} />
        {!error && <p role="status">{t.loading}</p>}
      </Layout>
    );
  }

  if (visit.status === "ABANDONED") return <Navigate to={PATHS.find} replace />;
  if (visit.status === "ASSESSED" || visit.status === "CLOSED") return <Navigate to={PATHS.result(visitId)} replace />;
  const name = childName(child, lang) || visit.display?.childName || "";
  const goBack = idx === 0 ? PATHS.talk(visitId) : PATHS.exam(visitId, STEPS[idx - 1]);
  const goNext = idx === STEPS.length - 1 ? PATHS.review(visitId) : PATHS.exam(visitId, STEPS[idx + 1]);
  const pct = Math.round(((idx + 1) / STEPS.length) * 100);
  const stepText = fmt(t.step, { n: idx + 1, total: STEPS.length });
  const line = cur === "ask" ? (askLine?.lang === lang ? askLine.text : t.didi_ask) : fmt(t[`didi_${cur}`], { name });
  const props = { visit, name, save };

  return (
    <Layout aside={<Didi line={line} autoSpeak={cur !== "ask"} />}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "12px 20px" }}>
        <span className="hd" style={{ fontSize: 26, color: "#0B5555" }}>
          {stepText}
        </span>
        <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={stepText} style={{ flex: "1 1 200px", height: 16, borderRadius: 99, background: "#EAD9BC", overflow: "hidden" }}>
          <div style={{ width: `${pct}%`, height: "100%", background: "#0F6B6B", borderRadius: 99 }} />
        </div>
      </div>
      <ErrorBox error={saveError} />
      <fieldset key={visitId} disabled={saving} style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}>
        {cur === "count" && <CountStep {...props} onActive={setCountActive} />}
        {cur === "number" && <NumberStep {...props} />}
        {cur === "picture" && <PictureStep {...props} />}
        {cur === "ask" && <AskStep {...props} onFocusFact={(text) => setAskLine({ lang, text })} />}
      </fieldset>
      {!saving && !countActive && <div className="navrow">
        <Link className="btn sec" to={goBack}>
          <Arrow d="M19 12H5M11 6l-6 6 6 6" />
          <span>{t.back}</span>
        </Link>
        <Link className="btn pri" to={goNext}>
          <span>{idx === STEPS.length - 1 ? t.review : t.next}</span>
          <Arrow d="M5 12h14M13 6l6 6-6 6" />
        </Link>
      </div>}
    </Layout>
  );
}
