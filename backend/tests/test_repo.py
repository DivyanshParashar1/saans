from datetime import UTC, date, datetime, timedelta

import pytest

from saans.db.repo import Conflict, NotFound
from saans.ids import local_date
from saans.models.enums import (
    ConditionCode,
    EventType,
    FacilityType,
    FindingSource,
    FollowUpOutcome,
    MoDiagnosis,
    MoDisposition,
    ReferralStatus,
    RiskClass,
    SuggestionStatus,
    VisitStatus,
    WorkerRole,
)
from saans.models.events import SuggestionEvent, TurnEvent
from saans.models.people import Caregiver, Child, Consent, ConsentScopes, Facility, HealthWorker, Place
from saans.models.visit import Measured, MoReview, Referral, RulesSnapshot

DAY = date(2026, 12, 17)
PLACE = Place(village="Rampur", district="Shimla", state="Himachal Pradesh")


@pytest.fixture
def world(store):
    phc = store.put_facility(
        Facility(type=FacilityType.PHC, name="PHC Rampur", name_hi="पीएचसी रामपुर", place=PLACE, has_icu=False)
    )
    sc = store.put_facility(
        Facility(
            type=FacilityType.SUB_CENTRE,
            name="SC Kotla",
            name_hi="उप-केंद्र कोटला",
            place=PLACE,
            referral_facility_id=phc.facility_id,
        )
    )
    anm = store.put_worker(
        HealthWorker(
            worker_id="w-anm",
            phone="9800000001",
            name="Sunita",
            title="SISTER",
            role=WorkerRole.ANM,
            facility_id=sc.facility_id,
        )
    )
    mo = store.put_worker(
        HealthWorker(
            worker_id="w-mo",
            phone="9800000002",
            name="Mehta",
            title="DR",
            role=WorkerRole.MO,
            facility_id=phc.facility_id,
        )
    )
    mom = store.put_caregiver(
        Caregiver(
            phone="98765 43210",
            name="Kavita",
            place=PLACE,
            registered_by_worker_id=anm.worker_id,
            registered_at_facility_id=sc.facility_id,
        )
    )
    riya = store.put_child(
        Child(caregiver_id=mom.caregiver_id, name="Riya", sex="F", date_of_birth=date(2026, 3, 20))
    )
    arjun = store.put_child(
        Child(caregiver_id=mom.caregiver_id, name="Arjun", sex="M", date_of_birth=date(2023, 6, 1))
    )
    consent = store.put_consent(
        Consent(
            caregiver_id=mom.caregiver_id,
            child_ids=[riya.child_id, arjun.child_id],
            scopes=ConsentScopes(care_record=True, training_use=True),
            version="v1",
            method="THUMBPRINT",
            witness_worker_id=anm.worker_id,
        )
    )
    return dict(phc=phc, sc=sc, anm=anm, mo=mo, mom=mom, riya=riya, arjun=arjun, consent=consent)


def test_sign_in_and_find_child(store, world):
    assert store.worker_by_phone("+91 98000 00001").worker_id == "w-anm"
    assert store.worker_by_phone("9800000099") is None
    assert [w.worker_id for w in store.workers_at(world["phc"].facility_id, WorkerRole.MO)] == ["w-mo"]
    [(mom, kids)] = store.find_children("09876543210")
    assert mom.name == "Kavita"
    assert [k.name for k in kids] == ["Arjun", "Riya"]  # by date of birth


def test_visit_lifecycle_and_lock(store, world):
    v = store.start_visit(world["riya"], world["anm"], world["consent"], on=DAY)
    assert v.age_months == 8 and v.training_use and "breath_rate" in v.intake.missing_facts
    stale = store.get_visit(v.visit_id)
    v.findings.breath_rate = Measured(value=56, source=FindingSource.COUNTED, by="w-anm")
    store.save_visit(v)
    stale.findings.spo2 = Measured(value=93, source=FindingSource.DEVICE)
    with pytest.raises(Conflict):
        store.save_visit(stale)
    assert store.get_visit(v.visit_id).findings.breath_rate.value == 56
    with pytest.raises(NotFound):
        store.get_visit("nope")


def test_events_and_suggestion_decision(store, world):
    v = store.start_visit(world["riya"], world["anm"], on=DAY)
    store.add_event(
        TurnEvent(
            visit_id=v.visit_id, speaker="AGENT", text_hi="खांसी कितने दिन से है?", target_fact="cough_days"
        )
    )
    sug = SuggestionEvent(visit_id=v.visit_id, label="cough_days", value=4, quote="char din se")
    store.add_event(sug)
    assert [e.type for e in store.events(v.visit_id)] == ["STATUS", "TURN", "SUGGESTION"]
    store.decide_suggestion(v.visit_id, sug.event_id, SuggestionStatus.CONFIRMED, by="w-anm")
    [got] = store.events(v.visit_id, EventType.SUGGESTION)
    assert got.status == SuggestionStatus.CONFIRMED and got.value == 4 and got.decided_by == "w-anm"
    with pytest.raises(NotFound):
        store.decide_suggestion(v.visit_id, "missing", SuggestionStatus.DISMISSED, by="w-anm")


def _assess(store, v, cls, referral_to=None):
    v.rules = RulesSnapshot(risk_class=cls, fired_rules=[], rules_version="t")
    v.follow_up = v.plan_follow_up()
    if referral_to:
        v.referral = Referral(to_facility_id=referral_to)
    v.status = VisitStatus.ASSESSED
    return store.save_visit(v)


def test_referral_board_review_and_history(store, world):
    v = store.start_visit(world["riya"], world["anm"], on=DAY)
    _assess(store, v, RiskClass.REFER_NOW, referral_to=world["phc"].facility_id)
    today = local_date(v.referral.referred_at)
    board = store.referral_board(world["phc"].facility_id, today)
    assert [b.visit_id for b in board] == [v.visit_id]
    assert store.referral_board(world["phc"].facility_id, today - timedelta(days=1)) == []

    store.mark_received(v.visit_id, by="w-mo")
    store.record_mo_review(
        v.visit_id,
        MoReview(
            mo_worker_id="w-mo", diagnosis=MoDiagnosis.SEVERE_PNEUMONIA, disposition=MoDisposition.ADMITTED
        ),
    )
    assert store.get_visit(v.visit_id).referral.status == ReferralStatus.ARRIVED
    riya = store.get_child(world["riya"].child_id)
    assert riya.history_summary.visit_count == 1
    assert riya.history_summary.admissions == 1
    assert riya.history_summary.last_diagnosis == MoDiagnosis.SEVERE_PNEUMONIA
    assert ConditionCode.PREVIOUS_PNEUMONIA_ADMISSION in riya.condition_codes()


def test_follow_ups_due_are_sparse(store, world):
    sc = world["sc"].facility_id
    treat = _assess(store, store.start_visit(world["arjun"], world["anm"], on=DAY), RiskClass.TREAT)
    _assess(store, store.start_visit(world["riya"], world["anm"], on=DAY), RiskClass.HOME_CARE)
    assert [x.visit_id for x in store.follow_ups_due(sc, DAY + timedelta(days=2))] == [treat.visit_id]
    assert len(store.follow_ups_due(sc, DAY + timedelta(days=5))) == 2
    store.record_follow_up(treat.visit_id, FollowUpOutcome.BETTER, by="w-anm")
    assert len(store.follow_ups_due(sc, DAY + timedelta(days=5))) == 1
    arjun = store.get_child(world["arjun"].child_id)
    assert arjun.history_summary.last_outcome == FollowUpOutcome.BETTER


def test_history_newest_first_and_worker_list(store, world):
    ids = []
    for _ in range(3):
        v = store.start_visit(world["arjun"], world["anm"], on=DAY)
        _assess(store, v, RiskClass.HOME_CARE)
        ids.append(v.visit_id)
    assert [v.visit_id for v in store.child_visits(world["arjun"].child_id)] == ids[::-1]
    assert len(store.child_visits(world["arjun"].child_id, limit=2)) == 2
    v = store.get_visit(ids[-1])
    store.set_status(v, VisitStatus.CLOSED, by="w-anm")
    assert store.get_child(world["arjun"].child_id).history_summary.visit_count == 3
    since = datetime.now(UTC) - timedelta(minutes=5)
    assert len(store.worker_visits("w-anm", since=since)) == 3
    assert store.worker_visits("w-anm", since=datetime.now(UTC) + timedelta(days=1)) == []


def test_history_includes_staged_review_and_followup_when_index_lags(store, world, monkeypatch):
    def start():
        return store.start_visit(world["riya"], world["anm"], on=DAY)

    sent = _assess(store, start(), RiskClass.REFER_NOW, referral_to=world["phc"].facility_id)
    treat = _assess(store, start(), RiskClass.TREAT)
    stale = store.get_visit(sent.visit_id)
    monkeypatch.setattr(store, "child_visits", lambda child_id: [])
    store.record_mo_review(
        sent.visit_id,
        MoReview(mo_worker_id="w-mo", diagnosis=MoDiagnosis.PNEUMONIA, disposition=MoDisposition.ADMITTED),
    )
    assert store.get_child(sent.child_id).history_summary.admissions == 1
    monkeypatch.setattr(store, "child_visits", lambda child_id: [stale])
    store.record_follow_up(treat.visit_id, FollowUpOutcome.BETTER, by="w-anm")
    summary = store.get_child(sent.child_id).history_summary
    assert summary.visit_count == 2 and summary.admissions == 1
    assert summary.last_outcome == FollowUpOutcome.BETTER
    assert store.refresh_child_history(sent.child_id).history_summary == summary


def test_concurrent_child_change_cancels_followup_and_preserves_profile(store, world, monkeypatch):
    treat = _assess(store, store.start_visit(world["arjun"], world["anm"], on=DAY), RiskClass.TREAT)
    original = store._history_update

    def concurrent_edit(*args, **kwargs):
        result = original(*args, **kwargs)
        child = store.get_child(treat.child_id)
        child.name = "Updated"
        store.put_child(child)
        return result

    monkeypatch.setattr(store, "_history_update", concurrent_edit)
    with pytest.raises(Conflict):
        store.record_follow_up(treat, FollowUpOutcome.BETTER, by="w-anm")
    assert treat.follow_up.outcome is None
    assert store.get_visit(treat.visit_id).follow_up.outcome is None
    assert store.get_child(treat.child_id).name == "Updated"


def test_withdrawn_consent_blocks_training(store, world):
    store.withdraw_consent(world["mom"].caregiver_id, world["consent"].consent_id)
    c = store.get_consent(world["mom"].caregiver_id, world["consent"].consent_id)
    v = store.start_visit(world["riya"], world["anm"], c, on=DAY)
    assert v.training_use is False
