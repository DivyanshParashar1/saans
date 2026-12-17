// Names for every protocol fact, in Hindi and English. Labels are the backend's protocol labels
// (snake_case, as in intake.missingFacts, suggestion.label and assess's error.missing).
import type { Findings, Measured, RiskClass } from "./api/types";

export interface FactLabel {
  hi: string;
  en: string;
  /** Question the worker asks the mother, for facts she answers. Phrase it so that "yes" means the sign
   *  IS present: the yes/no buttons record the sign's value directly. */
  askHi?: string;
  askEn?: string;
  /** who answers: the mother, or the worker by looking/measuring */
  by: "mother" | "worker" | "measure";
}

export const FACTS: Record<string, FactLabel> = {
  weight_kg: { hi: "वज़न (किलो)", en: "Weight (kg)", by: "measure" },
  temp_c: { hi: "तापमान (°C)", en: "Temperature (°C)", by: "measure" },
  spo2: { hi: "ऑक्सीजन (SpO2 %)", en: "Oxygen (SpO2 %)", by: "measure" },
  breath_rate: { hi: "साँस प्रति मिनट", en: "Breaths per minute", by: "measure" },
  cough_days: { hi: "खांसी कितने दिन से", en: "Days of cough", by: "mother" },
  chest_indrawing: { hi: "छाती का अंदर धँसना", en: "Chest indrawing", by: "worker" },
  "danger_signs.cannot_drink_or_feed": {
    hi: "दूध/पानी नहीं पी पा रहा",
    en: "Cannot drink or breastfeed",
    askHi: "क्या बच्चा दूध या पानी बिल्कुल नहीं पी पा रहा है?",
    askEn: "Is the child unable to drink or breastfeed at all?",
    by: "mother",
  },
  "danger_signs.vomits_everything": {
    hi: "सब कुछ उल्टी कर देता है",
    en: "Vomits everything",
    askHi: "क्या बच्चा जो भी खाता-पीता है, सब उल्टी कर देता है?",
    askEn: "Does the child vomit everything?",
    by: "mother",
  },
  "danger_signs.convulsions": {
    hi: "झटके / दौरे",
    en: "Convulsions (fits)",
    askHi: "क्या इस बीमारी में बच्चे को झटके या दौरे आए?",
    askEn: "Has the child had fits during this illness?",
    by: "mother",
  },
  "danger_signs.lethargic_or_unconscious": { hi: "बहुत सुस्त या बेहोश", en: "Lethargic or unconscious", by: "worker" },
  "danger_signs.stridor_when_calm": { hi: "शांत होने पर भी सीटी जैसी साँस", en: "Stridor when calm", by: "worker" },
  "danger_signs.severe_malnutrition": { hi: "गंभीर कुपोषण", en: "Severe malnutrition", by: "worker" },
  "red_flags.gasping_or_irregular_breathing": { hi: "हाँफना या रुक-रुक कर साँस", en: "Gasping or irregular breathing", by: "worker" },
  "red_flags.cold_hands_and_feet": { hi: "ठंडे हाथ-पैर", en: "Cold hands and feet", by: "worker" },
  "red_flags.altered_sensorium": { hi: "होश में बदलाव", en: "Altered consciousness", by: "worker" },
  "red_flags.cyanosis": { hi: "होंठ/जीभ नीले", en: "Blue lips or tongue", by: "worker" },
  "infant_signs.abnormal_temperature": {
    hi: "बुखार या शरीर ठंडा (2 महीने से छोटा)",
    en: "Fever or low temperature (under 2 months)",
    by: "measure",
  },
  "infant_signs.reduced_movement": {
    hi: "कम हिलता-डुलता है (2 महीने से छोटा)",
    en: "Reduced movement (under 2 months)",
    by: "worker",
  },
};

export function factLabel(label: string, lang: "hi" | "en"): string {
  const f = FACTS[label];
  if (f) return f[lang];
  return label.split(".").pop()!.replace(/_/g, " ");
}

const CAMEL: Record<string, keyof Findings> = {
  weight_kg: "weightKg",
  temp_c: "tempC",
  spo2: "spo2",
  breath_rate: "breathRate",
  cough_days: "coughDays",
  chest_indrawing: "chestIndrawing",
};

/** The recorded value for a protocol label, if any. */
export function findingFor(f: Findings, label: string): Measured | undefined {
  const [head, sub] = label.split(".");
  if (sub) {
    const group = { danger_signs: f.dangerSigns, red_flags: f.redFlags, infant_signs: f.infantSigns }[head];
    return group?.[sub];
  }
  return f[CAMEL[head]] as Measured | undefined;
}

/** Hindi heading for each escalation the assessment agent can raise; the backend's reasonEn gives the detail. */
export const ESCALATION_HI: Record<string, string> = {
  DISCUSS_WITH_MO: "चिकित्सा अधिकारी (डॉक्टर) से बात करें",
  RECHECK_BREATH_COUNT: "साँस दोबारा गिनें: गिनती सीमा के बहुत पास है",
  RECHECK_SPO2: "ऑक्सीजन (SpO2) दोबारा नापें: रीडिंग सीमा के पास है",
  INCONSISTENT_ANSWERS: "कुछ जवाब आपस में मेल नहीं खाते: दोबारा पूछें",
  HISTORY_RISK: "बच्चे का पिछला रिकॉर्ड जोखिम दिखाता है",
};

export const CLASS_INFO: Record<RiskClass, { hi: string; en: string; color: string; bg: string; refer: boolean }> = {
  REFER_URGENT: { hi: "तुरंत बड़े अस्पताल भेजें", en: "Refer urgently", color: "#fff", bg: "#B42318", refer: true },
  REFER_NOW: { hi: "अभी अस्पताल भेजें", en: "Refer now", color: "#fff", bg: "#C2410C", refer: true },
  TREAT: { hi: "इलाज करें और फ़ॉलो-अप", en: "Treat and follow up", color: "#2B2118", bg: "#FBBF24", refer: false },
  HOME_CARE: { hi: "घर पर देखभाल", en: "Home care", color: "#fff", bg: "#15803D", refer: false },
  REFER_EVAL: { hi: "जाँच के लिए भेजें", en: "Refer for evaluation", color: "#fff", bg: "#1D4ED8", refer: true },
  OUT_OF_SCOPE: { hi: "इस जाँच के दायरे से बाहर", en: "Out of scope", color: "#fff", bg: "#5C4B38", refer: false },
};
