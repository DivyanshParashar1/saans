from saans.auth.pin import hash_pin
from saans.auth.triggers import create_auth_challenge, define_auth_challenge, verify_auth_challenge


def define(session, not_found=False):
    ev = {"request": {"session": session, "userNotFound": not_found}, "response": {}}
    return define_auth_challenge(ev)["response"]


def wrong():
    return {"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False}


def test_first_call_issues_challenge():
    r = define([])
    assert r["challengeName"] == "CUSTOM_CHALLENGE" and not r["issueTokens"] and not r["failAuthentication"]


def test_correct_answer_issues_tokens():
    r = define([{"challengeName": "CUSTOM_CHALLENGE", "challengeResult": True}])
    assert r["issueTokens"] is True and r["failAuthentication"] is False


def test_retry_then_fail_after_three_wrong():
    assert define([wrong()])["challengeName"] == "CUSTOM_CHALLENGE"
    assert define([wrong(), wrong()])["challengeName"] == "CUSTOM_CHALLENGE"
    r = define([wrong(), wrong(), wrong()])
    assert r["failAuthentication"] is True and not r["issueTokens"]


def test_unknown_user_fails():
    assert define([], not_found=True)["failAuthentication"] is True


def test_create_keeps_hash_private():
    h = hash_pin("4321", iterations=1000)
    ev = {"request": {"userAttributes": {"custom:pin_hash": h}}, "response": {}}
    out = create_auth_challenge(ev)["response"]
    assert out["privateChallengeParameters"]["pinHash"] == h
    assert h not in str(out["publicChallengeParameters"])


def verify(answer, stored):
    ev = {
        "request": {"challengeAnswer": answer, "privateChallengeParameters": {"pinHash": stored}},
        "response": {},
    }
    return verify_auth_challenge(ev)["response"]["answerCorrect"]


def test_verify():
    h = hash_pin("4321", iterations=1000)
    assert verify("4321", h) is True
    assert verify("0000", h) is False
    assert verify("43210", h) is False
    assert verify("", h) is False
    assert verify("4321", "") is False
