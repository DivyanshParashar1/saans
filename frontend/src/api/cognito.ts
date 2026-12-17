// Phone + 4-digit PIN sign-in against the Cognito user pool's custom-auth triggers (infra/api.yaml,
// backend/saans/auth/triggers.py). Plain fetch to the Cognito Identity Provider API; no SDK.
//   InitiateAuth(CUSTOM_AUTH, USERNAME=+91...) -> CUSTOM_CHALLENGE -> RespondToAuthChallenge(ANSWER=PIN)

export const COGNITO_REGION: string = (import.meta.env.VITE_COGNITO_REGION as string | undefined) ?? "ap-southeast-2";
export const COGNITO_CLIENT_ID: string = (import.meta.env.VITE_COGNITO_CLIENT_ID as string | undefined) ?? "";

/** "cognito" when a client id is configured (deployed), "dev" for the local demo-worker picker. */
export const AUTH_MODE: "cognito" | "dev" =
  (import.meta.env.VITE_AUTH as string | undefined) === "dev" || !COGNITO_CLIENT_ID ? "dev" : "cognito";

export type SignInFailure = "WRONG_PIN" | "LOCKED" | "NETWORK" | "ERROR";

export class SignInError extends Error {
  constructor(
    public reason: SignInFailure,
    message: string,
  ) {
    super(message);
  }
}

export interface Tokens {
  idToken: string;
  /** epoch milliseconds */
  expiresAt: number;
}

/** 10 digits (or +91...) to E.164, the way the backend stores it. */
export function toE164(phone: string): string {
  const d = phone.replace(/\D/g, "");
  if (d.length === 10) return "+91" + d;
  if (d.length === 12 && d.startsWith("91")) return "+" + d;
  return phone.trim().startsWith("+") ? "+" + d : "+91" + d;
}

async function call(target: string, body: unknown): Promise<Record<string, unknown>> {
  let res: Response;
  try {
    res = await fetch(`https://cognito-idp.${COGNITO_REGION}.amazonaws.com/`, {
      method: "POST",
      headers: { "content-type": "application/x-amz-json-1.1", "x-amz-target": `AWSCognitoIdentityProviderService.${target}` },
      body: JSON.stringify(body),
    });
  } catch {
    throw new SignInError("NETWORK", "Cannot reach the server. Check the internet connection.");
  }
  const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (!res.ok) {
    const type = String(data.__type ?? "").split("#").pop();
    if (type === "NotAuthorizedException") throw new SignInError("LOCKED", "Wrong number or PIN.");
    throw new SignInError("ERROR", String(data.message ?? "Sign-in failed."));
  }
  return data;
}

function tokensFrom(result: { IdToken: string; ExpiresIn?: number }): Tokens {
  return { idToken: result.IdToken, expiresAt: Date.now() + (result.ExpiresIn ?? 3600) * 1000 };
}

export async function signInWithPin(phone: string, pin: string): Promise<Tokens> {
  const username = toE164(phone);
  const start = await call("InitiateAuth", {
    ClientId: COGNITO_CLIENT_ID,
    AuthFlow: "CUSTOM_AUTH",
    AuthParameters: { USERNAME: username },
  });
  if (!start.Session) throw new SignInError("ERROR", "Sign-in failed.");
  const answer = await call("RespondToAuthChallenge", {
    ClientId: COGNITO_CLIENT_ID,
    ChallengeName: "CUSTOM_CHALLENGE",
    Session: start.Session,
    ChallengeResponses: { USERNAME: username, ANSWER: pin },
  });
  const result = answer.AuthenticationResult as { IdToken: string; ExpiresIn?: number } | undefined;
  // Cognito asks the challenge again after a wrong PIN (up to 3 tries per attempt).
  if (!result?.IdToken) throw new SignInError("WRONG_PIN", "Wrong PIN.");
  return tokensFrom(result);
}

const KEY = "saans.session";

export function saveSession(t: Tokens): void {
  sessionStorage.setItem(KEY, JSON.stringify(t));
}
export function clearSession(): void {
  sessionStorage.removeItem(KEY);
}
/** The saved token if it has not expired. */
export function loadSession(): Tokens | null {
  try {
    const t = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as Tokens | null;
    if (t && t.idToken && t.expiresAt > Date.now() + 5000) return t;
  } catch {
    /* fall through */
  }
  clearSession();
  return null;
}
