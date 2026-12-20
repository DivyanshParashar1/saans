import type { MoDiagnosis } from "../../api/types";

export const DIAG: Record<MoDiagnosis, { hi: string; en: string }> = {
  PNEUMONIA: { hi: "निमोनिया", en: "Pneumonia" },
  SEVERE_PNEUMONIA: { hi: "गंभीर निमोनिया", en: "Severe pneumonia" },
  BRONCHIOLITIS: { hi: "ब्रोंकियोलाइटिस", en: "Bronchiolitis" },
  ASTHMA_WHEEZE: { hi: "दमा / घरघराहट", en: "Asthma / wheeze" },
  TB_SUSPECTED: { hi: "टीबी का शक", en: "TB suspected" },
  URTI_COLD: { hi: "सर्दी-ज़ुकाम", en: "Cold (URTI)" },
  OTHER: { hi: "अन्य", en: "Other" },
};
