// 3 Register a new child (ui/NewChild.dc.html), then consent, then start the visit.
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Caregiver, Child } from "../api/types";
import { PATHS } from "../App";
import { useAuth } from "../auth";
import { Didi, useSpeech } from "../components/Didi";
import { ErrorBox, Layout } from "../components/Layout";
import { SpeakerIcon } from "../components/icons";
import { useLang, useT } from "../i18n";
import { ageText } from "./parts/FindAge";
import { ArrowLeft, ArrowRight, CheckIcon, PlusIcon } from "./parts/SignInKeypad";

const S = {
  hi: {
    title: "नया बच्चा दर्ज करें",
    consentTitle: "माँ की सहमति",
    mom: "माँ का नाम",
    momPh: "जैसे: Kavita Devi",
    momHi: "माँ का नाम (हिन्दी में)",
    momHiPh: "जैसे: कविता देवी",
    phone: "माँ का मोबाइल नंबर",
    relation: "बच्चे से रिश्ता",
    MOTHER: "माँ",
    FATHER: "पिता",
    GRANDMOTHER: "दादी/नानी",
    OTHER: "कोई और",
    place: "गाँव और इलाका",
    village: "गाँव",
    block: "ब्लॉक",
    district: "ज़िला",
    state: "राज्य",
    existing: "माँ की प्रोफ़ाइल पहले से है",
    kid: "बच्चे का नाम",
    kidPh: "जैसे: Aarav",
    kidHi: "बच्चे का नाम (हिन्दी में)",
    kidHiPh: "जैसे: आरव",
    sex: "लिंग",
    M: "लड़का",
    F: "लड़की",
    sexOther: "अन्य",
    dob: "जन्म तारीख",
    modeDate: "तारीख डालें",
    modeAge: "उम्र (महीने) डालें",
    dobLbl: "जन्म तारीख",
    ageMonths: "उम्र (महीने)",
    est: "अनुमानित जन्म तारीख",
    age: "उम्र",
    plus: "बढ़ाएँ",
    minus: "घटाएँ",
    next: "आगे: सहमति",
    back: "पीछे",
    required: "ज़रूरी जानकारी भरिए: नंबर (10 अंक), माँ का नाम, बच्चे का नाम, लिंग और उम्र।",
    consentSub: "माँ को पढ़कर सुनाइए, फिर जो वह चाहे वही चुनिए।",
    readAloud: "ज़ोर से पढ़ें",
    careRecord: "इलाज का रिकॉर्ड रखना (ज़रूरी)",
    trainingUse: "सिस्टम सुधारने के लिए जानकारी का उपयोग",
    audioRecording: "आवाज़ की रिकॉर्डिंग रखना",
    followUpContact: "फ़ॉलो-अप के लिए फ़ोन करना",
    optional: "वैकल्पिक",
    method: "सहमति कैसे ली गई",
    VOICE_PICTURE: "बोलकर / चित्र दिखाकर",
    THUMBPRINT: "अंगूठे का निशान",
    SIGNATURE: "हस्ताक्षर",
    save: "सेव करें और आगे बढ़ें",
    saving: "सेव हो रहा है...",
    didi: "बच्चे का नाम और जन्म तारीख भरिए।",
    didiConsent: "माँ, कृपया सहमति सुनिए।",
    consentText:
      "नमस्ते। हम आपके बच्चे की साँस की जाँच करेंगे और इलाज का रिकॉर्ड रखेंगे। यह रिकॉर्ड सिर्फ़ आपके बच्चे की देखभाल के लिए है। नीचे जो आप चाहें वही चुनिए। आप कभी भी मना कर सकती हैं।",
  },
  en: {
    title: "Register new child",
    consentTitle: "Mother's consent",
    mom: "Mother's name",
    momPh: "e.g. Kavita Devi",
    momHi: "Mother's name (Hindi)",
    momHiPh: "e.g. कविता देवी",
    phone: "Mother's mobile number",
    relation: "Relation to the child",
    MOTHER: "Mother",
    FATHER: "Father",
    GRANDMOTHER: "Grandmother",
    OTHER: "Other",
    place: "Village and area",
    village: "Village",
    block: "Block",
    district: "District",
    state: "State",
    existing: "Mother's profile already exists",
    kid: "Child's name",
    kidPh: "e.g. Aarav",
    kidHi: "Child's name (Hindi)",
    kidHiPh: "e.g. आरव",
    sex: "Sex",
    M: "Boy",
    F: "Girl",
    sexOther: "Other",
    dob: "Date of birth",
    modeDate: "Enter date",
    modeAge: "Enter age (months)",
    dobLbl: "Date of birth",
    ageMonths: "Age (months)",
    est: "Estimated date of birth",
    age: "Age",
    plus: "Increase",
    minus: "Decrease",
    next: "Next: consent",
    back: "Back",
    required: "Fill in the required details: number (10 digits), mother's name, child's name, sex and age.",
    consentSub: "Read it to the mother, then choose only what she agrees to.",
    readAloud: "Read aloud",
    careRecord: "Keep a care record (required)",
    trainingUse: "Use the information to improve the system",
    audioRecording: "Keep the voice recording",
    followUpContact: "Call for follow-up",
    optional: "optional",
    method: "How consent was given",
    VOICE_PICTURE: "Spoken / picture shown",
    THUMBPRINT: "Thumbprint",
    SIGNATURE: "Signature",
    save: "Save and continue",
    saving: "Saving...",
    didi: "Fill in the child's name and date of birth.",
    didiConsent: "Mother, please listen to the consent.",
    consentText:
      "Namaste. We will check your child's breathing and keep a care record. The record is only for your child's care. Choose below only what you agree to. You can say no at any time.",
  },
};

const input: React.CSSProperties = {
  minHeight: 64,
  borderRadius: 16,
  border: "3px solid #D9C39A",
  padding: "0 18px",
  font: "600 26px Mukta,sans-serif",
  color: "#2B2118",
  width: "100%",
};
const lbl: React.CSSProperties = { fontWeight: 700, fontSize: 22 };
const col: React.CSSProperties = { display: "flex", flexDirection: "column", gap: 16 };

function Choice({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      style={{ minHeight: 60, borderRadius: 18, border: "3px solid #0F6B6B", background: on ? "#0F6B6B" : "#fff", color: on ? "#fff" : "#2B2118", padding: "6px 18px", font: "700 21px/1.2 Mukta,sans-serif", cursor: "pointer" }}
    >
      {children}
    </button>
  );
}

function isoMonthsAgo(months: number): string {
  const d = new Date();
  d.setMonth(d.getMonth() - months);
  return d.toISOString().slice(0, 10);
}

type Method = "VOICE_PICTURE" | "THUMBPRINT" | "SIGNATURE";
type Scope = "trainingUse" | "audioRecording" | "followUpContact";

export default function NewChild() {
  const t = useT(S);
  const { lang } = useLang();
  const { me } = useAuth();
  const navigate = useNavigate();
  const { say } = useSpeech();
  const state = (useLocation().state ?? {}) as { phone?: string; caregiver?: Caregiver };
  const existing = state.caregiver;

  const [step, setStep] = useState<"details" | "consent">("details");
  const [phone, setPhone] = useState((state.phone ?? "").replace(/\D/g, "").slice(-10));
  const [name, setName] = useState("");
  const [nameHi, setNameHi] = useState("");
  const [relation, setRelation] = useState("MOTHER");
  const [place, setPlace] = useState({
    village: "",
    block: me?.facility?.place?.block ?? "",
    district: me?.facility?.place?.district ?? "",
    state: me?.facility?.place?.state ?? "",
  });
  const [kid, setKid] = useState("");
  const [kidHi, setKidHi] = useState("");
  const [sex, setSex] = useState<"M" | "F" | "OTHER" | "">("");
  const [mode, setMode] = useState<"date" | "age">("age");
  const [dob, setDob] = useState("");
  const [months, setMonths] = useState(12);
  const [scopes, setScopes] = useState<Record<Scope, boolean>>({ trainingUse: false, audioRecording: false, followUpContact: false });
  const [method, setMethod] = useState<Method>("VOICE_PICTURE");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [formError, setFormError] = useState(false);
  // kept between retries so a failed later step does not create duplicates
  const made = useRef<{ caregiver?: Caregiver; child?: Child }>({});

  const dateOfBirth = mode === "date" ? dob : isoMonthsAgo(months);
  const estimated = mode === "age";

  useEffect(() => {
    if (step === "consent") say(t.consentText);
  }, [step, say, t.consentText]);

  const next = () => {
    const okMom = existing || (phone.length === 10 && name.trim());
    if (!okMom || !kid.trim() || !sex || !dateOfBirth) {
      setFormError(true);
      return;
    }
    setFormError(false);
    setStep("consent");
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const m = made.current;
      if (!m.caregiver) {
        m.caregiver =
          existing ??
          (await api.createCaregiver({
            phone,
            name: name.trim(),
            nameHi: nameHi.trim() || undefined,
            relation,
            place: Object.fromEntries(Object.entries(place).filter(([, v]) => v.trim())),
          }));
      }
      if (!m.child) {
        m.child = await api.createChild({
          caregiverId: m.caregiver.caregiverId,
          name: kid.trim(),
          nameHi: kidHi.trim() || undefined,
          sex: sex as "M" | "F" | "OTHER",
          dateOfBirth,
          dobEstimated: estimated,
        });
      }
      const consent = await api.createConsent({
        caregiverId: m.caregiver.caregiverId,
        childIds: [m.child.childId],
        scopes: { careRecord: true, ...scopes },
        version: "consent-v1",
        method,
        language: "hi",
      });
      const visit = await api.startVisit(m.child.childId, consent.consentId);
      navigate(PATHS.speak(visit.visitId));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const text = (id: string, label: string, value: string, set: (v: string) => void, ph?: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <>
      <label htmlFor={id} style={lbl}>
        {label}
      </label>
      <input id={id} type="text" placeholder={ph} value={value} onChange={(e) => set(e.target.value)} style={input} {...props} />
    </>
  );

  const scopeRows: Scope[] = ["trainingUse", "audioRecording", "followUpContact"];

  return (
    <Layout aside={<Didi line={step === "details" ? t.didi : t.didiConsent} autoSpeak={false} />}>
      <h1 style={{ fontSize: 44 }}>{step === "details" ? t.title : t.consentTitle}</h1>
      {step === "details" && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(400px,100%),1fr))", gap: 24, alignItems: "start" }}>
          <section className="card" style={col}>
            {existing ? (
              <div role="status" className="tag tg" style={{ alignSelf: "flex-start", fontSize: 20, minHeight: 40 }}>
                {t.existing}: {lang === "hi" ? (existing.nameHi ?? existing.name) : existing.name}
              </div>
            ) : (
              <>
                {text("nc-phone", t.phone, phone, (v) => setPhone(v.replace(/\D/g, "").slice(0, 10)), undefined, { type: "tel", inputMode: "numeric" })}
                {text("nc-mom", t.mom, name, setName, t.momPh)}
                {text("nc-momhi", t.momHi, nameHi, setNameHi, t.momHiPh, { lang: "hi" })}
                <div style={lbl} id="nc-rel">
                  {t.relation}
                </div>
                <div role="group" aria-labelledby="nc-rel" style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
                  {(["MOTHER", "FATHER", "GRANDMOTHER", "OTHER"] as const).map((r) => (
                    <Choice key={r} on={relation === r} onClick={() => setRelation(r)}>
                      {t[r]}
                    </Choice>
                  ))}
                </div>
                <div style={lbl}>{t.place}</div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 12 }}>
                  {(["village", "block", "district", "state"] as const).map((k) => (
                    <div key={k} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      <label htmlFor={`nc-${k}`} style={{ fontSize: 18, fontWeight: 600, color: "#5C4B38" }}>
                        {t[k]}
                      </label>
                      <input id={`nc-${k}`} type="text" value={place[k]} onChange={(e) => setPlace({ ...place, [k]: e.target.value })} style={{ ...input, minHeight: 56, fontSize: 22 }} />
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>

          <section className="card" style={col}>
            {text("nc-kid", t.kid, kid, setKid, t.kidPh)}
            {text("nc-kidhi", t.kidHi, kidHi, setKidHi, t.kidHiPh, { lang: "hi" })}
            <div style={lbl} id="nc-sex">
              {t.sex}
            </div>
            <div role="group" aria-labelledby="nc-sex" style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
              {(["M", "F", "OTHER"] as const).map((x) => (
                <Choice key={x} on={sex === x} onClick={() => setSex(x)}>
                  {x === "OTHER" ? t.sexOther : t[x]}
                </Choice>
              ))}
            </div>
            <div style={lbl} id="nc-dob">
              {t.dob}
            </div>
            <div role="group" aria-labelledby="nc-dob" style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
              <Choice on={mode === "age"} onClick={() => setMode("age")}>
                {t.modeAge}
              </Choice>
              <Choice on={mode === "date"} onClick={() => setMode("date")}>
                {t.modeDate}
              </Choice>
            </div>
            {mode === "date" ? (
              <>
                <label htmlFor="nc-date" style={lbl}>
                  {t.dobLbl}
                </label>
                <input id="nc-date" type="date" max={new Date().toISOString().slice(0, 10)} value={dob} onChange={(e) => setDob(e.target.value)} style={input} />
              </>
            ) : (
              <div role="group" aria-label={t.ageMonths} style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <button type="button" className="key" aria-label={`${t.minus} ${t.ageMonths}`} style={{ width: 80 }} onClick={() => setMonths((m) => Math.max(0, m - 1))}>
                  −
                </button>
                <label htmlFor="nc-months" className="sr-only">
                  {t.ageMonths}
                </label>
                <input id="nc-months" type="number" min={0} max={216} inputMode="numeric" value={months} onChange={(e) => setMonths(Math.max(0, Math.min(216, Number(e.target.value) || 0)))} style={{ ...input, width: 120, textAlign: "center", fontSize: 34 }} />
                <button type="button" className="key" aria-label={`${t.plus} ${t.ageMonths}`} style={{ width: 80 }} onClick={() => setMonths((m) => Math.min(216, m + 1))}>
                  <PlusIcon />
                </button>
              </div>
            )}
            {dateOfBirth && (
              <div className="tag tg" style={{ alignSelf: "flex-start", fontSize: 20, minHeight: 40 }}>
                {t.age}: {ageText(dateOfBirth, lang)}
                {estimated ? ` (${t.est}: ${dateOfBirth})` : ""}
              </div>
            )}
          </section>
        </div>
      )}

      {step === "details" && formError && (
        <div className="err" role="alert">
          {t.required}
        </div>
      )}

      {step === "consent" && (
        <section className="card" style={col}>
          <p lang="hi" style={{ margin: 0, fontSize: 24, lineHeight: 1.5 }}>
            {S.hi.consentText}
          </p>
          {lang === "en" && <p style={{ margin: 0, color: "#5C4B38" }}>{S.en.consentText}</p>}
          <div className="muted">{t.consentSub}</div>
          <button type="button" className="btn sec" style={{ alignSelf: "flex-start" }} onClick={() => say(S.hi.consentText)}>
            <SpeakerIcon />
            <span>{t.readAloud}</span>
          </button>
          <div role="group" aria-label={t.consentTitle} style={col}>
            <label style={{ display: "flex", alignItems: "center", gap: 14, minHeight: 64, fontWeight: 700, fontSize: 22 }}>
              <input type="checkbox" checked disabled style={{ width: 30, height: 30 }} />
              <span>{t.careRecord}</span>
            </label>
            {scopeRows.map((k) => (
              <label key={k} style={{ display: "flex", alignItems: "center", gap: 14, minHeight: 64, fontWeight: 700, fontSize: 22 }}>
                <input type="checkbox" checked={scopes[k]} onChange={(e) => setScopes({ ...scopes, [k]: e.target.checked })} style={{ width: 30, height: 30 }} />
                <span>
                  {t[k]} <span className="tag">{t.optional}</span>
                </span>
              </label>
            ))}
          </div>
          <div style={lbl} id="nc-method">
            {t.method}
          </div>
          <div role="group" aria-labelledby="nc-method" style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
            {(["VOICE_PICTURE", "THUMBPRINT", "SIGNATURE"] as const).map((m) => (
              <Choice key={m} on={method === m} onClick={() => setMethod(m)}>
                {t[m]}
              </Choice>
            ))}
          </div>
        </section>
      )}

      <ErrorBox error={error} />
      <div className="navrow">
        {step === "consent" ? (
          <button type="button" className="btn sec" onClick={() => setStep("details")} disabled={busy}>
            <ArrowLeft />
            <span>{t.back}</span>
          </button>
        ) : (
          <button type="button" className="btn sec" onClick={() => navigate(PATHS.find, { state: { phone } })}>
            <ArrowLeft />
            <span>{t.back}</span>
          </button>
        )}
        {step === "details" ? (
          <button type="button" className="btn pri" onClick={next}>
            <span>{t.next}</span>
            <ArrowRight />
          </button>
        ) : (
          <button type="button" className="btn pri" onClick={save} disabled={busy}>
            <CheckIcon />
            <span>{busy ? t.saving : t.save}</span>
          </button>
        )}
      </div>
    </Layout>
  );
}
