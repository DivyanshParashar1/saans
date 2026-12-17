// One fact on the Review screen: label, value, source, and the control to change or fill it.
import { useState } from "react";
import type { FindingSource, Visit } from "../../api/types";
import { useLang, useT } from "../../i18n";
import { FACTS, factLabel, findingFor } from "../../labels";
import { ExamReadingDialog, ExamYesNo, NUMERIC, SourceTag, UnansweredTag, recordedText, sourceFor } from "./ExamParts";

const S = {
  hi: { change: "बदलें", fill: "जवाब दें", value_yes: "हाँ", value_no: "नहीं", mT: "रीडिंग डालिए", ask: "माँ से पूछिए" },
  en: { change: "Change", fill: "Answer", value_yes: "Yes", value_no: "No", mT: "Enter the value", ask: "Ask the mother" },
};

export type ReviewSave = (field: string, value: number | boolean, source: FindingSource) => Promise<void>;

export function ReviewFactRow({
  label,
  visit,
  save,
}: {
  label: string;
  visit: Visit;
  save: ReviewSave;
}) {
  const t = useT(S);
  const { lang } = useLang();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const rec = findingFor(visit.findings, label);
  const spec = NUMERIC[label];
  const unanswered = !rec;
  const f = FACTS[label];
  const hint = f?.by === "mother" && !spec ? (lang === "hi" ? f.askHi : f.askEn) : undefined;

  const answerBool = async (v: boolean) => {
    if (rec?.value === v) return;
    setBusy(true);
    try {
      await save(label, v, sourceFor(label));
    } catch {
      /* the screen shows the error */
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      data-testid={`review-${label}`}
      data-answered={unanswered ? "no" : "yes"}
      style={{ display: "flex", flexDirection: "column", gap: 10, padding: "14px 16px", borderRadius: 18, background: unanswered ? "#FFF3D6" : "#FFF8EC", border: unanswered ? "3px dashed #D99A2B" : "2px solid #F0E0C2" }}
    >
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12 }}>
        <span style={{ fontSize: 22, fontWeight: 700, flex: "1 1 220px" }}>{factLabel(label, lang)}</span>
        {rec && spec && (
          <span className="hd" style={{ fontSize: 36 }} data-testid={`val-${label}`}>
            {recordedText(label, rec.value as number)}
          </span>
        )}
        {rec && !spec && (
          <span className="hd" style={{ fontSize: 36 }} data-testid={`val-${label}`}>
            {rec.value ? t.value_yes : t.value_no}
          </span>
        )}
        {rec ? <SourceTag source={rec.source} /> : <UnansweredTag />}
        {spec && (
          <button type="button" className="btn sec" style={{ minHeight: 56 }} aria-label={`${rec ? t.change : t.fill}: ${factLabel(label, lang)}`} onClick={() => setOpen(true)}>
            {rec ? t.change : t.fill}
          </button>
        )}
      </div>
      {!spec && (
        <>
          {hint && !rec && (
            <div className="muted" lang={lang} style={{ fontSize: 18 }}>
              {t.ask}: {hint}
            </div>
          )}
          <ExamYesNo size="small" label={factLabel(label, lang)} value={rec?.value as boolean | undefined} onChange={answerBool} disabled={busy} />
        </>
      )}
      {open && spec && (
        <ExamReadingDialog
          title={t.mT}
          label={factLabel(label, lang)}
          spec={spec}
          allowDevice={label !== "breath_rate" && label !== "cough_days"}
          onClose={() => setOpen(false)}
          onSave={(v, src) => save(label, v, label === "cough_days" ? "CAREGIVER_ANSWER" : src)}
        />
      )}
    </div>
  );
}
