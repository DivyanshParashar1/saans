// Types for the backend's JSON (camelCase). Source of truth: backend/saans/models and docs/API.md.
// Real responses from the local server are in ./fixtures for tests.

export type Iso = string;

export type VisitStatus = "INTAKE" | "EXAM" | "REVIEW" | "ASSESSED" | "CLOSED" | "ABANDONED";
export type RiskClass = "REFER_URGENT" | "REFER_NOW" | "TREAT" | "HOME_CARE" | "REFER_EVAL" | "OUT_OF_SCOPE";
export type FindingSource =
  | "COUNTED"
  | "DEVICE"
  | "MANUAL"
  | "WORKER_OBSERVED"
  | "CAREGIVER_ANSWER"
  | "AGENT_SUGGESTED_CONFIRMED";
export type SuggestionStatus = "SUGGESTED" | "CONFIRMED" | "DISMISSED";
export type MoDiagnosis =
  | "PNEUMONIA"
  | "SEVERE_PNEUMONIA"
  | "BRONCHIOLITIS"
  | "ASTHMA_WHEEZE"
  | "TB_SUSPECTED"
  | "URTI_COLD"
  | "OTHER";
export type MoDisposition = "ADMITTED" | "TREATED_SENT_HOME" | "REFERRED_HIGHER" | "LEFT_AGAINST_ADVICE" | "OTHER";
export type FollowUpOutcome = "BETTER" | "SAME" | "WORSE" | "ADMITTED" | "DIED" | "LOST_TO_FOLLOW_UP";
export type Role = "ANM" | "ASHA" | "CHO" | "MO" | "ADMIN" | string;

export const REFERRAL_CLASSES: RiskClass[] = ["REFER_URGENT", "REFER_NOW", "REFER_EVAL"];

export interface Place {
  village?: string;
  block?: string;
  district?: string;
  state?: string;
}

export interface Worker {
  workerId: string;
  phone: string;
  name: string;
  nameHi?: string;
  title?: string;
  role: Role;
  facilityId: string;
  languagePref?: "hi" | "en";
  active?: boolean;
}

export interface Facility {
  facilityId: string;
  type: string;
  name: string;
  nameHi?: string;
  place?: Place;
  referralFacilityId?: string;
}

export interface Me {
  worker: Worker;
  facility?: Facility;
}

export interface Caregiver {
  caregiverId: string;
  phone: string;
  name: string;
  nameHi?: string;
  relation: string;
  place?: Place;
  languagePref?: string;
  activeConsentId?: string;
}

export interface HistoryVisit {
  visitId: string;
  visitDate: string;
  riskClass?: RiskClass;
  moDiagnosis?: MoDiagnosis;
  outcome?: FollowUpOutcome;
}

export interface Child {
  childId: string;
  caregiverId: string;
  name: string;
  nameHi?: string;
  sex: "M" | "F" | "O" | string;
  dateOfBirth: string;
  dobEstimated?: boolean;
  homeFacilityId?: string;
  conditions: { code: string; source: string }[];
  historySummary?: {
    visitCount: number;
    lastVisitDate?: string;
    lastRiskClass?: RiskClass;
    lastClass?: RiskClass;
    lastVisitAt?: Iso;
    admissions: number;
    episodes12M: Record<string, number>;
    recent: HistoryVisit[];
  };
}

export interface FamilyMatch {
  caregiver: Caregiver;
  children: Child[];
}

/** One recorded value with where it came from. */
export interface Measured<T = number | boolean> {
  value: T;
  source: FindingSource;
  by?: string;
  at?: Iso;
}

export interface Findings {
  breathRate?: Measured<number>;
  spo2?: Measured<number>;
  tempC?: Measured<number>;
  weightKg?: Measured<number>;
  coughDays?: Measured<number>;
  chestIndrawing?: Measured<boolean>;
  /** keys are protocol codes in snake_case, e.g. cannot_drink_or_feed */
  dangerSigns: Record<string, Measured<boolean>>;
  redFlags: Record<string, Measured<boolean>>;
  infantSigns: Record<string, Measured<boolean>>;
}

export interface FiredRule {
  order: number;
  id: string;
  reasonEn: string;
  reasonHi: string;
  source?: string;
}

export interface Rules {
  cautionReason?: string;
  riskClass: RiskClass;
  firedRules: FiredRule[];
  discussWithMo: boolean;
  rulesVersion: string;
}

export interface Assessment {
  protocolCondition?: string;
  nurseExplanation: string;
  moNote: string;
  familyHi: string[];
  careHi: string[];
  /** Earlier slips have no independently validated English instructions. */
  familyEn?: string[];
  careEn?: string[];
  escalations: { code: string; reasonEn: string }[];
  modelId?: string;
  promptVersion?: string;
  /** legacy records only: template text is never used */
  fallbackUsed: boolean;
  guardrail?: { action: string; blocked?: string[] } | null;
  latencyMs?: number;
  /** MedGemma's advisory opinion, when ``clinicalStatus`` is "ok". The rules engine still decides. */
  clinicalOpinion?: ClinicalOpinion | null;
  /** the chat model that wrote the slip text */
  writerModelId?: string;
  /** "failed": the model wrote no slip (all text fields empty); "not_applicable": child outside the protocol */
  slipStatus?: "ok" | "failed" | "not_applicable";
  slipError?: string;
  /** MedGemma straight from SageMaker */
  clinicalStatus?: "ok" | "not_connected" | "failed";
  clinicalError?: string;
  /** the family audio / QR page failed; retry with api.retrySlip */
  outputsError?: string;
}

export interface ClinicalOpinion {
  predictedRisk?: string | null;
  probableCondition: string;
  reasoning: string;
  precautions: string[];
  /** false when the opinion differs from (e.g. plays down) the protocol result */
  consistentWithRules: boolean;
  modelId: string;
  latencyMs: number;
}

export interface Outputs {
  audioKey?: string;
  familyPageKey?: string;
  qrExpiresAt?: Iso;
  /** presigned links, when the backend provides them */
  audioUrl?: string;
  familyPageUrl?: string;
}

export interface Referral {
  toFacilityId: string;
  toWorkerId?: string;
  referredAt: Iso;
  status: "SENT" | "RECEIVED" | "ARRIVED" | string;
  receivedAt?: Iso;
}

export interface MoReview {
  moWorkerId: string;
  reviewedAt: Iso;
  diagnosis: MoDiagnosis;
  disposition: MoDisposition;
  note?: string;
}

export interface FollowUp {
  dueDate: string;
  doneAt?: Iso;
  outcome?: FollowUpOutcome;
}

/** Read-only names the backend adds to visits (never stored). Keys are missing when unknown. */
export interface VisitDisplay {
  childName?: string;
  childNameHi?: string;
  workerName?: string;
  workerNameHi?: string;
  workerTitle?: string;
  fromFacilityName?: string;
  toFacilityName?: string;
}

export interface Visit {
  referralRouting?: "UNRESOLVED";
  visitId: string;
  childId: string;
  caregiverId: string;
  workerId: string;
  facilityId: string;
  startedAt: Iso;
  visitDate: string;
  status: VisitStatus;
  ageMonths: number;
  consentId?: string;
  trainingUse?: boolean;
  complaint?: { transcript: string; language?: string; audioKey?: string };
  intake: { missingFacts: string[]; askedFacts: string[]; turns: number; done: boolean };
  findings: Findings;
  rules?: Rules;
  assessment?: Assessment;
  outputs?: Outputs | null;
  referral?: Referral;
  moReview?: MoReview;
  followUp?: FollowUp | null;
  display?: VisitDisplay;
  version: number;
}

export interface Suggestion {
  visitId: string;
  eventId: string;
  at: Iso;
  type: "SUGGESTION";
  /** protocol label, e.g. "cough_days", "danger_signs.convulsions" */
  label: string;
  value: number | boolean;
  quote: string;
  status: SuggestionStatus;
  /** who decided it, e.g. "caregiver:readback" when the mother confirmed Didi's read-back */
  decidedBy?: string;
}

export interface Turn {
  visitId: string;
  eventId: string;
  at: Iso;
  type: "TURN";
  speaker: "AGENT" | "CAREGIVER" | "WORKER";
  textHi: string;
  targetFact?: string;
  audioKey?: string;
}

export type VisitEvent = Suggestion | Turn | ({ type: string; eventId: string; at: Iso } & Record<string, unknown>);

export interface IntakeResponse {
  visit: Visit;
  questionHi: string | null;
  questionAudioUrl: string | null;
  targetFact: string | null;
  suggestions: Suggestion[];
  done: boolean;
}

export interface AudioIntakeResponse extends Partial<IntakeResponse> {
  /** null when speech-to-text failed, "" when nothing was heard */
  transcript: string | null;
  heard: boolean;
  error?: "speech_unavailable";
  sttProvider?: string;
}

export interface ApiErrorBody {
  error: { code: string; message: string; missing?: string[] };
}

export type TalkLanguage = "en" | "hi";

/** POST /visits/{id}/talk (docs/VOICE_MODE.md). No text and no audio opens the conversation. */
export interface TalkRequest {
  expectedVersion?: number;
  replyAudio?: boolean;
  text?: string;
  /** 16 kHz mono 16-bit WAV, max 30 s */
  audioBase64?: string;
  language?: TalkLanguage;
  /** The exact Didi turn whose audio completed naturally in the foreground. */
  heardEventId?: string;
  /** Didi's last turn was cut off after this many characters */
  interrupted?: { eventId: string; playedChars: number };
}

export interface Understood {
  fact: string;
  value: number | boolean;
  quote: string;
  status: "PENDING" | "CONFIRMED" | "DENIED";
  eventId: string;
}

export interface TalkResponse {
  visit: Visit;
  language: TalkLanguage;
  transcript: string | null;
  heard: boolean;
  reply: { eventId: string; text: string } | null;
  /** mp3; null when the voice is off or failed */
  replyAudioBase64: string | null;
  understood: Understood[];
  missing: string[];
  done: boolean;
  timings?: { sttMs?: number; chatMs?: number; ttsMs?: number; totalMs?: number };
  /** a failed model turn is an HTTP error (CHAT_UNAVAILABLE, CHAT_REPLY_REJECTED, READBACK_REJECTED) */
  error: null | "speech_unavailable";
  /** why Didi's server voice is missing, when it was asked for */
  replyAudioError?: string | null;
}

export interface BoardSummary {
  visitId: string;
  version: number;
  ageMonths: number;
  display: Pick<VisitDisplay, "childName" | "childNameHi" | "fromFacilityName">;
  rules?: Pick<Rules, "riskClass">;
  referral: Pick<Referral, "status" | "referredAt" | "receivedAt">;
  moReview?: Pick<MoReview, "reviewedAt">;
}

export interface DistrictReport {
  state: string;
  district: string;
  days: number;
  startDate: string;
  endDate: string;
  facilityCount: number;
  reportingFacilities: number;
  visits: number;
  children: number;
  previousVisits: number;
  previousReferrals?: number;
  unresolved?: number;
  classes: Record<RiskClass, number>;
  trend: { date: string; visits: number; referrals: number }[];
  referrals: number;
  arrived: number;
  pending: number;
  reviewed: number;
  followUpsDue: number;
  followUpsDone: number;
  overdue: number;
  villages: { name: string; children: number; visits: number }[];
  unmappedVisits: number;
}

export type FollowUpSummary = Pick<BoardSummary, "visitId" | "version" | "ageMonths" | "display" | "rules"> & {
  visitDate: string;
  followUp: FollowUp;
};
export type FollowUpReceipt = Pick<FollowUpSummary, "visitId" | "version" | "followUp">;
