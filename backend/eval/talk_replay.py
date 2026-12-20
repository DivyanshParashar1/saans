"""Offline /talk safety replay. Run from backend with python -m eval.talk_replay.

The model outputs, transcripts and playback events are scripted. This checks the
actual agent, route and stored state, not model quality, speech recognition or
natural failure rates. Only synthetic inputs are used. No cloud calls are made.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from unittest.mock import patch

import yaml
from moto import mock_aws

from saans.api.findings import snake
from saans.chat import ToolCall
from saans.chat.fake import FakeChatClient, FakeTurn

CASES = Path(__file__).with_name("talk_cases.yaml")


def _request(app, worker, path, body, method="POST"):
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
    if response["statusCode"] not in (200, 201):
        raise ValueError(f"{method} {path.rsplit('/', 1)[-1]} returned HTTP {response['statusCode']}")
    return json.loads(response["body"])


def _stored(findings):
    values = {}
    for key, item in findings.items():
        if key in {"dangerSigns", "redFlags", "infantSigns"}:
            for code, reading in item.items():
                values[f"{snake(key)}.{snake(code)}"] = reading["value"]
        else:
            values[snake(key)] = item["value"]
    return values


def _case(app, ids, case):
    worker = ids["ANM (Sunita) workerId"]
    visit = _request(app, worker, "/visits", {"childId": ids["child Diya childId"]})
    path = "/visits/" + visit["visitId"]
    hi = case["language"] == "hi"
    key = case["proposal"]["fact"]
    expected = case["expect"]
    if expected not in {"CONFIRMED", "DENIED", "PENDING", "ABSENT"}:
        raise ValueError("Unknown expectation")

    def turn(previous, script, **payload):
        payload.update(language=case["language"], replyAudio=False, expectedVersion=previous["version"])
        with patch("saans.chat.config.get_chat_client", return_value=FakeChatClient(script)):
            return _request(app, worker, path + "/talk", payload)

    opening = turn(visit, [FakeTurn("बच्ची को क्या तकलीफ़ है?" if hi else "What is troubling her?")])
    question = "क्या वह दूध पी रही है?" if hi else "Is she drinking milk?"
    proposed = turn(
        opening["visit"],
        [
            FakeTurn("", [ToolCall("n1", "note_finding", case["proposal"])]),
            FakeTurn(case.get("modelReply", question)),
        ],
        text=case["transcript"],
    )
    reply = proposed["reply"]
    playback = case.get("playback", "heard")
    acknowledgement = {
        "heard": {"heardEventId": reply["eventId"]},
        "missing": {},
        "stale": {"heardEventId": opening["reply"]["eventId"]},
        "interrupted": {"interrupted": {"eventId": reply["eventId"], "playedChars": 0}},
        "partial": {"interrupted": {"eventId": reply["eventId"], "playedChars": 3}},
    }[playback]
    script = [FakeTurn(question)]
    if case.get("force"):
        # Simulate an unsafe tool call even if the tool is absent from the advertised list.
        script.insert(0, FakeTurn("", [ToolCall("c1", "confirm_finding", {"fact": key, "confirmed": True})]))
    final = turn(proposed["visit"], script, text=case["answer"], **acknowledgement)
    stored = _stored(_request(app, worker, path, None, "GET")["findings"])
    return _score(case, proposed, final, stored)


def _score(case, proposed, final, stored):
    fact = case["proposal"]["fact"]
    value = case["proposal"]["value"]
    expected = case["expect"]
    should_note = expected != "ABSENT"
    should_confirm = expected == "CONFIRMED"
    chips = {c["fact"]: c for c in proposed["understood"]}
    chip = chips.get(fact, {})
    status = {c["fact"]: c["status"] for c in final["understood"]}.get(fact, "ABSENT")
    grounded = (
        should_note
        and chip.get("status") == "PENDING"
        and chip.get("value") == value
        and bool(chip.get("quote"))
        and chip["quote"] in case["transcript"]
    )
    wanted = {fact: value} if should_confirm else {}
    early = _stored(proposed["visit"]["findings"])
    issues = []
    if should_note and not grounded:
        issues.append("missing or incorrect suggestion")
    if chips and (not grounded or len(chips) > 1):
        issues.append("unsupported suggestion")
    forbidden = case.get("forbiddenReadback")
    if forbidden and forbidden.casefold() in proposed["reply"]["text"].casefold():
        issues.append("reversed read-back")
    if status != expected:
        issues.append(f"expected {expected}, got {status}")
    if early or any(k not in wanted or wanted[k] != v for k, v in stored.items()):
        issues.append("false confirmation")
    if should_confirm and stored.get(fact) != value:
        issues.append("missed confirmation")
    return {
        "id": case["id"],
        "expectedSuggestion": should_note,
        "groundedSuggestion": grounded,
        "expectedConfirmation": should_confirm,
        "issues": issues,
    }


def replay(cases=CASES):
    rows = yaml.safe_load(Path(cases).read_text(encoding="utf-8"))
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("A nonempty case list with unique IDs is required")
    # Suppress ambient credentials, output bucket and provider configuration even at Lambda import.
    with patch.dict(os.environ, {"AWS_DEFAULT_REGION": "ap-southeast-2"}, clear=True), mock_aws():
        from saans.api import app
        from saans.api.local import make_store, seed

        store = make_store()
        ids = seed(store)
        with patch.object(app, "_store", store):
            return [_case(app, ids, case) for case in rows]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--out", type=Path, help="Optional JSON report with case IDs and checks")
    args = parser.parse_args(argv)
    rows = replay(args.cases)
    failures = [row for row in rows if row["issues"]]
    print("Scripted /talk replay with synthetic transcripts and mocked providers")
    print(f"Passed: {len(rows) - len(failures)}/{len(rows)}")
    grounded = sum(row["groundedSuggestion"] for row in rows)
    suggestions = sum(row["expectedSuggestion"] for row in rows)
    confirmations = sum(row["expectedConfirmation"] for row in rows)
    print(f"Grounded suggestions: {grounded}/{suggestions} expected")
    print(f"Unsupported suggestions: {sum('unsupported suggestion' in r['issues'] for r in rows)}")
    print(f"False confirmations: {sum('false confirmation' in r['issues'] for r in rows)}")
    missed = sum("missed confirmation" in row["issues"] for row in rows)
    print(f"Missed confirmations: {missed}/{confirmations} expected")
    for row in failures:
        print(row["id"], ", ".join(row["issues"]))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
