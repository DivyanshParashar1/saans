// 12 Referral slip (ui/Slip.dc.html): printable A4, black and white safe.
import { useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { api } from "../api/client";
import { ErrorBox, Layout } from "../components/Layout";
import { PATHS } from "../App";
import { useLang, useT } from "../i18n";
import { CLASS_INFO, factLabel } from "../labels";
import { useVisit } from "../useVisit";
import { useDrafts } from "../drafts";
import { pending } from "../visitSync";
import { familyInstructions, hasVerifiedSlip } from "./parts/verifiedSlip";
import { handover, unresolved } from "./parts/Handover";
import { SlipQr } from "./parts/SlipQr";
import type { Caregiver, Facility, Measured, Visit } from "../api/types";

/** Facility names by id, fetched once each; falls back to the id. */
function useFacilityNames(ids: (string | undefined)[]): Record<string, string> {
  const [names, setNames] = useState<Record<string, string>>({});
  const key = ids.filter(Boolean).join(",");
  useEffect(() => {
    for (const id of key.split(",").filter(Boolean))
      api.facility(id).then((f: Facility) => setNames((n) => ({ ...n, [id]: f.name })), () => {});
  }, [key]);
  return names;
}

/** The mother, fetched once; null until loaded or if the lookup fails (the slip then keeps its blank line). */
function useCaregiver(id?: string): Caregiver | null {
  const [c, setC] = useState<Caregiver | null>(null);
  useEffect(() => {
    let live = true;
    setC(null);
    if (id) api.caregiver(id).then((value) => { if (live) setC(value); }, () => {});
    return () => { live = false; };
  }, [id]);
  return c;
}

const TITLE: Record<string, string> = { SISTER: "Sister / सिस्टर", DR: "Dr / डॉ." };

/** "Sister Sunita / सुनीता" from the visit's display names. */
function referringWorker(visit: Visit): string {
  const d = visit.display;
  if (!d?.workerName) return visit.workerId;
  const title = d.workerTitle ? (TITLE[d.workerTitle] ?? "") : "";
  const en = `${title.split(" / ")[0]} ${d.workerName}`.trim();
  return d.workerNameHi ? `${en} / ${d.workerNameHi}` : en;
}

const S = {
  hi: {
    loading: "लोड हो रहा है...",
    toResult: "नतीजे पर वापस",
    print: "पर्ची छापें",
    hint: "यह A4 पर्ची है। छापने के लिए \"पर्ची छापें\" दबाइए।",
  },
  en: {
    loading: "Loading...",
    toResult: "Back to result",
    print: "Print slip",
    hint: "This is an A4 slip. Press \"Print slip\" to print it.",
  },
};

const PRINT_CSS = `
@page{size:A4;margin:12mm}
@media print{
  body,.page{background:#fff !important}
  .content{padding:0 !important;max-width:none !important}
  .slip{box-shadow:none !important;min-height:0 !important;padding:0 !important;max-width:none !important}
  .slip-class{background:#fff !important;color:#000 !important;border:3px solid #000 !important}
  .slip *{color:#000 !important;background:transparent !important}
  .slip a{text-decoration:none}
  .slip section{break-inside:avoid}
}`;

const h2: React.CSSProperties = { fontSize: 20, color: "#0B5555", borderBottom: "2px solid #D9C39A", paddingBottom: 4, margin: "0 0 8px" };
const lbl: React.CSSProperties = { fontSize: 16, color: "#4A3F33", fontWeight: 600 };
const val: React.CSSProperties = { fontSize: 18, fontWeight: 700 };

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      <span style={lbl}>{label}</span>
      <span style={val}>{children}</span>
    </div>
  );
}

function ageText(months: number) {
  if (months < 24) return `${months} months / महीने`;
  const y = Math.floor(months / 12);
  return `${y} years / साल${months % 12 ? ` ${months % 12} months` : ""}`;
}

const SEX: Record<string, string> = { M: "Male / लड़का", F: "Female / लड़की" };

function dateTime(iso?: string) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

const val2 = (m?: Measured, unit = "") => (m === undefined ? "—" : `${m.value}${unit}`);
const yesNo = (m?: Measured) => (m === undefined ? "—" : m.value ? "Yes / हाँ" : "No / नहीं");

export default function Slip() {
  const t = useT(S);
  const { lang } = useLang();
  const { visitId, visit, child, error, reload } = useVisit();
  const { drafts, broken } = useDrafts();
  const conflict = broken.includes(visitId) || (drafts[visitId] && pending(drafts[visitId]));
  const verified = !conflict && hasVerifiedSlip(visit?.assessment);
  const facNames = useFacilityNames(verified ? [visit?.facilityId, visit?.referral?.toFacilityId] : []);
  const mother = useCaregiver(verified ? visit?.caregiverId : undefined);

  if (error && !visit)
    return (
      <Layout>
        <ErrorBox error={error} />
      </Layout>
    );
  if (visit && (!visit.rules || !verified)) return <Navigate to={PATHS.result(visitId)} replace />;
  if (!visit || !visit.rules || !visit.assessment)
    return (
      <Layout>
        <p role="status">{t.loading}</p>
      </Layout>
    );

  const { rules, assessment, findings, referral } = visit;
  const info = CLASS_INFO[rules.riskClass];
  const family = familyInstructions(assessment, lang);
  const present = (group: Record<string, Measured<boolean>>, prefix: string) =>
    Object.entries(group)
      .filter(([, m]) => m.value === true)
      .map(([k]) => `${factLabel(`${prefix}.${k}`, "en")} / ${factLabel(`${prefix}.${k}`, "hi")}`);
  const signs = [...present(findings.dangerSigns, "danger_signs"), ...present(findings.redFlags, "red_flags"), ...present(findings.infantSigns, "infant_signs")];

  const refWorker = referringWorker(visit);
  const fromFac = visit.display?.fromFacilityName ?? facNames[visit.facilityId] ?? visit.facilityId;
  const toId = referral?.toFacilityId;
  const toFac = toId ? (visit.display?.toFacilityName ?? facNames[toId] ?? toId) : undefined;
  const { reasons, note } = handover(visit, "en");
  const routingIssue = visit.referralRouting === "UNRESOLVED" || (info.refer && !referral);
  const title = info.refer ? "Referral slip" : "Visit slip";
  const sex = child ? (SEX[child.sex] ?? child.sex) : "";

  return (
    <Layout wide>
      <style>{PRINT_CSS}</style>
      <div className="noprint" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 14 }}>
        <Link className="btn sec" to={PATHS.result(visitId)}>
          {t.toResult}
        </Link>
        <button type="button" className="btn pri" onClick={() => window.print()}>
          {t.print}
        </button>
        <span style={{ fontSize: 18, color: "#5C4B38" }}>{t.hint}</span>
      </div>

      <div className="noprint"><ErrorBox error={error} /></div>
      <article
        className="slip"
        aria-label={title}
        style={{ width: "100%", maxWidth: 794, minHeight: 1123, margin: "0 auto", background: "#fff", boxShadow: "0 4px 24px rgba(43,33,24,.18)", padding: "clamp(14px, 4vw, 44px)", boxSizing: "border-box", color: "#1B1B1B", display: "flex", flexDirection: "column", gap: 16, fontSize: 16, lineHeight: 1.5 }}
      >
        <header style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 12, borderBottom: "3px solid #0F6B6B", paddingBottom: 12 }}>
          <div>
            <div className="hd" style={{ fontSize: 26 }}>Saans · {title}</div>
            <div style={{ fontSize: 16, fontWeight: 600 }}>
              <span lang="hi">{info.refer ? "रेफ़रल पर्ची" : "जाँच पर्ची"}</span> · Child under 5 with cough
            </div>
          </div>
          <div className="slip-class hd" style={{ padding: "8px 16px", borderRadius: 14, background: info.bg, color: info.color, fontSize: 24, lineHeight: 1.1 }}>
            {info.en.toUpperCase()}
            <br />
            <span lang="hi" style={{ fontSize: 20 }}>
              {info.hi}
            </span>
          </div>
        </header>

        <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(200px,100%),1fr))", gap: "12px 20px" }}>
          <Field label="Child / बच्चा">{child ? `${child.name}, ${ageText(visit.ageMonths)}, ${sex}` : ageText(visit.ageMonths)}</Field>
          <Field label="Mother / माँ">
            {mother ? (
              <>
                {mother.name}
                {mother.nameHi ? ` / ${mother.nameHi}` : ""}
                <br />
                <span style={{ fontWeight: 600 }}>{mother.phone}</span>
              </>
            ) : (
              <span style={{ display: "inline-block", minWidth: 180, borderBottom: "2px solid #1B1B1B", height: 22 }} />
            )}
          </Field>
          <Field label="Centre / केंद्र">{`${fromFac} · ${refWorker}`}</Field>
          <Field label="Time / समय">{dateTime(referral?.referredAt ?? visit.startedAt)}</Field>
        </section>

        {routingIssue ? <div role="alert" style={{ border: "3px solid #7A3704", padding: 12, fontWeight: 700 }}>
          {unresolved.hi}<br/>{unresolved.en}
        </div> : referral && <section style={{ padding: "10px 14px", borderRadius: 14, background: "#F1F8F7" }}>
          <div style={lbl}>Referred to / किसके पास</div>
          <div className="hd" style={{ fontSize: 24 }}>{toFac ?? "—"}</div>
        </section>}
        {visit.followUp?.dueDate && <Field label="Follow-up / अगली जाँच">{visit.followUp.dueDate}</Field>}

        <section>
          <h2 style={h2}>Findings / जाँच</h2>
          <ul style={{ margin: 0, paddingLeft: 22, display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(300px,100%),1fr))", gap: "2px 24px" }}>
            <li>Age / उम्र: {ageText(visit.ageMonths)}</li>
            <li>Breaths / साँस: <b>{val2(findings.breathRate, " /min")}</b></li>
            <li>SpO2: <b>{val2(findings.spo2, " %")}</b></li>
            <li>Temperature / तापमान: {val2(findings.tempC, " °C")}</li>
            <li>Weight / वज़न: {val2(findings.weightKg, " kg")}</li>
            <li>Cough / खांसी: {val2(findings.coughDays, " days")}</li>
            <li>Chest indrawing / छाती धँसना: {yesNo(findings.chestIndrawing)}</li>
            <li>
              Danger signs present / खतरे के संकेत: <b>{signs.length ? signs.join("; ") : "None / कोई नहीं"}</b>
            </li>
          </ul>
        </section>

        <section>
          <h2 style={h2}>Classification and rules fired / नियम</h2>
          <div style={{ fontWeight: 800, fontSize: 20 }}>{info.en}</div>
          <ul style={{ margin: "4px 0 0", paddingLeft: 22 }}>
            {reasons.map((r) => (
              <li key={r}>
                {r}
              </li>
            ))}
          </ul>
          <div style={{ marginTop: 4, fontSize: 16 }}>Decision from India's child pneumonia protocol (rules), not from AI.</div>
        </section>

        <section>
          <h2 style={h2}>Note to the Medical Officer</h2>
          <p lang="en" style={{ margin: 0 }}>{note}</p>
        </section>

        <section style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "flex-start" }}>
          <div style={{ flex: "1 1 380px" }}>
            <h2 style={h2}>परिवार के लिए / For the family</h2>
            {family ? <ol lang={lang} style={{ margin: 0, paddingLeft: 22, fontSize: 18 }}>
              {[...family.family, ...family.care].map((l, i) => (
                <li key={i}>{l}</li>
              ))}
            </ol> : <p>English instructions unavailable. Select हिन्दी to print the saved Hindi instructions.</p>}
          </div>
          {family && <SlipQr outputs={visit.outputs} refresh={reload} language={lang} />}
        </section>

        <div style={{ marginTop: "auto", display: "flex", flexWrap: "wrap", gap: 24, alignItems: "flex-end", justifyContent: "space-between" }}>
          <div style={{ flex: "1 1 300px" }}>
            <div style={{ borderBottom: "2px solid #1B1B1B", height: 36 }} />
            <div style={{ fontSize: 16, fontWeight: 600 }}>Signature of health worker / हस्ताक्षर — {refWorker}</div>
          </div>
          <div role="note" style={{ flex: "1 1 300px", padding: "8px 12px", border: "2px solid #1B1B1B", borderRadius: 8, fontSize: 16, fontWeight: 700 }}>
            <span lang="hi">सिर्फ़ निर्णय में सहायता। अंतिम निर्णय स्वास्थ्यकर्मी या डॉक्टर का।</span>
            <br />
            <span lang="en">Decision support only. Final decision by the health worker or doctor.</span>
          </div>
        </div>
      </article>
    </Layout>
  );
}
