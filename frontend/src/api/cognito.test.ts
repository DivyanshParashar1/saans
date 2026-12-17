import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SignInError, loadSession, saveSession, signInWithPin, toE164 } from "./cognito";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("toE164", () => {
  it("adds +91 to a 10-digit number", () => expect(toE164("98111 11111")).toBe("+919811111111"));
  it("keeps a full number", () => expect(toE164("+919811111111")).toBe("+919811111111"));
});

describe("signInWithPin", () => {
  const fetchMock = vi.fn();
  beforeEach(() => vi.stubGlobal("fetch", fetchMock));
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it("runs InitiateAuth then RespondToAuthChallenge and returns the ID token", async () => {
    fetchMock
      .mockResolvedValueOnce(json({ ChallengeName: "CUSTOM_CHALLENGE", Session: "s1" }))
      .mockResolvedValueOnce(json({ AuthenticationResult: { IdToken: "tok", ExpiresIn: 3600 } }));
    const t = await signInWithPin("9811111111", "1234");
    expect(t.idToken).toBe("tok");
    expect(t.expiresAt).toBeGreaterThan(Date.now());
    const [first, second] = fetchMock.mock.calls;
    expect(first[1].headers["x-amz-target"]).toBe("AWSCognitoIdentityProviderService.InitiateAuth");
    expect(JSON.parse(first[1].body)).toMatchObject({ AuthFlow: "CUSTOM_AUTH", AuthParameters: { USERNAME: "+919811111111" } });
    expect(second[1].headers["x-amz-target"]).toBe("AWSCognitoIdentityProviderService.RespondToAuthChallenge");
    expect(JSON.parse(second[1].body)).toMatchObject({
      ChallengeName: "CUSTOM_CHALLENGE",
      Session: "s1",
      ChallengeResponses: { USERNAME: "+919811111111", ANSWER: "1234" },
    });
  });

  it("reports a wrong PIN when Cognito asks the challenge again", async () => {
    fetchMock
      .mockResolvedValueOnce(json({ ChallengeName: "CUSTOM_CHALLENGE", Session: "s1" }))
      .mockResolvedValueOnce(json({ ChallengeName: "CUSTOM_CHALLENGE", Session: "s2" }));
    await expect(signInWithPin("9811111111", "0000")).rejects.toMatchObject({ reason: "WRONG_PIN" });
  });

  it("reports a failed attempt (unknown number or three wrong PINs)", async () => {
    fetchMock.mockResolvedValueOnce(json({ __type: "NotAuthorizedException", message: "Incorrect username or password." }, 400));
    const e = await signInWithPin("9811111111", "1234").catch((x) => x);
    expect(e).toBeInstanceOf(SignInError);
    expect(e.reason).toBe("LOCKED");
  });

  it("reports a network failure", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("offline"));
    await expect(signInWithPin("9811111111", "1234")).rejects.toMatchObject({ reason: "NETWORK" });
  });
});

describe("session storage", () => {
  afterEach(() => sessionStorage.clear());
  it("returns a saved token that has not expired", () => {
    saveSession({ idToken: "tok", expiresAt: Date.now() + 600_000 });
    expect(loadSession()?.idToken).toBe("tok");
  });
  it("drops an expired token", () => {
    saveSession({ idToken: "tok", expiresAt: Date.now() - 1000 });
    expect(loadSession()).toBeNull();
    expect(sessionStorage.getItem("saans.session")).toBeNull();
  });
});
