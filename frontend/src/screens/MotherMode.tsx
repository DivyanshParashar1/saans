// 11 Mother mode (ui/Mother.dc.html): very large Hindi text for the mother, with a play button.
import { Link } from "react-router-dom";
import { ErrorBox } from "../components/Layout";
import { useSpeech } from "../components/Didi";
import { SpeakerIcon } from "../components/icons";
import { PATHS } from "../App";
import { useT } from "../i18n";
import { CLASS_INFO } from "../labels";
import { useVisit } from "../useVisit";

const S = {
  hi: {
    loading: "लोड हो रहा है...",
    play: "सुनिए",
    again: "फिर से सुनें",
    playing: "आवाज़ चल रही है",
    careT: "देखभाल कैसे करें",
    back: "पीछे",
    sending: "रिपोर्ट डॉक्टर को भेजी जा रही है...",
    seen: "डॉक्टर ने आपके बच्चे की रिपोर्ट देख ली",
    qr: "अपने फ़ोन पर फिर से सुनने के लिए स्कैन करें",
  },
  en: {
    loading: "Loading...",
    play: "Listen",
    again: "Hear again",
    playing: "Voice is playing",
    careT: "How to take care",
    back: "Back",
    sending: "Sending the report to the doctor...",
    seen: "The doctor has seen your child's report",
    qr: "Scan to hear again on your phone",
  },
};

export default function MotherMode() {
  const t = useT(S);
  const { visitId, visit, error } = useVisit();
  const { say, stop, talking } = useSpeech();

  if (error && !visit)
    return (
      <div style={{ padding: 24 }}>
        <ErrorBox error={error} />
      </div>
    );
  if (!visit?.assessment || !visit.rules) return <p role="status" style={{ padding: 24 }}>{t.loading}</p>;

  const { familyHi, careHi } = visit.assessment;
  const info = CLASS_INFO[visit.rules.riskClass];
  const audioUrl = visit.outputs?.audioUrl;
  const spoken = [...familyHi, ...careHi].join(" ");
  const seen = visit.referral && visit.referral.status !== "SENT";

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column", background: "#FFF8EC" }}>
      <div aria-hidden="true" style={{ height: 28, background: info.bg }} />
      <main style={{ flex: 1, width: "100%", maxWidth: 1000, margin: "0 auto", padding: "24px 24px 40px", boxSizing: "border-box", display: "flex", flexDirection: "column", gap: 28 }}>
        <div className="noprint" style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "center" }}>
          <Link className="btn sec" to={PATHS.result(visitId)} style={{ minHeight: 60 }}>
            {t.back}
          </Link>
          <button
            type="button"
            className="btn tl"
            style={{ minHeight: 76, fontSize: 28, padding: "0 32px" }}
            onClick={() => (talking ? stop() : say(spoken, audioUrl))}
          >
            <SpeakerIcon />
            <span>{talking ? t.playing : t.play}</span>
          </button>
        </div>

        <section lang="hi" aria-label={info.hi} style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          {familyHi.map((line, i) => (
            <p key={i} style={{ margin: 0, fontSize: 44, lineHeight: 1.4, fontWeight: 700 }}>
              {line}
            </p>
          ))}
        </section>

        {careHi.length > 0 && (
          <section lang="hi" className="card" style={{ display: "flex", flexDirection: "column", gap: 16, borderColor: info.bg, borderWidth: 4 }}>
            <h2 style={{ fontSize: 40 }}>{t.careT}</h2>
            <ol style={{ margin: 0, paddingLeft: 40, display: "flex", flexDirection: "column", gap: 14 }}>
              {careHi.map((line, i) => (
                <li key={i} style={{ fontSize: 36, lineHeight: 1.4, fontWeight: 600 }}>
                  {line}
                </li>
              ))}
            </ol>
          </section>
        )}

        {visit.referral && (
          <div
            role="status"
            style={{ padding: "12px 18px", borderRadius: 16, fontSize: 22, fontWeight: 700, background: seen ? "#E3F4E8" : "#FFF0B8", color: seen ? "#124D29" : "#5A3A00" }}
          >
            {seen ? t.seen : t.sending}
          </div>
        )}
      </main>
    </div>
  );
}
