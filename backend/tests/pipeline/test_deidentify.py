import json
from datetime import date

from helpers import BUCKET, PII, SECRET, event_record, keys, read, visit_record

from saans.models.enums import SuggestionStatus, VisitStatus
from saans.pipeline import deidentify
from saans.pipeline.record import hmac_key


def run(*records):
    return deidentify.handler({"Records": list(records)}, None)


def test_writes_on_assessed_with_consent(world, s3):
    v = world.visit()
    assert run(visit_record(v)) == {"batchItemFailures": []}
    rk = hmac_key(SECRET, v.visit_id)
    assert keys(s3) == [f"training/deidentified/visits/dt=2026-12-10/{rk}.json"]
    r = read(s3, keys(s3)[0])
    assert r["recordKey"] == rk
    assert r["childKey"] == hmac_key(SECRET, world.child.child_id)
    assert (r["ageMonths"], r["sex"], r["district"], r["month"], r["season"]) == (
        10,
        "M",
        "Lucknow",
        "2026-12",
        "winter",
    )
    assert r["rules"]["riskClass"] == "TREAT"
    assert r["findings"]["breath_rate"] == {"value": 52, "source": "COUNTED"}
    assert r["findings"]["danger_signs.convulsions"]["value"] is False
    assert r["assessment"]["modelId"] == "medgemma"
    assert r["moDiagnosis"] is None and r["priorHistory"] == []


def test_skips_before_assessed(world, s3):
    v = world.visit(status=VisitStatus.REVIEW)
    run(visit_record(v))
    assert keys(s3) == []


def test_skips_without_consent(world, s3):
    v = world.visit(consent=False)
    assert run(visit_record(v)) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_deletes_when_consent_withdrawn(world, s3, store):
    v = world.visit()
    run(visit_record(v))
    assert len(keys(s3)) == 1
    store.withdraw_consent(world.caregiver.caregiver_id, world.consent.consent_id)
    run(visit_record(v))
    assert keys(s3) == []
    run(visit_record(v))  # idempotent


def test_deletes_when_training_use_turned_off(world, s3, store):
    v = world.visit()
    run(visit_record(v))
    v = store.get_visit(v.visit_id)
    v.training_use = False
    store.save_visit(v)
    run(visit_record(v))
    assert keys(s3) == []


def test_deletes_on_remove(world, s3):
    v = world.visit()
    run(visit_record(v))
    assert len(keys(s3)) == 1
    run(visit_record(v, name="REMOVE"))
    assert keys(s3) == []


def test_rewrites_after_mo_review_same_key(world, s3):
    v = world.visit()
    run(visit_record(v))
    before = keys(s3)
    v = world.review(v)
    run(visit_record(v))
    assert keys(s3) == before
    r = read(s3, before[0])
    assert (r["moDiagnosis"], r["disposition"], r["followUpOutcome"]) == (
        "PNEUMONIA",
        "TREATED_SENT_HOME",
        "BETTER",
    )


def test_event_record_triggers_rebuild_with_decided_suggestions(world, s3):
    v = world.visit()
    world.suggest(v, SuggestionStatus.CONFIRMED, "cough_days")
    world.suggest(v, SuggestionStatus.DISMISSED, "danger_signs.convulsions")
    world.suggest(v, SuggestionStatus.SUGGESTED, "spo2")  # undecided: not a label yet
    assert run(event_record(v.visit_id)) == {"batchItemFailures": []}
    r = read(s3, keys(s3)[0])
    assert sorted((s["label"], s["status"]) for s in r["suggestions"]) == [
        ("cough_days", "CONFIRMED"),
        ("danger_signs.convulsions", "DISMISSED"),
    ]


def test_prior_history_of_same_child(world, s3):
    first = world.visit(on=date(2026, 6, 1))
    first = world.review(first)
    second = world.visit(on=date(2026, 12, 10))
    run(visit_record(second))
    r = read(s3, keys(s3)[0])
    assert r["priorHistory"] == [
        {"riskClass": "TREAT", "moDiagnosis": "PNEUMONIA", "followUpOutcome": "BETTER", "ageMonths": 4}
    ]
    assert set(r["priorHistory"][0]) == {"riskClass", "moDiagnosis", "followUpOutcome", "ageMonths"}


def test_no_pii_anywhere_in_output(world, s3):
    v = world.visit()
    world.suggest(v)
    world.review(v)
    run(visit_record(v), event_record(v.visit_id))
    text = s3.get_object(Bucket=BUCKET, Key=keys(s3)[0])["Body"].read().decode()
    assert "[NAME]" in text and "[PHONE]" in text
    for secret in PII + [v.visit_id, world.child.child_id, world.caregiver.caregiver_id, "2026-12-10"]:
        assert secret not in text, secret
    json.loads(text)


def test_partial_batch_failure_reported(world, s3):
    v = world.visit()
    bad = event_record(v.visit_id, seq="bad")
    bad["eventSourceARN"] = "arn:aws:dynamodb:ap-southeast-2:1:table/other/stream/1"
    out = run(visit_record(v, seq="good"), bad)
    assert out == {"batchItemFailures": [{"itemIdentifier": "bad"}]}
    assert len(keys(s3)) == 1
