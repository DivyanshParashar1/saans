// 11 Mother mode (ui/Mother.dc.html): large family instructions for the mother, with a play button.
import { useState } from "react";
import { SlipQr } from "./parts/SlipQr";
import { unresolved } from "./parts/Handover";
import { familyInstructions, hasVerifiedSlip } from "./parts/verifiedSlip";
import { Link, Navigate } from "react-router-dom";
import { ErrorBox } from "../components/Layout";
import { useSpeech } from "../components/Didi";
import { SpeakerIcon } from "../components/icons";
import { PATHS } from "../App";
import { useLang, useT } from "../i18n";
import { CLASS_INFO } from "../labels";
import { useDrafts } from "../drafts";
import { pending } from "../visitSync";
import { useVisit } from "../useVisit";

const S = {
  hi: {
    loading: "लोड हो रहा है...",
    play: "सुनिए",
    again: "फिर से सुनें",
    back: "पीछे",
    stop: "आवाज़ रोकें", care: "देखभाल कैसे करें", where: "कहाँ जाएँ", due: "अगली जाँच",
    failed: "हिन्दी की आवाज़ उपलब्ध नहीं है। कृपया नीचे की बातें पढ़कर सुनाएँ।",
    missing: "निर्देश उपलब्ध नहीं हैं। कृपया नर्स से पूछें।",
  },
  en: {
    loading: "Loading...",
    play: "Listen",
    again: "Hear again",
    back: "Back",
    stop: "Stop", care: "How to care for your child", where: "Where to go", due: "Follow-up",
    failed: "English audio is unavailable. Please read the instructions aloud.",
    missing: "English instructions are unavailable. Please ask the nurse to explain the care plan.",
  },
};

export default function MotherMode() {
  const { lang, setLang } = useLang();
  const t = useT(S);
  const [played, setPlayed] = useState(false);
  const { visitId, visit, error, reload } = useVisit();
  const { say, stop, talking, failed } = useSpeech();

  const { drafts, broken } = useDrafts();
  const draft = drafts[visitId];
  if (broken.includes(visitId) || (draft && pending(draft))) return <Navigate to={PATHS.result(visitId)} replace />;
  if (error && !visit)
    return (
      <div style={{ padding: 24 }}>
        <ErrorBox error={error} />
      </div>
    );
  if (visit && (!visit.assessment || !visit.rules)) return <Navigate to={PATHS.result(visitId)} replace />;
  if (!visit?.assessment || !visit.rules) return <p role="status" style={{ padding: 24 }}>{t.loading}</p>;
  // No instructions were written: the nurse retries on the result screen. Never show substitute text.
  const copy = familyInstructions(visit.assessment, lang);
  if (!hasVerifiedSlip(visit.assessment)) return <Navigate to={PATHS.result(visitId)} replace />;

  const family = copy?.family ?? [];
  const care = copy?.care ?? [];
  const info = CLASS_INFO[visit.rules.riskClass];
  const routingIssue = visit.referralRouting === "UNRESOLVED" || (info.refer && !visit.referral);
  // The pre-generated recording is Hindi. English playback must use the verified English text.
  const audioUrl = lang === "hi" && !routingIssue ? visit.outputs?.audioUrl : undefined;
  const instructions = [...family, ...care].join(" ").trim();
  const spoken = routingIssue ? [unresolved[lang], instructions].join(" ").trim() : instructions;

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column", background: "#FFF8EC" }}>
      <div aria-hidden="true" style={{ height: 28, background: info.bg }} />
      <main style={{ flex: 1, width: "100%", maxWidth: 1000, margin: "0 auto", padding: "24px 24px 40px", boxSizing: "border-box", display: "flex", flexDirection: "column", gap: 28 }}>
        <div className="noprint" style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "center" }}>
          <Link className="btn sec" to={PATHS.result(visitId)} style={{ minHeight: 60 }}>
            {t.back}
          </Link>
          <button type="button" className="btn sec" onClick={() => {
            stop();
            setPlayed(false);
            setLang(lang === "hi" ? "en" : "hi");
          }}>{lang === "hi" ? "English" : "हिन्दी"}</button>
          <button
            type="button"
            className="btn tl"
            style={{ minHeight: 76, fontSize: 28, padding: "0 32px" }}
            disabled={!instructions} onClick={() => { if (talking) stop(); else { setPlayed(true); say(spoken, audioUrl, lang); } }}
          >
            <SpeakerIcon />
            <span>{talking ? t.stop : played ? t.again : t.play}</span>
          </button>
        </div>

        {routingIssue && <div role="alert" className="err">{unresolved[lang]}</div>}
        {!instructions && <p role="alert">{t.missing}</p>}
        {played && failed && <p role="alert">{t.failed}</p>}
        <section lang={lang} aria-label={info[lang]} style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          {family.map((line, i) => (
            <p key={i} style={{ margin: 0, fontSize: 44, lineHeight: 1.4, fontWeight: 700 }}>
              {line}
            </p>
          ))}
        </section>

        {care.length > 0 && (
          <section lang={lang} className="card" style={{ display: "flex", flexDirection: "column", gap: 16, borderColor: info.bg, borderWidth: 4 }}>
            <h2 style={{ fontSize: 40 }}>{t.care}</h2>
            <ol style={{ margin: 0, paddingLeft: 40, display: "flex", flexDirection: "column", gap: 14 }}>
              {care.map((line, i) => (
                <li key={i} style={{ fontSize: 36, lineHeight: 1.4, fontWeight: 600 }}>
                  {line}
                </li>
              ))}
            </ol>
          </section>
        )}

        {!routingIssue && visit.display?.toFacilityName && <h2>{t.where} · {visit.display.toFacilityName}</h2>}
        {visit.followUp?.dueDate && !visit.followUp.doneAt && <h2>{t.due} · {visit.followUp.dueDate}</h2>}
        <ErrorBox error={error} />
        {copy && <SlipQr outputs={visit.outputs} refresh={reload} language={lang} />}
      </main>
    </div>
  );
}
