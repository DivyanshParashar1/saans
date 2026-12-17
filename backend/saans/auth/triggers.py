"""Cognito custom-auth triggers for a 4-digit PIN (CUSTOM_AUTH flow).

Flow: client calls InitiateAuth(CUSTOM_AUTH, USERNAME=phone) -> define issues CUSTOM_CHALLENGE ->
create attaches the stored hash privately -> client answers with the PIN -> verify compares.
Three wrong answers fail the sign-in.
"""

from __future__ import annotations

from saans.auth.pin import valid_pin, verify_pin

MAX_ATTEMPTS = 3
CHALLENGE = "CUSTOM_CHALLENGE"


def define_auth_challenge(event: dict, context=None) -> dict:
    req, resp = event["request"], event["response"]
    session = req.get("session") or []
    if req.get("userNotFound"):
        resp.update(failAuthentication=True, issueTokens=False)
    elif not session:
        resp.update(challengeName=CHALLENGE, issueTokens=False, failAuthentication=False)
    elif session[-1].get("challengeName") == CHALLENGE and session[-1].get("challengeResult") is True:
        resp.update(issueTokens=True, failAuthentication=False)
    elif len(session) >= MAX_ATTEMPTS:
        resp.update(issueTokens=False, failAuthentication=True)
    else:
        resp.update(challengeName=CHALLENGE, issueTokens=False, failAuthentication=False)
    return event


def create_auth_challenge(event: dict, context=None) -> dict:
    attrs = event["request"].get("userAttributes") or {}
    event["response"]["publicChallengeParameters"] = {"hint": "Enter your 4-digit PIN"}
    event["response"]["privateChallengeParameters"] = {"pinHash": attrs.get("custom:pin_hash", "")}
    return event


def verify_auth_challenge(event: dict, context=None) -> dict:
    answer = (event["request"].get("challengeAnswer") or "").strip()
    stored = (event["request"].get("privateChallengeParameters") or {}).get("pinHash")
    ok = valid_pin(answer) and verify_pin(answer, stored)
    event["response"]["answerCorrect"] = ok
    return event
