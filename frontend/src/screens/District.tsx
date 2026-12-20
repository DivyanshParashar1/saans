import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { DistrictReport, RiskClass } from "../api/types";
import { Layout } from "../components/Layout";
import { useLang } from "../i18n";
import { CLASS_INFO } from "../labels";
import { useBoardText } from "./parts/BoardParts";

function Stat({ label, children, warn }: { label: string; children: ReactNode; warn?: boolean }) {
  return <div className="board-row board-spread district-stat">
    <span>{label}</span><strong className={warn ? "board-wait" : ""}>{children}</strong>
  </div>;
}

function Share({ label, referrals, visits }: { label: string; referrals?: number; visits: number }) {
  const t = useBoardText();
  let text = t("उपलब्ध नहीं","Unavailable");
  if (visits === 0) text = t("कोई जाँच नहीं","No visits");
  else if (referrals != null && referrals >= 0 && referrals <= visits) {
    text = referrals + " / " + visits + " · " + (100 * referrals / visits).toFixed(1) + "%";
  }
  return <Stat label={label}>{text}</Stat>;
}

function Daily({ trend, referralLabel }: Pick<DistrictReport, "trend"> & { referralLabel: string }) {
  const t = useBoardText();
  const max = Math.max(0, ...trend.map(day => day.visits));
  if (!trend.length) return null;
  return (
    <section className="card board-stack">
      <h2>{t("हर दिन की जाँचें","Daily visits")}</h2>
      <div className="board-row">
        <strong className="board-status">{t("जाँचें","Visits")}</strong>
        <strong className="board-wait">{referralLabel}</strong>
      </div>
      <div className="district-chart" aria-hidden="true">
        {trend.map(row => (
          <div key={row.date}>
            <div style={{ height: (100 * row.visits / (max || 1)) + "%" }} />
            <div style={{ height: (100 * row.referrals / (max || 1)) + "%" }} />
          </div>
        ))}
      </div>
      <div className="board-row board-spread"><span>{trend[0].date}</span><span>{trend.at(-1)?.date}</span></div>
      <Stat label={t("एक दिन में सबसे अधिक जाँचें","Peak daily visits")}>{max}</Stat>
      <details>
        <summary>{t("दिनवार आँकड़े","Daily counts")}</summary>
        <table>
          <thead><tr><th>{t("तारीख","Date")}</th><th>{t("जाँचें","Visits")}</th><th>{referralLabel}</th></tr></thead>
          <tbody>{trend.map(day => <tr key={day.date}><th scope="row">{day.date}</th><td>{day.visits}</td><td>{day.referrals}</td></tr>)}</tbody>
        </table>
      </details>
    </section>
  );
}

function Villages({ report }: { report: DistrictReport }) {
  const t = useBoardText();
  const [all, setAll] = useState(false);
  const villages = report.villages.filter(v => v.children >= 5).slice(0, 10);
  return (
    <section className="card board-stack">
      <h2>{t("गाँव के अनुसार जाँचें","Visits by village")}</h2>
      <span>{t("इन जाँचों से संक्रमण का फैलाव तय नहीं किया जा सकता।","Recorded visits alone cannot establish disease spread.")}</span>
      <span className="muted">{t("कम से कम 5 अलग बच्चों वाले गाँवों में से बच्चों की संख्या के अनुसार पहले 10 गाँव दिखते हैं।",
        "Up to 10 villages ranked by distinct children. Groups with fewer than 5 children are hidden.")}</span>
      {villages.length > 0 && <>
        <strong>{t("गाँव · जाँचें / बच्चे","Village · visits / children")}</strong>
        {villages.slice(0, all ? 10 : 5).map(v => <div key={v.name}>
          <Stat label={v.name}>{v.visits} / {v.children}</Stat>
          <progress aria-hidden="true" max={report.visits} value={v.visits} />
        </div>)}
      </>}
      {villages.length > 5 && <button type="button" className="btn sec" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? t("कम दिखाएँ","Show fewer") : t("और गाँव देखें","Show more villages")}
      </button>}
      {report.unmappedVisits > 0 && <Stat label={t("गाँव अलग से नहीं दिखाया गया","Visits without a listed village")}>{report.unmappedVisits}</Stat>}
    </section>
  );
}

function Report({ days }: { days: 7 | 30 }) {
  const t = useBoardText();
  const { lang } = useLang();
  const [data, setData] = useState<DistrictReport>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    api.district(days).then(report => {
      if (!active) return;
      if (report.days !== days) return setFailed(true);
      setData(report);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [days]);

  if (failed) return <p className="err" role="alert">{t("रिपोर्ट नहीं मिली। ताज़ा करके फिर कोशिश करें।","Report unavailable. Refresh to retry.")}</p>;
  if (!data) return <p role="status">{t("रिपोर्ट आ रही है…","Loading report…")}</p>;
  const change = data.visits - data.previousVisits;
  const referralLabel = data.unresolved == null
    ? t("दर्ज रेफ़रल","Recorded referrals") : t("रेफ़रल की ज़रूरत","Referrals indicated");
  return (
    <>
      <section className="card board-stack">
        <h2>{data.district}, {data.state}</h2>
        <strong>{data.startDate} – {data.endDate} · IST</strong>
        <span className="muted">{t("आज की गिनती जारी है।","Today’s counts are still incomplete.")}</span>
        <Stat label={t("पूरी हुई जाँचें","Assessed visits")}>{data.visits}</Stat>
        <Stat label={t("अलग-अलग बच्चे","Distinct children")}>{data.children}</Stat>
        <Stat label={t("जाँच दर्ज करने वाले केंद्र","Sites with visits")}>{data.reportingFacilities} / {data.facilityCount}</Stat>
        <Stat label={t("इससे पहले के दिनों में जाँचें","Prior period visits")}>{data.previousVisits}</Stat>
        <Stat label={t("जाँचों में अंतर","Change in visits")}>{change > 0 ? "+" : ""}{change}</Stat>
        <h3>{data.unresolved == null
          ? t("कितनी जाँचों में रेफ़रल दर्ज हुआ","Share of visits with recorded referrals")
          : t("कितनी जाँचों में रेफ़रल की ज़रूरत थी","Share of visits needing referral")}</h3>
        <Share label={t("चुनी अवधि","Selected period")} visits={data.visits} referrals={data.referrals} />
        <Share label={t("इससे पहले के " + days + " दिन","Prior " + days + " days")} visits={data.previousVisits} referrals={data.previousReferrals} />
      </section>
      {data.visits === 0 ? <p role="status">{t("इस अवधि में कोई पूरी जाँच दर्ज नहीं हुई।","No assessed visits recorded in this period.")}</p> : (
        <div className="board-grid district">
          <section className="card board-stack">
            <h2>{t("रेफ़रल और फ़ॉलो-अप","Referrals and follow-up")}</h2>
            <Stat label={referralLabel}>{data.referrals}</Stat>
            <Stat label={t("केंद्र तय नहीं हुआ · भेजा नहीं गया","Destination unresolved · not sent")} warn={!!data.unresolved}>
              {data.unresolved ?? t("उपलब्ध नहीं","Unavailable")}
            </Stat>
            <Stat label={t("पहुँच दर्ज हुई","Arrival recorded")}>{data.arrived}</Stat>
            <Stat label={t("पहुँच की पुष्टि बाकी","Arrival unconfirmed")} warn={data.pending > 0}>{data.pending}</Stat>
            <Stat label={t("डॉक्टर की समीक्षा हुई","Doctor reviewed")}>{data.reviewed}</Stat>
            <Stat label={t("आज तक के फ़ॉलो-अप","Follow-ups due by today")}>{data.followUpsDue}</Stat>
            <Stat label={t("पूरे हुए","Completed")}>{data.followUpsDone}</Stat>
            <Stat label={t("तारीख निकल गई","Overdue")} warn={data.overdue > 0}>{data.overdue}</Stat>
            <span className="muted">{t("केवल चुनी अवधि की जाँचों की मौजूदा स्थिति।","Current status of visits in the selected period.")}</span>
          </section>
          <Daily trend={data.trend} referralLabel={referralLabel} />
          <section className="card board-stack">
            <h2>{t("जाँच के नतीजे","Protocol results")}</h2>
            {(Object.keys(CLASS_INFO) as RiskClass[]).filter(key => data.classes[key] > 0).map(key => (
              <div key={key}>
                <Stat label={CLASS_INFO[key][lang]}>{data.classes[key]}</Stat>
                <progress aria-hidden="true" max={data.visits} value={data.classes[key]} />
              </div>
            ))}
          </section>
          <Villages report={data} />
        </div>
      )}
    </>
  );
}

export default function District({ back }: { back: () => void }) {
  const [days, setDays] = useState<7 | 30>(7);
  const [refresh, setRefresh] = useState(0);
  const t = useBoardText();
  return (
    <Layout>
      <div className="board-row board-spread">
        <h1>{t("ज़िले की रिपोर्ट","District report")}</h1>
        <button type="button" className="btn sec" onClick={back}>{t("रेफ़रल पर लौटें","Back to board")}</button>
      </div>
      <div className="board-row">
        {([7, 30] as const).map(period => (
          <button key={period} type="button" className={period === days ? "btn tl" : "btn sec"} aria-pressed={days === period}
            onClick={() => setDays(period)}>{period} {t("दिन","days")}</button>
        ))}
        <button type="button" className="lg" onClick={() => setRefresh(n => n + 1)}>{t("ताज़ा करें","Refresh")}</button>
      </div>
      <Report key={days + ":" + refresh} days={days} />
    </Layout>
  );
}
