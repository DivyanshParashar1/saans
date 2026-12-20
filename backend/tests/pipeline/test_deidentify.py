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


def test_new_child_grant_does_not_authorize_old_export(world, s3, store):
    from saans.models.people import Consent

    old = world.visit()
    run(visit_record(old))
    assert len(keys(s3)) == 1
    renewed = Consent.model_validate(world.consent.model_dump(exclude={"consent_id", "given_at"}))
    store.put_consent(renewed)
    assert run(event_record(old.visit_id)) == {"batchItemFailures": []}
    assert keys(s3) == []
    world.consent = renewed
    current = world.visit()
    run(visit_record(current))
    assert read(s3, keys(s3)[0])["priorHistory"] == []


def test_sibling_consent_neither_replaces_nor_authorizes_this_visit(world, s3, store):
    from saans.models.people import Consent

    visit = world.visit()
    sibling = Consent.model_validate(
        {
            **world.consent.model_dump(exclude={"consent_id", "given_at"}),
            "child_ids": ["sibling"],
        }
    )
    store.put_consent(sibling)
    run(visit_record(visit))
    assert len(keys(s3)) == 1
    visit.consent_id = sibling.consent_id
    store.save_visit(visit)
    assert run(visit_record(visit)) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_training_flag_without_care_scope_removes_export(world, s3, store):
    visit = world.visit()
    run(visit_record(visit))
    assert len(keys(s3)) == 1
    world.consent.scopes.care_record = False
    store.put_consent(world.consent)
    assert run(visit_record(visit)) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_prior_history_respects_per_visit_opt_out(world, s3):
    world.visit(consent=False)
    current = world.visit()
    run(visit_record(current))
    assert read(s3, keys(s3)[0])["priorHistory"] == []


def consent_record(old=None, new=None):
    from helpers import _img

    from saans.db.codec import to_item

    data = {"SequenceNumber": "consent"}
    if old:
        data["OldImage"] = _img(to_item(old))
    if new:
        data["NewImage"] = _img(to_item(new))
    return {
        "eventName": "MODIFY" if old and new else "REMOVE" if old else "INSERT",
        "eventSourceARN": "arn:aws:dynamodb:ap-southeast-2:1:table/saans-test-consents/stream/2026",
        "dynamodb": data,
    }


def test_consent_stream_withdrawal_removes_all_child_exports_without_visits(world, s3, store):
    first, second = world.visit(), world.visit()
    run(visit_record(first), visit_record(second))
    assert len(keys(s3)) == 2
    inactive = store.withdraw_consent(world.caregiver.caregiver_id, world.consent.consent_id)
    event = consent_record(world.consent, inactive)
    assert run(event, event) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_consent_stream_insert_invalidates_old_copies_and_preserves_siblings(world, s3, store):
    from saans.models.people import Consent

    visit = world.visit()
    run(visit_record(visit))
    sibling = Consent.model_validate(
        {
            **world.consent.model_dump(exclude={"consent_id", "given_at"}),
            "child_ids": ["sibling"],
        }
    )
    store.put_consent(sibling)
    assert run(consent_record(new=sibling)) == {"batchItemFailures": []}
    assert len(keys(s3)) == 1
    updated = Consent.model_validate(world.consent.model_dump(exclude={"consent_id", "given_at"}))
    store.put_consent(updated)
    assert run(consent_record(new=updated)) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_consent_stream_modify_reconciles_removed_child(world, s3, store):
    visit = world.visit()
    run(visit_record(visit))
    revised = world.consent.model_copy(update={"child_ids": ["sibling"]})
    store.put_consent(revised)
    assert run(consent_record(world.consent, revised)) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_consent_remove_cannot_reinstate_previous_grant(world, s3, store):
    from saans.db.tables import CONSENTS
    from saans.models.people import Consent

    first = world.visit()
    run(visit_record(first))
    renewed = Consent.model_validate(world.consent.model_dump(exclude={"consent_id", "given_at"}))
    store.put_consent(renewed)
    world.consent = renewed
    second = world.visit()
    run(visit_record(second))
    assert len(keys(s3)) == 2
    store._t(CONSENTS).delete_item(Key={"caregiverId": renewed.caregiver_id, "consentId": renewed.consent_id})
    assert run(consent_record(old=renewed)) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_delayed_remove_does_not_delete_newer_grant(world, s3, store):
    from saans.db.tables import CONSENTS
    from saans.models.people import Consent

    old = world.consent
    world.consent = Consent.model_validate(old.model_dump(exclude={"consent_id", "given_at"}))
    store.put_consent(world.consent)
    current = world.visit()
    run(visit_record(current))
    store._t(CONSENTS).delete_item(Key={"caregiverId": old.caregiver_id, "consentId": old.consent_id})
    assert run(consent_record(old=old)) == {"batchItemFailures": []}
    assert len(keys(s3)) == 1


def test_withdrawal_during_upload_removes_racing_put(world, s3, store, monkeypatch):
    visit = world.visit()
    original = deidentify._put

    def revoke_then_upload(bucket, key, record):
        inactive = store.withdraw_consent(world.caregiver.caregiver_id, world.consent.consent_id)
        assert run(consent_record(world.consent, inactive)) == {"batchItemFailures": []}
        original(bucket, key, record)

    monkeypatch.setattr(deidentify, "_put", revoke_then_upload)
    assert run(visit_record(visit)) == {"batchItemFailures": []}
    assert keys(s3) == []


def test_retry_markers_are_not_clinical_events():
    assert deidentify._process(None, event_record("START#retry-key"), BUCKET) == "skipped"
