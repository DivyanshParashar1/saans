import type { Visit } from "../../api/types";
import { hasVerifiedSlip } from "./verifiedSlip";

/** Keep the stored note intact. Only strip the exact server block if every reason is displayed. */
export function handover(visit: Visit, lang: "hi" | "en") {
  const fired = visit.rules?.firedRules ?? [];
  const english = fired.map((rule) => rule.reasonEn);
  const rows = fired.map(({ reasonEn, reasonHi }) =>
    (lang === "hi" ? reasonHi || reasonEn : reasonEn || reasonHi)?.trim()
  ).filter(Boolean);
  let note = hasVerifiedSlip(visit.assessment) ? visit.assessment!.moNote : "";
  if (!note && visit.assessment?.slipStatus === "failed") {
    note = (lang === "hi" ? "डॉक्टर नोट नहीं बन सका: " : "The MO note could not be written: ") + (visit.assessment.slipError ?? "");
  }
  if (fired.length && rows.length === fired.length && english.every((reason) => reason?.trim())) {
    note = note.replace(". Rules fired: " + english.join("; ") + ". History: ", ". History: ");
  }
  const legacy = "MedGemma's opinion differs from the protocol class; protocol class stands.";
  if (note.endsWith(legacy)) {
    note = note.slice(0, -legacy.length) + (lang === "hi"
      ? "सहायक राय अलग है। प्रोटोकॉल का नतीजा लागू है।"
      : "The advisory opinion differs. The protocol result stands.");
  }
  return { reasons: [...new Set(rows)], note };
}

export const unresolved = {
  hi: "रेफ़रल भेजा नहीं गया। किस केंद्र पर जाना है इसकी पुष्टि करें और सीधे रेफ़रल की व्यवस्था करें।",
  en: "Referral not sent. Confirm the receiving facility and arrange referral directly.",
};
