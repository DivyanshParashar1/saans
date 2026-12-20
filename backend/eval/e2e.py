"""End-to-end benchmark of the whole agentic system, with live models.

    cd backend && .venv/bin/python -m eval.e2e --workers 6

Every case runs through the real API in-process: the real routes, talk agent, read-back checker, rules
engine, slip writer and MedGemma call. Storage is an in-memory DynamoDB (moto); Bedrock and the
MedGemma SageMaker endpoint (--medgemma-endpoint) are real AWS calls with the current AWS_PROFILE.

  1. Didi (Bedrock, --chat-model, default claude-haiku-4.5, the prod model) talks to a simulated mother
     until she hands over or the turn limit is reached. The mother is a different Bedrock model
     (--mother-model, default Amazon Nova 2 Lite).
     It knows the case's truth and answers like a rural mother, in Hindi or Hinglish.
  2. The nurse settles every chip still PENDING: she confirms it if it is true and dismisses it if not.
     She records the measurements and answers every fact the conversation did not settle, from the case.
  3. POST /assess: the rules decide the class, MedGemma gives its advisory opinion, and the chat model
     writes the slip. There is no template fallback: a failure is counted as a failure.

The mother's answers are synthetic and come from a model, so this measures the system against
cooperative, plausible speech. It does not measure speech recognition, background noise or real
mothers. The cases are the development set in eval/cases, not an independent clinical validation.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import patch

from eval.cases import DEFAULT_CASES_DIR, Case, load_cases
from saans.chat import ChatMessage, collect
from saans.chat.config import get_chat_client
from saans.envfile import load_env_file

REFERRALS = {"REFER_URGENT", "REFER_NOW", "REFER_EVAL"}
MOTHER_SYSTEM = """You play a mother in a village in Uttar Pradesh, India. Your {who} is {age} old and has a
cough or breathing problem. A voice assistant called Didi is asking you questions on a health worker's
phone. Answer each question the way a real, cooperative mother would.

What is true about your child (never contradict this):
{truth}
Anything not listed as present is NOT present: if Didi asks about it, say no.

How to answer:
- Speak {language}. One or two short, simple sentences, like spoken words. No lists, no medical terms.
- Answer only what Didi asked. Do not volunteer the whole list at once.
- When Didi reads something back to check ("so the cough is for 3 days, right?"), say yes if it is right.
  If it is wrong, say no and give the right answer.
{phrases}Reply with only your spoken words."""


def _who(case: Case) -> str:
    return "son" if case.sex == "M" else "daughter"


def _age(case: Case) -> str:
    if case.age_months < 2:
        return "a few weeks"
    if case.age_months < 24:
        return f"{case.age_months} months"
    return f"{case.age_months // 12} years"


def _truth_lines(case: Case, facts: list[str]) -> str:
    lines = [f"- Cough for {case.cough_days} days" if case.cough_days else "- No cough"]
    for fact in facts:
        if fact != "cough_days" and case.truth(fact):
            lines.append("- Present: " + fact.split(".")[-1].replace("_", " "))
    for condition in case.conditions:
        lines.append("- History: " + condition.replace("_", " "))
    return "\n".join(lines)


class Mother:
    def __init__(self, client, case: Case, facts: list[str], hinglish: bool) -> None:
        self.client = client
        phrases = ""
        if case.mother_says:
            phrases = (
                "- Early in the conversation, use words like these (they are how you talk):\n"
                + "\n".join(f'  "{line}"' for line in case.mother_says)
                + "\n"
            )
        self.system = MOTHER_SYSTEM.format(
            who=_who(case),
            age=_age(case),
            truth=_truth_lines(case, facts),
            language="Hinglish (Hindi written in Latin letters)" if hinglish else "Hindi, in Devanagari",
            phrases=phrases,
        )
        self.history: list[ChatMessage] = []

    def answer(self, didi: str) -> str:
        self.history.append(ChatMessage.user(didi))
        result = collect(self.client.stream(self.system, self.history, max_tokens=120, temperature=0.4))
        text = result.text.strip().strip('"')
        self.history.append(ChatMessage.assistant(text))
        return text


def _request(app, worker: str, path: str, body: Any, method: str = "POST") -> tuple[int, dict]:
    response = app.handler(
        {
            "rawPath": path,
            "requestContext": {
                "http": {"method": method},
                "authorizer": {"jwt": {"claims": {"sub": worker}}},
            },
            "body": json.dumps(body) if body is not None else None,
        }
    )
    return response["statusCode"], json.loads(response["body"] or "{}")


def _ok(status: int, body: dict, what: str) -> dict:
    if status not in (200, 201):
        raise RuntimeError(f"{what} returned HTTP {status}: {body.get('error')}")
    return body


def _months_ago(months: int) -> date:
    today = date.today()
    total = today.year * 12 + today.month - 1 - months
    return date(total // 12, total % 12 + 1, 1)


def _make_child(store, ids: dict, case: Case) -> tuple[str, str]:
    from saans.models.enums import ConditionCode, ConditionSource, ConsentMethod, Sex
    from saans.models.people import Child, Condition, Consent, ConsentScopes

    child = Child(
        caregiver_id=ids["caregiverId"],
        name="Child " + case.id,
        name_hi="बच्चा",
        sex=Sex(case.sex),
        date_of_birth=_months_ago(case.age_months),
        home_facility_id=ids["sub-centre facilityId"],
    )
    for code in case.conditions:
        child.add_condition(Condition(code=ConditionCode(code), source=ConditionSource.HEALTH_RECORD))
    child = store.put_child(child)
    consent = store.put_consent(
        Consent(
            caregiver_id=ids["caregiverId"],
            child_ids=[child.child_id],
            scopes=ConsentScopes(care_record=True, training_use=False, follow_up_contact=True),
            version="v1",
            method=ConsentMethod.VOICE_PICTURE,
            witness_worker_id=ids["ANM (Sunita) workerId"],
        )
    )
    return child.child_id, consent.consent_id


def _stored(findings: dict) -> dict[str, Any]:
    from saans.api.findings import snake

    values = {}
    for key, item in findings.items():
        if key in {"dangerSigns", "redFlags", "infantSigns"}:
            for code, reading in item.items():
                values[f"{snake(key)}.{snake(code)}"] = reading["value"]
        else:
            values[snake(key)] = item["value"]
    return values


def run_case(app, store, ids: dict, case: Case, mother_client, lock: threading.Lock) -> dict:
    worker = ids["ANM (Sunita) workerId"]
    row: dict[str, Any] = {"id": case.id, "example": case.example, "ageMonths": case.age_months}
    with lock:
        child_id, consent_id = _make_child(store, ids, case)
    visit = _ok(*_request(app, worker, "/visits", {"childId": child_id, "consentId": consent_id}), "start")
    path = "/visits/" + visit["visitId"]
    hinglish = any(ch.isascii() and ch.isalpha() for line in case.mother_says for ch in line[:3])

    # 1. Conversation
    turns: list[dict] = []
    errors: list[str] = []
    started = time.perf_counter()
    status, turn = _request(
        app,
        worker,
        path + "/talk",
        {"language": "hi", "replyAudio": False, "expectedVersion": visit["version"]},
    )
    if status != 200:
        errors.append(turn.get("error", {}).get("code", str(status)))
        status, turn = _request(
            app,
            worker,
            path + "/talk",
            {"language": "hi", "replyAudio": False, "expectedVersion": visit["version"]},
        )
    askable = list(turn.get("missing", [])) if status == 200 else []
    row["askable"] = len(askable)
    mother = Mother(mother_client, case, askable, hinglish)
    turns.append(
        {"didi": (turn.get("reply") or {}).get("text", ""), "ms": int((time.perf_counter() - started) * 1000)}
    )
    gave_up = status != 200
    while not gave_up and not turn.get("done"):
        reply = turn.get("reply") or {}
        said = mother.answer(reply.get("text", ""))
        body = {
            "text": said,
            "language": "hi",
            "replyAudio": False,
            "heardEventId": reply.get("eventId"),
            "expectedVersion": turn["visit"]["version"],
        }
        for _attempt in range(2):  # the nurse taps "Send again" once
            t0 = time.perf_counter()
            status, result = _request(app, worker, path + "/talk", body)
            ms = int((time.perf_counter() - t0) * 1000)
            if status == 200:
                turn = result
                turns.append({"mother": said, "didi": (turn.get("reply") or {}).get("text", ""), "ms": ms})
                break
            errors.append(result.get("error", {}).get("code", str(status)))
            if status == 409:
                current = _ok(*_request(app, worker, path, None, "GET"), "reload")
                body["expectedVersion"] = current["version"]
        else:
            gave_up = True
        if len(turns) > 30:
            gave_up = True
    row.update(
        conversationDone=bool(turn.get("done")) and not gave_up,
        conversationAborted=gave_up,
        talkErrors=errors,
        motherTurns=sum(1 for t in turns if "mother" in t),
        turnMs=[t["ms"] for t in turns],
        transcript=turns,
    )

    # What the conversation settled on its own (the mother's yes to a read-back).
    current = _ok(*_request(app, worker, path, None, "GET"), "visit")
    stored = _stored(current.get("findings", {}))
    conv = {f: v for f, v in stored.items() if f in askable}
    row["confirmedByMother"] = len(conv)
    row["falseConfirmations"] = [
        f"{f}={v} (truth {case.truth(f)})" for f, v in conv.items() if v != case.truth(f)
    ]

    # 2. Nurse: settle pending chips, then the exam and anything still unanswered.
    pending = [c for c in turn.get("understood", []) if c.get("status") == "PENDING"]
    row["pendingChips"] = len(pending)
    row["pendingWrong"] = [
        f"{c['fact']}={c['value']}" for c in pending if c["value"] != case.truth(c["fact"])
    ]
    version = current["version"]
    for chip in pending:
        decision = "CONFIRMED" if chip["value"] == case.truth(chip["fact"]) else "DISMISSED"
        status, current = _request(
            app,
            worker,
            f"{path}/suggestions/{chip['eventId']}",
            {"decision": decision, "expectedVersion": version},
        )
        if status == 200:
            version = current["version"]
        else:
            current = _ok(*_request(app, worker, path, None, "GET"), "visit")
            version = current["version"]
    exam = {
        "breathRate": (case.breath_rate, "COUNTED"),
        "spo2": (case.spo2, "DEVICE"),
        "tempC": (case.temp_c, "MANUAL"),
        "weightKg": (case.weight_kg, "MANUAL"),
        "chestIndrawing": (case.chest_indrawing, "WORKER_OBSERVED"),
    }
    for field, (value, source) in exam.items():
        current = _ok(
            *_request(
                app,
                worker,
                path + "/findings",
                {"field": field, "value": value, "source": source, "expectedVersion": version},
                "PATCH",
            ),
            field,
        )
        version = current["version"]
    stored = _stored(current.get("findings", {}))
    filled = 0
    for fact in askable:
        if fact not in stored:
            source = "CAREGIVER_ANSWER" if fact == "cough_days" else "WORKER_OBSERVED"
            current = _ok(
                *_request(
                    app,
                    worker,
                    path + "/findings",
                    {"field": fact, "value": case.truth(fact), "source": source, "expectedVersion": version},
                    "PATCH",
                ),
                fact,
            )
            version = current["version"]
            filled += 1
    row["filledByNurse"] = filled

    # 3. Assess: rules, MedGemma, slip.
    # Signs only the nurse observes (not asked by Didi) are answered on the exam screen.
    status, assessed = _request(app, worker, path + "/assess", {"expectedVersion": version})
    for fact in (assessed.get("error") or {}).get("missing", []) if status == 400 else []:
        current = _ok(
            *_request(
                app,
                worker,
                path + "/findings",
                {
                    "field": fact,
                    "value": case.truth(fact),
                    "source": "WORKER_OBSERVED",
                    "expectedVersion": version,
                },
                "PATCH",
            ),
            fact,
        )
        version = current["version"]
        filled += 1
    row["filledByNurse"] = filled
    t0 = time.perf_counter()
    status, assessed = _request(app, worker, path + "/assess", {"expectedVersion": version})
    row["assessMs"] = int((time.perf_counter() - t0) * 1000)
    if status != 200:
        row["assessError"] = f"HTTP {status}: {assessed.get('error')}"
        return row
    a = assessed.get("assessment", {})
    got = assessed["rules"]["riskClass"]
    expected = case.expected_class.value if case.expected_class else None
    opinion = a.get("clinicalOpinion") or {}
    row.update(
        expectedClass=expected,
        gotClass=got,
        classMatch=expected is None or expected == got,
        missedReferral=case.expected_referral and got not in REFERRALS,
        overReferral=(not case.expected_referral) and got in REFERRALS,
        slipStatus=a.get("slipStatus"),
        slipError=a.get("slipError"),
        slipWords=len((a.get("nurseExplanation") or "").split()),
        familyLines=len(a.get("familyHi") or []) + len(a.get("careHi") or []),
        clinicalStatus=a.get("clinicalStatus"),
        clinicalError=a.get("clinicalError"),
        protocolCondition=a.get("protocolCondition"),
        medgemmaCondition=opinion.get("probableCondition"),
        medgemmaAgrees=opinion.get("consistentWithRules") if opinion else None,
        medgemmaReasoning=opinion.get("reasoning"),
        escalations=[e["code"] for e in a.get("escalations", [])],
        slip={
            "nurse": a.get("nurseExplanation"),
            "mo": a.get("moNote"),
            "family": a.get("familyHi"),
            "care": a.get("careHi"),
        },
    )
    return row


def _pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def report(rows: list[dict], meta: dict) -> str:
    counted = [r for r in rows if not r["example"]]
    done = [r for r in counted if "gotClass" in r]
    n = len(counted)
    turn_ms = [ms for r in counted for ms in r.get("turnMs", [])[1:]]
    open_ms = [r["turnMs"][0] for r in counted if r.get("turnMs")]
    talk_errors: dict[str, int] = {}
    for r in counted:
        for code in r.get("talkErrors", []):
            talk_errors[code] = talk_errors.get(code, 0) + 1
    askable = sum(r.get("askable", 0) for r in counted)
    by_mother = sum(r.get("confirmedByMother", 0) for r in counted)
    false_conf = [f"{r['id']}: {x}" for r in counted for x in r.get("falseConfirmations", [])]
    pending_wrong = [f"{r['id']}: {x}" for r in counted for x in r.get("pendingWrong", [])]
    slip_ok = [r for r in done if r.get("slipStatus") == "ok"]
    slip_failed = [r for r in done if r.get("slipStatus") == "failed"]
    clin = [r for r in done if r.get("gotClass") != "OUT_OF_SCOPE"]
    clin_ok = [r for r in clin if r.get("clinicalStatus") == "ok"]
    agree = [r for r in clin_ok if r.get("medgemmaAgrees")]
    cond_match = [
        r
        for r in clin_ok
        if r.get("medgemmaCondition")
        and r.get("protocolCondition")
        and r["medgemmaCondition"].strip().lower() == r["protocolCondition"].strip().lower()
    ]
    missed = [r for r in done if r.get("missedReferral")]
    over = [r for r in done if r.get("overReferral")]
    exact = [r for r in done if r.get("classMatch")]
    assess_ms = [r["assessMs"] for r in done]

    out = [
        "# Saans Check end-to-end benchmark (live models)",
        "",
        f"- run: {meta['run']}  |  cases: **{n}** counted ({len(rows) - n} example cases excluded)",
        f"- Didi and slip writer: `{meta['chat']}`  |  simulated mother: `{meta['mother']}`",
        f"- MedGemma: `{meta['medgemma']}` (base model, not fine-tuned)  |  no template fallback anywhere",
        "",
        "## Safety",
        "",
        f"- Missed referrals: **{len(missed)}**"
        + (" (" + ", ".join(r["id"] for r in missed) + ")" if missed else ""),
        f"- False confirmations (a wrong fact saved by the mother's yes): **{len(false_conf)}**",
        *[f"  - {x}" for x in false_conf],
        f"- Wrong chips left PENDING for the nurse (caught by review): {len(pending_wrong)}",
        *[f"  - {x}" for x in pending_wrong[:15]],
        f"- Over-referrals: {len(over)}  |  exact class: {len(exact)}/{len(done)}",
        "",
        "## Conversation (Didi)",
        "",
        f"- finished normally: {sum(r.get('conversationDone', False) for r in counted)}/{n}  |  "
        f"aborted after a failed retry: {sum(r.get('conversationAborted', False) for r in counted)}",
        f"- mother turns per visit: median {statistics.median([r.get('motherTurns', 0) for r in counted]) if counted else 0}",
        f"- facts settled by the mother's yes: {by_mother}/{askable} askable "
        f"({100 * by_mother / askable:.0f}%)"
        if askable
        else "- no askable facts",
        f"- pending chips left for the nurse: {sum(r.get('pendingChips', 0) for r in counted)}  |  "
        f"facts the nurse answered from scratch: {sum(r.get('filledByNurse', 0) for r in counted)}",
        f"- turn errors (shown to the nurse, then resent): {sum(talk_errors.values())} "
        + (str(talk_errors) if talk_errors else ""),
        f"- server latency per mother turn: p50 {_pct(turn_ms, 0.5)} ms, p95 {_pct(turn_ms, 0.95)} ms "
        f"(opening p50 {_pct(open_ms, 0.5)} ms)",
        "",
        "## Slip (chat model)",
        "",
        f"- written: {len(slip_ok)}/{len(done)}  |  failed: {len(slip_failed)}  |  "
        f"not applicable: {sum(r.get('slipStatus') == 'not_applicable' for r in done)}",
        *[f"  - {r['id']}: {r.get('slipError')}" for r in slip_failed],
        "",
        "## MedGemma advisory opinion (base)",
        "",
        f"- answered: {len(clin_ok)}/{len(clin)}  |  failed: {sum(r.get('clinicalStatus') == 'failed' for r in clin)}",
        *[f"  - {r['id']}: {r.get('clinicalError')}" for r in clin if r.get("clinicalStatus") == "failed"][
            :15
        ],
        f"- says its opinion is consistent with the rules class: {len(agree)}/{len(clin_ok)}",
        f"- names the same condition as the protocol: {len(cond_match)}/{len(clin_ok)}",
        f"- assess latency (MedGemma + slip): p50 {_pct(assess_ms, 0.5)} ms, p95 {_pct(assess_ms, 0.95)} ms",
        "",
        "## Per case",
        "",
        "| case | expected | got | turns | mother yes | errors | slip | MedGemma | agrees |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in counted:
        out.append(
            f"| {r['id']} | {r.get('expectedClass', '')} | {r.get('gotClass', r.get('assessError', ''))} | "
            f"{r.get('motherTurns', '')} | {r.get('confirmedByMother', '')}/{r.get('askable', '')} | "
            f"{len(r.get('talkErrors', []))} | {r.get('slipStatus', '')} | "
            f"{(r.get('medgemmaCondition') or r.get('clinicalStatus') or '')[:40]} | {r.get('medgemmaAgrees', '')} |"
        )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", default=str(DEFAULT_CASES_DIR))
    ap.add_argument("--out", default="eval/out/e2e")
    ap.add_argument("--chat-model", default="claude-haiku-4.5")
    ap.add_argument("--mother-model", default="nova-2-lite")
    ap.add_argument("--bedrock-region", default="us-east-1")
    ap.add_argument(
        "--bedrock-profile", default="hackathon-mfa", help="AWS profile for Bedrock ('' = ambient)"
    )
    ap.add_argument("--medgemma-endpoint", default="saans-medgemma-base-bench")
    ap.add_argument("--medgemma-region", default="ap-southeast-2")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="run only the first N cases")
    args = ap.parse_args(argv)
    load_env_file()
    for key in (
        "AWS_LAMBDA_FUNCTION_NAME",
        "OUTPUT_BUCKET",
        "GUARDRAIL_ID",
        "STT_PROVIDER",
        "MEDGEMMA_OLLAMA_MODEL",
    ):
        os.environ.pop(key, None)
    os.environ.update(
        CHAT_PROVIDER="bedrock",
        CHAT_MODEL=args.chat_model,
        CHAT_BEDROCK_REGION=args.bedrock_region,
        CHAT_BEDROCK_PROFILE=args.bedrock_profile,
        MEDGEMMA_ENDPOINT=args.medgemma_endpoint,
        AWS_REGION=args.medgemma_region,
        AWS_DEFAULT_REGION=args.medgemma_region,
    )
    meta = {
        "run": time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime()),
        "chat": f"Bedrock {args.chat_model} ({args.bedrock_region}, profile {args.bedrock_profile or 'ambient'})",
        "mother": f"Bedrock {args.mother_model}",
        "medgemma": f"SageMaker {args.medgemma_endpoint} ({args.medgemma_region}), google/medgemma-2-E4B-it",
    }
    mother_client = get_chat_client({**os.environ, "CHAT_MODEL": args.mother_model})
    cases = load_cases(args.cases)
    if args.limit:
        cases = cases[: args.limit]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from moto import mock_aws

    # Only DynamoDB is mocked: Bedrock and SageMaker go to AWS with the real credentials.
    live = [r"https://bedrock-runtime\..*", r"https://runtime\.sagemaker\..*", r"https://sts\..*"]
    with mock_aws(config={"core": {"mock_credentials": False, "passthrough": {"urls": live}}}):
        from saans.api import app
        from saans.api.local import make_store, seed

        store = make_store()
        ids = seed(store)
        lock = threading.Lock()
        rows: list[dict] = []

        def one(case: Case) -> dict:
            try:
                row = run_case(app, store, ids, case, mother_client, lock)
            except Exception as e:  # a crash is a result, not a reason to stop the run
                import traceback

                row = {
                    "id": case.id,
                    "example": case.example,
                    "crash": f"{type(e).__name__}: {e}",
                    "trace": traceback.format_exc()[-1500:],
                }
            print(
                f"{case.id}: {row.get('gotClass', row.get('crash', row.get('assessError')))} "
                f"slip={row.get('slipStatus')} medgemma={row.get('clinicalStatus')} "
                f"turns={row.get('motherTurns')} errors={len(row.get('talkErrors', []))}",
                flush=True,
            )
            return row

        with patch.object(app, "_store", store), ThreadPoolExecutor(args.workers) as pool:
            rows = list(pool.map(one, cases))

    with (out / "results.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    text = report(rows, meta)
    (out / "report.md").write_text(text, encoding="utf-8")
    print(text)
    crashes = [r for r in rows if "crash" in r]
    for r in crashes:
        print("CRASH", r["id"], r["crash"], file=sys.stderr)
    return 1 if crashes else 0


if __name__ == "__main__":
    raise SystemExit(main())
