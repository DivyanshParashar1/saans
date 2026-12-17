// 2 Find the child (ui/Home.dc.html): mother's phone, then pick the child and start the check.
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Caregiver, Child, FamilyMatch } from "../api/types";
import { PATHS } from "../App";
import { useAuth } from "../auth";
import { Didi } from "../components/Didi";
import { ErrorBox, Layout } from "../components/Layout";
import { PersonIcon } from "../components/icons";
import { CLASS_INFO } from "../labels";
import { fmt, useLang, useT } from "../i18n";
import { ageText } from "./parts/FindAge";
import { ArrowRight, PlusIcon, SignInKeypad } from "./parts/SignInKeypad";

const S = {
  hi: {
    greet: "नमस्ते, {name}",
    sub: "माँ का मोबाइल नंबर डालिए, फिर बच्चे को चुनिए।",
    phoneLbl: "माँ का मोबाइल नंबर",
    find: "खोजें",
    finding: "खोज रहे हैं...",
    ph: "10 अंक",
    empty: "नंबर खोजने पर माँ और बच्चों की सूची यहाँ दिखेगी।",
    motherSub: "माँ · {n} बच्चे · प्रोफ़ाइल मिल गई",
    pick: "{name} जी, अपने बच्चे को छुइए",
    start: "जाँच शुरू करें",
    starting: "शुरू हो रहा है...",
    reg: "नया बच्चा दर्ज करें",
    none: "इस नंबर पर कोई प्रोफ़ाइल नहीं मिली। नया बच्चा दर्ज करें।",
    visits: "{n} बार आए",
    firstVisit: "पहली बार",
    lastVisit: "पिछली जाँच: {date}",
    clear: "सब मिटाएँ",
    del: "एक मिटाएँ",
    didi: "माँ का मोबाइल नंबर डालिए, फिर 'खोजें' दबाइए।",
    didiFound: "{name} जी, कृपया अपने बच्चे को छुइए।",
    didiNone: "यह नंबर नहीं मिला। नया बच्चा दर्ज किया जा सकता है।",
    mother: "माँ",
  },
  en: {
    greet: "Namaste, {name}",
    sub: "Enter the mother's mobile number, then choose the child.",
    phoneLbl: "Mother's mobile number",
    find: "Find",
    finding: "Searching...",
    ph: "10 digits",
    empty: "After you search, the mother and her children will appear here.",
    motherSub: "Mother · {n} children · profile found",
    pick: "{name} ji, please tap your child",
    start: "Start check",
    starting: "Starting...",
    reg: "Register new child",
    none: "No profile found for this number. Register a new child.",
    visits: "{n} visits",
    firstVisit: "First visit",
    lastVisit: "Last check: {date}",
    clear: "Clear all",
    del: "Delete one",
    didi: "Enter the mother's mobile number, then press Find.",
    didiFound: "{name} ji, please tap your child.",
    didiNone: "This number was not found. You can register a new child.",
    mother: "Mother",
  },
};

export default function FindChild() {
  const t = useT(S);
  const { lang } = useLang();
  const { me } = useAuth();
  const navigate = useNavigate();
  const loc = useLocation();
  const [phone, setPhone] = useState<string>((loc.state as { phone?: string } | null)?.phone ?? "");
  const [results, setResults] = useState<FamilyMatch[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const digits = (s: string) => s.replace(/\D/g, "").slice(0, 10);
  const edit = (f: (s: string) => string) => {
    setPhone((p) => f(p));
    setResults(null);
  };
  const phoneShow = phone.length > 5 ? phone.slice(0, 5) + " " + phone.slice(5) : phone;

  const find = async () => {
    setBusy(true);
    setError(null);
    try {
      setResults(await api.findChildren(phone));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const start = async (cg: Caregiver, child: Child) => {
    setStarting(child.childId);
    setError(null);
    try {
      const visit = await api.startVisit(child.childId, cg.activeConsentId);
      navigate(PATHS.speak(visit.visitId));
    } catch (e) {
      setError(e);
      setStarting(null);
    }
  };

  const register = () => navigate(PATHS.newChild, { state: { phone, caregiver: results?.[0]?.caregiver } });

  const first = results?.[0];
  const cgName = (c: Caregiver) => (lang === "hi" ? (c.nameHi ?? c.name) : c.name);
  const didiLine = !results ? t.didi : first ? fmt(t.didiFound, { name: cgName(first.caregiver) }) : t.didiNone;
  const workerFirst = me ? (lang === "hi" ? (me.worker.nameHi ?? me.worker.name) : me.worker.name) : "";
  const title = fmt(t.greet, { name: me ? `${me.worker.title === "SISTER" ? (lang === "hi" ? "सिस्टर " : "Sister ") : ""}${workerFirst}` : "" }).trim();

  return (
    <Layout aside={<Didi line={didiLine} autoSpeak={!!results} />}>
      <div>
        <h1 style={{ fontSize: 44 }}>{title}</h1>
        <p style={{ margin: "6px 0 0", color: "#5C4B38" }}>{t.sub}</p>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(380px,100%),1fr))", gap: 24, alignItems: "start" }}>
        <section className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <label htmlFor="find-phone" style={{ fontWeight: 700, fontSize: 22 }}>
            {t.phoneLbl}
          </label>
          <input
            id="find-phone"
            className="hd"
            type="tel"
            inputMode="numeric"
            autoComplete="off"
            value={phoneShow}
            placeholder={t.ph}
            onChange={(e) => edit(() => digits(e.target.value))}
            onKeyDown={(e) => e.key === "Enter" && phone.length === 10 && find()}
            style={{ fontSize: 44, letterSpacing: 2, minHeight: 72, padding: "0 20px", borderRadius: 20, background: "#FFF8EC", border: "3px solid #0F6B6B", width: "100%", color: "#2B2118" }}
          />
          <SignInKeypad
            clearLabel={t.clear}
            delLabel={t.del}
            onDigit={(d) => edit((s) => (s.length < 10 ? s + d : s))}
            onBack={() => edit((s) => s.slice(0, -1))}
            onClear={() => edit(() => "")}
          />
          <button type="button" className="btn pri" disabled={phone.length < 10 || busy} onClick={find}>
            <PersonIcon />
            <span>{busy ? t.finding : t.find}</span>
          </button>
        </section>

        <section className="card" style={{ display: "flex", flexDirection: "column", gap: 16 }} aria-label={t.mother}>
          <ErrorBox error={error} />
          {!results && (
            <div style={{ display: "flex", alignItems: "center", gap: 14, minHeight: 200, color: "#5C4B38", fontSize: 22 }}>
              <PersonIcon />
              <span>{t.empty}</span>
            </div>
          )}
          {results && results.length === 0 && (
            <div role="status" style={{ minHeight: 120, color: "#5C4B38", fontSize: 22 }}>
              {t.none}
            </div>
          )}
          {results?.map(({ caregiver, children }) => (
            <div key={caregiver.caregiverId} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <h2 style={{ fontSize: 34 }}>{cgName(caregiver)}</h2>
                <div style={{ color: "#0B5555", fontWeight: 700 }}>{fmt(t.motherSub, { n: children.length })}</div>
              </div>
              <div className="hd" style={{ fontSize: 26 }}>
                {fmt(t.pick, { name: cgName(caregiver) })}
              </div>
              {children.map((c) => {
                const h = c.historySummary;
                const name = lang === "hi" ? (c.nameHi ?? c.name) : c.name;
                const cls = h?.lastRiskClass ? CLASS_INFO[h.lastRiskClass] : null;
                return (
                  <div key={c.childId} className="card" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 18, minHeight: 112, border: "3px solid #0F6B6B" }}>
                    <span className="hd" aria-hidden="true" style={{ width: 76, height: 76, borderRadius: "50%", background: "#FFE7C2", color: "#7A3704", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 34, flex: "none" }}>
                      {[...name][0]}
                    </span>
                    <span style={{ flex: "1 1 200px", display: "flex", flexDirection: "column", gap: 4 }}>
                      <span className="hd" style={{ fontSize: 36 }}>
                        {name}
                      </span>
                      <span style={{ fontSize: 22, fontWeight: 600 }}>
                        {ageText(c.dateOfBirth, lang)}
                        {c.dobEstimated ? " ~" : ""}
                      </span>
                      <span style={{ display: "flex", flexWrap: "wrap", gap: 8, fontSize: 18 }}>
                        <span className="tag">{h && h.visitCount > 0 ? fmt(t.visits, { n: h.visitCount }) : t.firstVisit}</span>
                        {h?.lastVisitDate && <span className="tag tg">{fmt(t.lastVisit, { date: h.lastVisitDate })}</span>}
                        {cls && <span className="tag" style={{ background: cls.bg, color: cls.color }}>{cls[lang]}</span>}
                      </span>
                    </span>
                    <button type="button" className="btn tl" disabled={starting !== null} onClick={() => start(caregiver, c)} aria-label={`${t.start}: ${name}`}>
                      <span>{starting === c.childId ? t.starting : t.start}</span>
                      <ArrowRight />
                    </button>
                  </div>
                );
              })}
            </div>
          ))}
          <button type="button" className="btn sec" style={{ marginTop: "auto" }} onClick={register}>
            <PlusIcon />
            <span>{t.reg}</span>
          </button>
        </section>
      </div>
    </Layout>
  );
}
