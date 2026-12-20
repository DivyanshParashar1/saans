import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { BoardSummary, RiskClass } from "../api/types";
import { Layout } from "../components/Layout";
import { BoardDetail } from "./parts/BoardDetail";
import { Identity, useBoardText, useClock, waiting } from "./parts/BoardParts";
import District from "./District";
import "./Board.css";

const URGENCY: Record<RiskClass, number> = { REFER_URGENT: 0, REFER_NOW: 1, REFER_EVAL: 2, TREAT: 3, HOME_CARE: 4, OUT_OF_SCOPE: 5 };

export function sortBoard(visits: BoardSummary[]) {
  return [...visits].sort((a, b) =>
    Number(!!a.moReview) - Number(!!b.moReview) ||
    URGENCY[a.rules?.riskClass ?? "OUT_OF_SCOPE"] - URGENCY[b.rules?.riskClass ?? "OUT_OF_SCOPE"] ||
    Date.parse(a.referral.referredAt) - Date.parse(b.referral.referredAt));
}

// Calendar arithmetic uses date-only UTC timestamps to ignore the browser's local timezone.
function offsetDay(date: string, days: number) {
  const day = new Date(date + "T00:00:00Z");
  day.setUTCDate(day.getUTCDate() + days);
  return day.toISOString().slice(0, 10);
}

function indiaToday() {
  return new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Kolkata" });
}

function BoardList({ date, open }: { date: string; open: (id: string) => void }) {
  const [visits, setVisits] = useState<BoardSummary[]>();
  const [failed, setFailed] = useState(false);
  const t = useBoardText();
  const now = useClock();
  useEffect(() => {
    let active = true;
    api.board({ date }).then(rows => {
      if (active) setVisits(rows);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [date]);

  if (failed) return <p role="alert" className="err">{t("रेफ़रल नहीं मिले। ताज़ा करें।","Could not load referrals. Refresh to retry.")}</p>;
  if (!visits) return <p role="status">{t("रेफ़रल आ रहे हैं…","Loading referrals…")}</p>;
  if (!visits.length) return <p role="status">{t("इस तारीख को कोई रेफ़रल नहीं।","No referrals for this date.")}</p>;
  const unconfirmed = visits.filter(waiting).length;
  return (
    <>
      <div className="board-row" role="status">
        <strong className={unconfirmed ? "board-wait" : ""}>{t("पहुँच की पुष्टि बाकी","Arrival unconfirmed")} · {unconfirmed} / {visits.length}</strong>
        <strong>{t("समीक्षा बाकी","Outstanding reviews")} · {visits.filter(row => !row.moReview).length} / {visits.length}</strong>
      </div>
      <div className="board-grid">
        {sortBoard(visits).map(row => (
          <article key={row.visitId} className="card board-stack" data-testid="board-card">
            <Identity row={row} now={now} />
            <button type="button" className={row.moReview ? "btn sec" : "btn tl"} onClick={() => open(row.visitId)}>
              {t("विवरण देखें","Open referral")}
            </button>
          </article>
        ))}
      </div>
    </>
  );
}

export default function Board() {
  const [date, setDate] = useState(indiaToday);
  const [selected, setSelected] = useState<string>();
  const [analytics, setAnalytics] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const t = useBoardText();
  const today = indiaToday();

  // Only the open detail screen keeps a full visit. Returning to the list refreshes summaries.
  if (analytics) return <District back={() => setAnalytics(false)} />;
  if (selected) return <Layout><BoardDetail id={selected} back={() => setSelected(undefined)} /></Layout>;
  return (
    <Layout>
      <div className="board-row board-spread">
        <h1>{t("रेफ़रल","Referrals")}</h1>
        <button type="button" className="btn sec" onClick={() => setAnalytics(true)}>{t("ज़िले के आँकड़े","District analytics")}</button>
      </div>
      <div className="board-row">
        <button type="button" className="btn sec" disabled={date <= "0001-01-01"} onClick={() => setDate(offsetDay(date, -1))}>{t("पिछला दिन","Previous day")}</button>
        <label className="board-date">{t("तारीख","Date")} · IST
          <input type="date" min="0001-01-01" max={today} value={date} onChange={e => {
            const next = e.target.value;
            if (next && next <= today && e.target.validity.valid) setDate(next);
          }} />
        </label>
        <button type="button" className="btn sec" disabled={date >= today} onClick={() => setDate(offsetDay(date, 1))}>{t("अगला दिन","Next day")}</button>
        {date !== today && <button type="button" className="lg" onClick={() => setDate(today)}>{t("आज पर लौटें","Return to today")}</button>}
        <button type="button" className="btn tl" onClick={() => setRefresh(n => n + 1)}>{t("ताज़ा करें","Refresh")}</button>
      </div>
      <BoardList key={date + ":" + refresh} date={date} open={setSelected} />
    </Layout>
  );
}
