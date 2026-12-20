import { useEffect, useState } from "react";
import type { BoardSummary } from "../../api/types";
import { useLang, type Lang } from "../../i18n";
import { CLASS_INFO } from "../../labels";

type Row = Pick<BoardSummary, "ageMonths" | "visitId" | "rules" | "moReview"> &
  Partial<Pick<BoardSummary, "referral" | "display">>;

export function useBoardText() {
  const { lang } = useLang();
  return (hi: string, en: string) => lang === "hi" ? hi : en;
}

export function useClock() {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

export function arrived({ referral }: Row) {
  return !!referral?.receivedAt || referral?.status === "RECEIVED" || referral?.status === "ARRIVED";
}

export function waiting(row: Row) {
  return !row.moReview && !arrived(row) &&
    (row.referral?.status === "SENT" || row.referral?.status === "NOT_ARRIVED");
}

export function elapsed(iso: string | undefined, now: number, lang: Lang) {
  if (!iso || !/(Z|[+-]\d\d:\d\d)$/i.test(iso)) return "";
  const minutes = Math.floor((now - Date.parse(iso)) / 60_000);
  if (!Number.isFinite(minutes) || minutes < 0) return "";
  const hi = lang === "hi";
  if (!minutes) return hi ? "एक मिनट से कम" : "<1 min";
  const hours = Math.floor(minutes / 60);
  return (hours ? hours + (hi ? " घंटे " : " h ") : "") + minutes % 60 + (hi ? " मिनट" : " min");
}

export function Identity({ row, now }: { row: Row; now: number }) {
  const t = useBoardText();
  const { lang } = useLang();
  const name = (lang === "hi" && row.display?.childNameHi) || row.display?.childName || t("बच्चा","Child");
  const risk = row.rules && CLASS_INFO[row.rules.riskClass];
  const stamp = row.referral?.referredAt;
  const wait = elapsed(stamp, now, lang);
  const time = stamp && Number.isFinite(Date.parse(stamp))
    ? new Date(stamp).toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" })
    : "";
  return (
    <>
      <h2>{name} · {row.ageMonths} {t("महीने","months")}</h2>
      <span className="muted">{[row.display?.fromFacilityName, "#" + row.visitId.slice(-6), time && time + " IST"].filter(Boolean).join(" · ")}</span>
      {risk && <strong className="board-risk" style={{ background: risk.bg, color: risk.color }}>{risk[lang]}</strong>}
      <strong className={waiting(row) ? "board-wait" : "board-status"}>
        {row.moReview ? t("समीक्षा पूरी","Reviewed")
          : arrived(row) ? t("पहुँच गए · समीक्षा बाकी","Arrived · awaiting review")
          : row.referral?.status === "NOT_ARRIVED" ? t("नहीं पहुँचे","Not arrived")
          : waiting(row) ? t("पहुँच की पुष्टि बाकी","Arrival unconfirmed")
          : t("स्थिति उपलब्ध नहीं","Status unavailable")}
      </strong>
      {waiting(row) && wait && <span>{t("रेफ़रल के बाद से","Since referral")} · {wait}</span>}
    </>
  );
}
