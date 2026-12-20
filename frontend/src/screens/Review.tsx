// 9 Review: every fact with its value and source, unanswered ones highlighted, then "Check" (ui/Review.dc.html).
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useConfirmed } from "./parts/useConfirmed";
import type { FindingSource } from "../api/types";
import { Didi } from "../components/Didi";
import { ErrorBox, Layout } from "../components/Layout";
import { fmt, useLang, useT } from "../i18n";
import { factLabel, findingFor } from "../labels";
import { PATHS } from "../App";
import { childName, useVisit } from "../useVisit";
import { factGroups } from "./parts/ExamParts";
import { ReviewFactRow } from "./parts/ReviewParts";

const S = {
  hi: {
    title: "सारी जाँच देख लीजिए",
    sub: "किसी भी जवाब को यहीं बदल सकते हैं। पीले डिब्बे अभी खाली हैं।",
    check: "जाँचें",
    checking: "जाँच हो रही है...",
    back: "पीछे",
    loading: "लोड हो रहा है...",
    didi: "{name} की सारी जाँच देख लीजिए, फिर \"जाँचें\" दबाइए।",
    g_measure: "माप",
    g_cough: "खांसी",
    g_chest: "छाती का धँसना",
    g_danger: "ख़तरे के चिह्न",
    g_red: "गंभीर चेतावनी के संकेत",
    g_infant: "2 महीने से छोटे बच्चे के चिह्न",
    missingTitle: "ये जवाब अभी बाकी हैं",
    missingSub: "जाँच के लिए इन सबका जवाब चाहिए। यहीं जवाब दीजिए, फिर दोबारा \"जाँचें\" दबाइए।",
    allAnswered: "सब जवाब मिल गए। अब \"जाँचें\" दबाइए।",
    unansweredN: "{n} जवाब बाकी",
    undTitle: "दीदी ने क्या समझा",
    undSub: "माँ ने बातचीत में इनकी पुष्टि की।",
    days: "दिन",
    yes: "हाँ",
    no: "नहीं",
  },
  en: {
    title: "Check all findings",
    sub: "You can change any answer here. Yellow boxes are still empty.",
    check: "Check",
    checking: "Checking...",
    back: "Back",
    loading: "Loading...",
    didi: "Look over all of {name}'s findings, then press \"Check\".",
    g_measure: "Measurements",
    g_cough: "Cough",
    g_chest: "Chest indrawing",
    g_danger: "Danger signs",
    g_red: "Red flags",
    g_infant: "Signs for a child under 2 months",
    missingTitle: "These answers are still missing",
    missingSub: "The check needs every one of these. Answer them here, then press \"Check\" again.",
    allAnswered: "All answered. Now press \"Check\".",
    unansweredN: "{n} still to answer",
    undTitle: "What Didi understood",
    undSub: "The mother confirmed these in the conversation.",
    days: "days",
    yes: "yes",
    no: "no",
  },
};

export default function Review() {
  const t = useT(S);
  const { lang } = useLang();
  const nav = useNavigate();
  const { visitId, visit, setVisit, child, error, saveFinding, sync, reload } = useVisit();
  const [err, setErr] = useState<unknown>(null);
  const [missing, setMissing] = useState<string[] | null>(null);
  const missingRef = useRef<HTMLElement>(null);
  // The Check button is at the bottom: bring the refused list into view so the worker sees it.
  useEffect(() => {
    if (!missing) return;
    missingRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    missingRef.current?.focus?.({ preventScroll: true });
  }, [missing]);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const confirmed = useConfirmed(visit).filter((s) => s.decidedBy === "caregiver:readback");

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
  const save = async (field: string, value: number | boolean, source: FindingSource) => {
    setSaving(true);
    try {
      setVisit(await saveFinding(field, value, source));
      setMissing((fields) => fields?.filter((key) => key !== field) ?? null);
      setErr(null);
    } catch (e) {
      setErr(e);
      throw e;
    } finally { setSaving(false); }
  };

  const check = async () => {
    setBusy(true);
    setErr(null);
    try {
      const synced = await sync(true);
      const v = await api.assess(visitId, synced.version);
      setVisit(v);
      nav(PATHS.result(visitId));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await reload();
      setErr(e);
      setMissing(e instanceof ApiError && e.missing.length ? e.missing : null);
    } finally {
      setBusy(false);
    }
  };

  const groups = factGroups(visit.ageMonths);
  const shown = new Set(groups.flatMap((g) => g.keys));
  const unanswered = [...shown].filter((k) => !findingFor(visit.findings, k));
  // A stored reading from an older app can itself be invalid. Keep it visible until corrected.
  const stillMissing = missing ?? [];

  return (
    <Layout aside={<Didi line={fmt(t.didi, { name })} />}>
      <div>
        <h1 style={{ fontSize: 44 }}>{t.title}</h1>
        <p style={{ margin: "6px 0 0" }} className="muted">
          {t.sub}
        </p>
        {unanswered.length > 0 && (
          <span role="status" className="tag" style={{ marginTop: 10, background: "#FFE0A8", color: "#6B3000", fontSize: 18 }} data-testid="unanswered-count">
            {fmt(t.unansweredN, { n: unanswered.length })}
          </span>
        )}
      </div>
      <ErrorBox error={err} />
      {confirmed.length > 0 && (
        <section className="card" aria-label={t.undTitle} data-testid="didi-understood" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <h2 style={{ fontSize: 28 }}>{t.undTitle}</h2>
          <p style={{ margin: 0 }} className="muted">
            {t.undSub}
          </p>
          <ul style={{ margin: 0, paddingLeft: 24, display: "flex", flexDirection: "column", gap: 6, fontSize: 22, fontWeight: 600 }}>
            {confirmed.map((s) => (
              <li key={s.eventId}>
                {factLabel(s.label, lang)}: {typeof s.value === "number" ? `${s.value} ${t.days}` : s.value ? t.yes : t.no}
                {s.quote && <span className="muted"> — “{s.quote}”</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <fieldset disabled={saving || busy} style={{ display: "grid", gap: 16, minWidth: 0, padding: 0, border: 0, margin: 0 }}>
        {missing && (
          <section ref={missingRef} tabIndex={-1} className="card" role="region" aria-label={t.missingTitle} style={{ display: "flex", flexDirection: "column", gap: 14, border: "3px solid #D99A2B", background: "#FFFBF0" }}>
            <h2 style={{ fontSize: 28 }}>{t.missingTitle}</h2>
            <p style={{ margin: 0 }} className="muted">
              {stillMissing.length ? t.missingSub : t.allAnswered}
            </p>
            {stillMissing.map((k) => (
              <ReviewFactRow key={k} label={k} visit={visit} save={save} />
            ))}
          </section>
        )}
        {groups.map((g) => (
          <section key={g.id} className="card" aria-label={t[`g_${g.id}`]} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <h2 style={{ fontSize: 28 }}>{t[`g_${g.id}`]}</h2>
            {g.keys.filter((k) => !stillMissing.includes(k)).map((k) => (
              <ReviewFactRow key={k} label={k} visit={visit} save={save} />
            ))}
          </section>
        ))}
      </fieldset>
      <div className="navrow">
        <Link className="btn sec" to={PATHS.exam(visitId, "ask")}>
          <svg aria-hidden="true" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M19 12H5M11 6l-6 6 6 6" />
          </svg>
          <span>{t.back}</span>
        </Link>
        <button type="button" className="btn pri" style={{ minHeight: 76, fontSize: 30, padding: "0 48px" }} disabled={busy || saving} onClick={check}>
          <span>{busy ? t.checking : t.check}</span>
        </button>
      </div>
    </Layout>
  );
}
