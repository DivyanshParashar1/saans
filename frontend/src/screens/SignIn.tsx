// 1 Sign-in (ui/Main.dc.html). Local dev: pick a demo worker. The shared demo uses normal phone and PIN sign-in.
import { useEffect, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { SignInError, AUTH_MODE } from "../api/cognito";
import { DEV_WORKERS, useAuth } from "../auth";
import { Didi } from "../components/Didi";
import { ErrorBox, Layout } from "../components/Layout";
import { PersonIcon } from "../components/icons";
import { useLang, useT } from "../i18n";
import { ArrowLeft, ArrowRight, CheckIcon, SignInKeypad } from "./parts/SignInKeypad";

const S = {
  hi: {
    title: "साइन इन करें",
    sub: "अपना मोबाइल नंबर और 4 अंकों का पिन डालिए।",
    phoneLbl: "आपका मोबाइल नंबर",
    pinLbl: "आपका पिन (4 अंक)",
    nextBtn: "आगे",
    editPhone: "नंबर बदलें",
    signIn: "साइन इन",
    nurse: "डेमो नर्स", doctor: "डेमो डॉक्टर", pin: "पिन",
    s1: "1. नंबर",
    s2: "2. पिन",
    didi: "नमस्ते! कृपया अपना फ़ोन नंबर और पिन डालिए।",
    didiPin: "अब अपना 4 अंकों का पिन डालिए।",
    ph: "—",
    clear: "सब मिटाएँ",
    del: "एक मिटाएँ",
    devTitle: "डेमो कर्मी चुनिए",
    devSub: "लोकल डेमो के लिए नीचे से साइन इन करें।",
    deployedNote: "फ़ोन + पिन से साइन-इन तैनात ऐप पर",
    signingIn: "साइन इन हो रहा है...",
    wrongPin: "नंबर या पिन ग़लत है। फिर से कोशिश कीजिए।",
    locked: "नंबर या पिन ग़लत है, या बहुत बार गलत डाला गया। थोड़ी देर बाद फिर कोशिश कीजिए।",
    network: "सर्वर तक नहीं पहुँच पा रहे। इंटरनेट देखिए।",
    failed: "साइन इन नहीं हो पाया। फिर कोशिश कीजिए।",
    expired: "आपका सत्र पूरा हो गया। कृपया फिर से साइन इन कीजिए।",
  },
  en: {
    title: "Sign in",
    sub: "Enter your mobile number and a 4-digit PIN.",
    phoneLbl: "Your mobile number",
    pinLbl: "Your PIN (4 digits)",
    nextBtn: "Next",
    editPhone: "Change number",
    signIn: "Sign in",
    nurse: "Demo nurse", doctor: "Demo doctor", pin: "PIN",
    s1: "1. Number",
    s2: "2. PIN",
    didi: "Namaste! Please enter your phone number and PIN.",
    didiPin: "Now enter your 4-digit PIN.",
    ph: "—",
    clear: "Clear all",
    del: "Delete one",
    devTitle: "Choose a demo worker",
    devSub: "Sign in below for the local demo.",
    deployedNote: "Phone + PIN sign-in on the deployed app",
    signingIn: "Signing in...",
    wrongPin: "Wrong number or PIN. Please try again.",
    locked: "Wrong number or PIN, or too many wrong tries. Wait a little and try again.",
    network: "Cannot reach the server. Check the internet connection.",
    failed: "Could not sign in. Please try again.",
    expired: "Your session ended. Please sign in again.",
  },
};

export default function SignIn() {
  const t = useT(S);
  const { lang } = useLang();
  const { me, signIn, signInPin, error, expired } = useAuth();
  const deployed = AUTH_MODE === "cognito";
  const navigate = useNavigate();
  const [stage, setStage] = useState<0 | 1>(0);
  const [phone, setPhone] = useState("");
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);

  useEffect(() => setErr(error), [error]);

  if (me) return <Navigate to={["MO","DOCTOR"].includes(me.worker.role) ? "/board" : "/find"} replace />;

  const go = async (id: string) => {
    setBusy(id);
    setErr(null);
    try {
      const m = await signIn(id);
      navigate(["MO","DOCTOR"].includes(m.worker.role) ? "/board" : "/find", { replace: true });
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(null);
    }
  };

  const submitPin = async () => {
    setBusy("pin");
    setErr(null);
    try {
      const m = await signInPin(phone, pin);
      navigate(["MO","DOCTOR"].includes(m.worker.role) ? "/board" : "/find", { replace: true });
    } catch (e) {
      setPin("");
      if (e instanceof SignInError) {
        const why = { WRONG_PIN: t.wrongPin, LOCKED: t.locked, NETWORK: t.network, ERROR: t.failed }[e.reason];
        setErr(new Error(why));
      } else setErr(e);
    } finally {
      setBusy(null);
    }
  };

  const setValue = (f: (s: string) => string) => (stage === 0 ? setPhone(f) : setPin(f));
  const phoneShow = phone ? phone.slice(0, 5) + (phone.length > 5 ? " " + phone.slice(5) : "") : t.ph;

  return (
    <Layout aside={<Didi line={stage === 0 ? t.didi : t.didiPin} autoSpeak={false} />}>
      <div>
        <h1 style={{ fontSize: 44 }}>{t.title}</h1>
        <p style={{ margin: "6px 0 0", color: "#5C4B38" }}>{t.sub}</p>
      </div>

      {deployed && expired && <div className="err" role="alert">{t.expired}</div>}
      {!deployed && (
      <section className="card" aria-label={t.devTitle} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div>
          <h2 style={{ fontSize: 30 }}>{t.devTitle}</h2>
          <div className="muted">{t.devSub}</div>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 14 }}>
          {DEV_WORKERS.map((w) => (
            <button key={w.id} type="button" className="btn tl" disabled={busy !== null} onClick={() => go(w.id)} style={{ flex: "1 1 260px" }}>
              <PersonIcon />
              <span>{busy === w.id ? t.signingIn : w[lang]}</span>
            </button>
          ))}
        </div>
        <ErrorBox error={err} />
      </section>
      )}

      <div className="card" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(360px,100%),1fr))", gap: 28, alignItems: "start" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          <div style={{ display: "flex", gap: 10 }}>
            <span className={`tag ${stage === 0 ? "" : "tg"}`}>{t.s1}</span>
            <span className={`tag ${stage === 1 ? "" : "tg"}`}>{t.s2}</span>
          </div>
          {!deployed && <span className="tag" style={{ alignSelf: "flex-start" }}>{t.deployedNote}</span>}
          {stage === 0 ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div style={{ fontWeight: 700, fontSize: 22 }}>{t.phoneLbl}</div>
              <div role="status" className="hd" style={{ fontSize: 52, letterSpacing: 2, minHeight: 84, display: "flex", alignItems: "center", padding: "0 20px", borderRadius: 20, background: "#FFF8EC", border: "3px solid #0F6B6B" }}>
                {phoneShow}
              </div>
              <button type="button" className="btn pri" disabled={phone.length < 10} onClick={() => setStage(1)}>
                <span>{t.nextBtn}</span>
                <ArrowRight />
              </button>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <div style={{ fontWeight: 700, fontSize: 22 }}>{t.pinLbl}</div>
              <div role="status" aria-label={`${pin.length} / 4`} style={{ display: "flex", gap: 18, padding: "14px 0" }}>
                {[0, 1, 2, 3].map((i) => (
                  <span key={i} style={{ width: 64, height: 64, borderRadius: "50%", border: "4px solid #0F6B6B", background: i < pin.length ? "#0F6B6B" : "#fff" }} />
                ))}
              </div>
              {deployed && <ErrorBox error={err} />}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 14 }}>
                <button type="button" className="btn sec" onClick={() => setStage(0)}>
                  <ArrowLeft size={24} />
                  <span>{t.editPhone}</span>
                </button>
                <button type="button" className="btn pri" disabled={!deployed || pin.length < 4 || busy !== null} onClick={submitPin}>
                  <CheckIcon />
                  <span>{busy === "pin" ? t.signingIn : t.signIn}</span>
                </button>
              </div>
            </div>
          )}
        </div>
        <SignInKeypad
          clearLabel={t.clear}
          delLabel={t.del}
          onDigit={(d) => setValue((s) => (s.length < (stage === 0 ? 10 : 4) ? s + d : s))}
          onBack={() => setValue((s) => s.slice(0, -1))}
          onClear={() => setValue(() => "")}
        />
      </div>
      {deployed && (
        <div className="demo-hint noprint">
          <span>{t.nurse} · 9811111111 · {t.pin} 1460</span>
          <span>{t.doctor} · 9822222222 · {t.pin} 4501</span>
        </div>
      )}
    </Layout>
  );
}
