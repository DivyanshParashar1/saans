import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { MoDiagnosis, MoDisposition, Visit } from "../../api/types";
import { useLang } from "../../i18n";
import { arrived, Identity, useBoardText, useClock, waiting } from "./BoardParts";
import { DIAG } from "./BoardLabels";
import { handover } from "./Handover";

const DISP: Record<MoDisposition, { hi: string; en: string }> = {
  ADMITTED: { hi: "भर्ती किया", en: "Admitted" },
  TREATED_SENT_HOME: { hi: "इलाज करके घर भेजा", en: "Treated and sent home" },
  REFERRED_HIGHER: { hi: "बड़े अस्पताल भेजा", en: "Referred higher" },
  LEFT_AGAINST_ADVICE: { hi: "सलाह के बिना चले गए", en: "Left against advice" },
  OTHER: { hi: "अन्य", en: "Other" },
};

export function BoardDetail({ id, back }: { id: string; back: () => void }) {
  const t = useBoardText();
  const { lang } = useLang();
  const now = useClock();
  const [attempt, retry] = useState(0);
  const [visit, setVisit] = useState<Visit>();
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [diagnosis, setDiagnosis] = useState<MoDiagnosis | "">("");
  const [disposition, setDisposition] = useState<MoDisposition | "">("");
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState<"arrival" | "review" | "discard">();
  const dirty = !visit?.moReview && (diagnosis || disposition || note.trim());

  useEffect(() => {
    let active = true;
    api.getVisit(id).then(v => {
      if (!active) return;
      if (v.visitId !== id || !v.referral) return setFailed(true);
      setVisit(v);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [id, attempt]);

  function reload() {
    setVisit(undefined);
    setFailed(false);
    setSaveFailed(false);
    setConfirm(undefined);
    retry(n => n + 1);
  }

  async function save() {
    if (!visit || busy || !confirm || confirm === "discard") return;
    if (confirm === "arrival" && !waiting(visit)) return;
    if (confirm === "review" && (!arrived(visit) || visit.moReview || !diagnosis || !disposition)) return;
    setBusy(true);
    setConfirm(undefined);
    try {
      const next = confirm === "review" && diagnosis && disposition
        ? await api.moReview(id, { diagnosis, disposition, ...(note.trim() ? { note: note.trim() } : {}) }, visit.version)
        : await api.received(id, visit.version);
      if (next.visitId !== id || !next.referral) throw new Error("Invalid referral");
      setVisit({ ...next, display: next.display ?? visit.display });
    } catch {
      // The update might have committed before the connection failed. Reload before retrying.
      setSaveFailed(true);
    } finally {
      setBusy(false);
    }
  }

  const review = visit?.moReview;
  const details = visit && handover(visit, lang);
  const measurements = visit?.findings;
  return (
    <section className="board-stack board-detail">
      <div className="board-row board-spread">
        <h1>{t("रेफ़रल का विवरण","Referral details")}</h1>
        <button type="button" className="btn sec" disabled={busy || !!confirm} onClick={() => dirty ? setConfirm("discard") : back()}>
          {t("वापस","Back to board")}
        </button>
      </div>
      {!visit && !failed && <p role="status">{t("विवरण आ रहा है…","Loading referral…")}</p>}
      {(failed || saveFailed) && <>
        <p className="err" role="alert">{saveFailed
          ? t("सेव होने की पुष्टि नहीं हुई। फिर से लोड करके जाँचें।","Save not confirmed. Reload to check the record.")
          : t("विवरण नहीं मिला। फिर कोशिश करें।","Could not load referral. Try again.")}</p>
        <button type="button" className="btn sec" onClick={reload}>{t("फिर से लोड करें","Reload referral")}</button>
      </>}
      {visit && details && (
        <>
          <div className="card board-stack">
            <Identity row={visit} now={now} />
            <div className="board-row">
              <span>{t("साँस प्रति मिनट","Breaths/min")} · {measurements?.breathRate?.value ?? "—"}</span>
              <span>SpO₂ · {measurements?.spo2?.value ?? "—"}%</span>
              <span>{t("तापमान","Temperature")} · {measurements?.tempC?.value ?? "—"} °C</span>
              <span>{t("वज़न","Weight")} · {measurements?.weightKg?.value ?? "—"} {t("किलो","kg")}</span>
            </div>
            {details.reasons.length > 0 && <ul>{details.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
            {details.note && <>
              <h3>{t("डॉक्टर के लिए नोट","Referral note")}</h3>
              <div>{details.note}</div>
            </>}
          </div>
          {review ? (
            <div className="card board-stack" role="status">
              <h3>{t("दर्ज समीक्षा","Saved review")}</h3>
              <div>{DIAG[review.diagnosis]?.[lang] ?? review.diagnosis} · {DISP[review.disposition]?.[lang] ?? review.disposition}</div>
              {review.note && <div>{review.note}</div>}
            </div>
          ) : !confirm && !saveFailed && waiting(visit) ? (
            <button className="btn tl" type="button" disabled={busy} onClick={() => setConfirm("arrival")}>
              {t("बच्चा पहुँच गया","Mark received")}
            </button>
          ) : !confirm && !saveFailed && arrived(visit) ? (
            <form className="card board-stack" onSubmit={e => {
              e.preventDefault();
              if (diagnosis && disposition && !busy) setConfirm("review");
            }}>
              <label>{t("निदान","Diagnosis")}
                <select value={diagnosis} onChange={e => setDiagnosis(e.target.value as MoDiagnosis | "")} disabled={busy} required>
                  <option value="">{t("चुनें","Choose")}</option>
                  {Object.entries(DIAG).map(([key, text]) => <option key={key} value={key}>{text[lang]}</option>)}
                </select>
              </label>
              <label>{t("निर्णय","Disposition")}
                <select value={disposition} onChange={e => setDisposition(e.target.value as MoDisposition | "")} disabled={busy} required>
                  <option value="">{t("चुनें","Choose")}</option>
                  {Object.entries(DISP).map(([key, text]) => <option key={key} value={key}>{text[lang]}</option>)}
                </select>
              </label>
              <label>{t("नोट (वैकल्पिक)","Note (optional)")}
                <textarea rows={2} value={note} onChange={e => setNote(e.target.value)} disabled={busy} />
              </label>
              <button className="btn tl" type="submit" disabled={busy || !diagnosis || !disposition}>{t("समीक्षा भेजें","Submit review")}</button>
            </form>
          ) : null}
        </>
      )}
      {busy && <div role="status">{t("सेव हो रहा है…","Saving…")}</div>}
      {confirm && (
        <div className="card board-stack" role="group" aria-labelledby="confirm-title">
          <h3 id="confirm-title">{confirm === "discard" ? t("अधूरी समीक्षा हटाएँ?","Discard unsaved review?")
            : confirm === "arrival" ? t("बच्चे के पहुँचने की पुष्टि करें","Confirm arrival") : t("समीक्षा सेव करें?","Save review?")}</h3>
          {visit && <strong>{(lang === "hi" && visit.display?.childNameHi) || visit.display?.childName} · #{id.slice(-6)} · {visit.display?.toFacilityName}</strong>}
          {confirm === "review" && diagnosis && disposition && <div>{DIAG[diagnosis][lang]} · {DISP[disposition][lang]}<br />{note.trim()}</div>}
          {confirm !== "discard" && <div>{t("सेव करने के बाद इसे ऐप में नहीं बदल सकेंगे।","You cannot edit this after saving.")}</div>}
          <div className="board-row">
            <button type="button" className="btn sec" autoFocus onClick={() => setConfirm(undefined)}>{t("रद्द करें","Cancel")}</button>
            <button type="button" className="btn tl" onClick={confirm === "discard" ? back : save}>
              {confirm === "discard" ? t("हटाएँ","Discard") : t("सेव करें","Save")}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
