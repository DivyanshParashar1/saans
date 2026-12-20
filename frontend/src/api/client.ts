// Typed client for the Saans Check API (docs/API.md).
// Local dev: the backend's dev server takes the signed-in worker as an X-Dev-Worker header.
// Deployed: a Cognito ID token goes in Authorization (setAuthToken).

import type {
  AudioIntakeResponse,
  BoardSummary,
  DistrictReport,
  Caregiver,
  Facility,
  Child,
  FamilyMatch,
  FindingSource,
  FollowUpOutcome,
  FollowUpSummary,
  FollowUpReceipt,
  IntakeResponse,
  Me,
  MoDiagnosis,
  MoDisposition,
  Place,
  TalkRequest,
  TalkResponse,
  Visit,
  VisitEvent,
  VisitStatus,
} from "./types";

export const API_URL: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

let session = new AbortController();
function invalidateRequests() {
  session.abort();
  session = new AbortController();
}
let devWorker: string | null = localStorage.getItem("saans.devWorker");
let authToken: string | null = null;

export function setDevWorker(id: string | null): void {
  if (id !== devWorker) invalidateRequests();
  devWorker = id;
  if (id) localStorage.setItem("saans.devWorker", id);
  else localStorage.removeItem("saans.devWorker");
}
export function getDevWorker(): string | null {
  return devWorker;
}
export function setAuthToken(token: string | null): void {
  if (token !== authToken) invalidateRequests();
  authToken = token;
}
let onUnauthorized: (() => void) | null = null;
/** Called when the API answers 401 to a signed-in request (token expired): send the user to sign-in. */
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorized = fn;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    /** for assess: the protocol facts still unanswered, e.g. "danger_signs.convulsions" */
    public missing: string[] = [],
    public consentRequired = false,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["content-type"] = "application/json";
  if (authToken) headers.authorization = `Bearer ${authToken}`;
  else if (devWorker) headers["x-dev-worker"] = devWorker;
  const signal = session.signal;
  let res: Response;
  let text: string;
  try {
    res = await fetch(API_URL + path, { method, headers, signal, cache: "no-store", body: body === undefined ? undefined : JSON.stringify(body) });
    text = await res.text();
    signal.throwIfAborted();
  } catch {
    if (signal.aborted) throw new ApiError(401,"SESSION_ENDED","Session ended");
    throw new ApiError(0, "NETWORK", "Cannot reach the server. Check the internet connection.");
  }
  if (res.status === 401 && authToken) onUnauthorized?.();

  let data: { error?: { code?: string; message?: string; missing?: string[]; consentRequired?: boolean } } | null = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const e = data?.error ?? {};
    throw new ApiError(res.status, e.code ?? "ERROR", e.message ?? (res.statusText || `HTTP ${res.status}`), e.missing ?? [], e.consentRequired === true);
  }
  return data as unknown as T;
}

const q = (params: Record<string, string | number | undefined>) => {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") s.set(k, String(v));
  const out = s.toString();
  return out ? `?${out}` : "";
};

export const api = {
  me: () => request<Me>("GET", "/me"),

  facility: (facilityId: string) => request<Facility>("GET", `/facilities/${facilityId}`),

  caregiver: (caregiverId: string) => request<Caregiver>("GET", `/caregivers/${caregiverId}`),

  findChildren: (phone: string) => request<FamilyMatch[]>("GET", `/children${q({ phone })}`),
  createCaregiver: (c: { requestId: string; phone: string; name: string; nameHi?: string; relation?: string; place: Place }) =>
    request<Caregiver>("POST", "/caregivers", c),
  createChild: (c: {
    requestId: string;
    caregiverId: string;
    name: string;
    nameHi?: string;
    sex: "M" | "F" | "OTHER";
    dateOfBirth: string;
    dobEstimated?: boolean;
    conditions?: {code: string; source: "CAREGIVER_REPORTED"}[];
  }) => request<Child>("POST", "/children", c),
  getChild: (childId: string) => request<Child>("GET", `/children/${childId}`),
  childVisits: (childId: string, limit = 5) => request<Visit[]>("GET", `/children/${childId}/visits${q({ limit })}`),
  createConsent: (c: {
    requestId: string;
    caregiverId: string;
    childIds: string[];
    scopes: { careRecord: boolean; trainingUse?: boolean; audioRecording?: boolean; followUpContact?: boolean };
    version: string;
    method: "VOICE_PICTURE" | "THUMBPRINT" | "SIGNATURE";
    language?: "hi" | "en";
  }) => request<{ consentId: string }>("POST", "/consents", c),

  startVisit: (childId: string, consentId: string | undefined, requestId: string) =>
    request<Visit>("POST", "/visits", { childId, consentId, requestId }),
  getVisit: (visitId: string) => request<Visit>("GET", `/visits/${visitId}`),
  events: (visitId: string, type?: "TURN" | "SUGGESTION" | "EDIT" | "AGENT_RUN") =>
    request<VisitEvent[]>("GET", `/visits/${visitId}/events${q({ type })}`),

  /** Omit text to start the conversation (greeting + first question). */
  intake: (visitId: string, text?: string) =>
    request<IntakeResponse>("POST", `/visits/${visitId}/intake`, text === undefined ? {} : { text }),
  /** 16 kHz mono 16-bit WAV, base64 (see audio/recorder.ts). */
  intakeAudio: (visitId: string, audioBase64: string) =>
    request<AudioIntakeResponse>("POST", `/visits/${visitId}/intake/audio`, { audioBase64 }),
  /** One turn of the voice conversation with Didi (docs/VOICE_MODE.md). */
  talk: (visitId: string, body: TalkRequest = {}) => request<TalkResponse>(
    "POST", `/visits/${visitId}/talk${body.audioBase64 ? "/voice" : ""}`, body),
  polly: (text: string, language: "en" | "hi") =>
    request<{ audioBase64: string }>("POST", "/voice/polly", { text, language }),
  decideSuggestion: (visitId: string, eventId: string, decision: "CONFIRMED" | "DISMISSED", expectedVersion?: number) =>
    request<Visit>("POST", `/visits/${visitId}/suggestions/${eventId}`, { decision, expectedVersion }),
  /** field: camelCase or protocol label, e.g. "breathRate", "danger_signs.convulsions". */
  setFinding: (visitId: string, field: string, value: number | boolean, source: FindingSource, expectedVersion?: number) =>
    request<Visit>("PATCH", `/visits/${visitId}/findings`, { field, value, source, expectedVersion }),
  /** Throws ApiError with .missing listing unanswered facts until every one is answered. */
  assess: (visitId: string, expectedVersion?: number) => request<Visit>("POST", `/visits/${visitId}/assess`, { expectedVersion }),
  /** write a failed slip (or the family audio and page) again; the class never changes */
  retrySlip: (visitId: string, expectedVersion?: number) => request<Visit>("POST", `/visits/${visitId}/slip`, { expectedVersion }),
  setStatus: (visitId: string, status: VisitStatus, expectedVersion?: number) =>
    request<Visit>("POST", `/visits/${visitId}/status`, { status, expectedVersion }),

  district: (days: 7 | 30) => request<DistrictReport>("GET", `/analytics/district${q({ days })}`),
  board: (params: { facilityId?: string; date?: string } = {}) => request<BoardSummary[]>("GET", `/board${q(params)}`),
  received: (visitId: string, expectedVersion?: number) => request<Visit>("POST", `/visits/${visitId}/received`, { expectedVersion }),
  moReview: (visitId: string, r: { diagnosis: MoDiagnosis; disposition: MoDisposition; note?: string }, expectedVersion?: number) =>
    request<Visit>("POST", `/visits/${visitId}/mo-review`, { ...r, expectedVersion }),
  followUps: (params: { facilityId?: string; date?: string } = {}) =>
    request<FollowUpSummary[]>("GET", `/follow-ups${q(params)}`),
  recordFollowUp: (visitId: string, outcome: FollowUpOutcome, expectedVersion?: number) =>
    request<FollowUpReceipt>("POST", `/visits/${visitId}/follow-up`, { outcome, expectedVersion }),
};
