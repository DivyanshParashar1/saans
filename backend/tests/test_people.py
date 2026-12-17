from datetime import date

import pytest

from saans.models.enums import ConditionCode, ConditionSource
from saans.models.people import Caregiver, Child, Condition, Consent, ConsentScopes, Place


def _place():
    return Place(village="Rampur", district="Shimla", state="Himachal Pradesh")


@pytest.mark.parametrize(
    "raw,expected",
    [("9876543210", "+919876543210"), ("09876543210", "+919876543210"), ("+91 98765 43210", "+919876543210")],
)
def test_phone_normalised(raw, expected):
    c = Caregiver(
        phone=raw, name="Kavita", place=_place(), registered_by_worker_id="w", registered_at_facility_id="f"
    )
    assert c.phone == expected


def test_bad_phone_rejected():
    with pytest.raises(ValueError):
        Caregiver(
            phone="12345",
            name="K",
            place=_place(),
            registered_by_worker_id="w",
            registered_at_facility_id="f",
        )


def test_camel_case_aliases_round_trip():
    c = Caregiver(
        phone="9876543210",
        name="Kavita",
        place=_place(),
        registered_by_worker_id="w",
        registered_at_facility_id="f",
    )
    d = c.model_dump(by_alias=True, mode="json")
    assert "caregiverId" in d and "registeredByWorkerId" in d and "schemaVersion" in d
    assert Caregiver.model_validate(d) == c


def test_child_age_in_months():
    ch = Child(caregiver_id="c", name="Riya", sex="F", date_of_birth=date(2026, 3, 20))
    assert ch.age_months(date(2026, 12, 17)) == 8
    assert ch.age_months(date(2026, 12, 20)) == 9
    with pytest.raises(ValueError):
        ch.age_months(date(2026, 1, 1))


def test_condition_added_once():
    ch = Child(caregiver_id="c", name="Riya", sex="F", date_of_birth=date(2026, 3, 20))
    cond = Condition(code=ConditionCode.PREMATURE, source=ConditionSource.CAREGIVER_REPORTED)
    assert ch.add_condition(cond) is True
    assert ch.add_condition(cond) is False
    assert ch.condition_codes() == {ConditionCode.PREMATURE}


def test_consent_training_flag():
    c = Consent(
        caregiver_id="c",
        child_ids=["x"],
        scopes=ConsentScopes(care_record=True, training_use=True),
        version="v1",
        method="THUMBPRINT",
        witness_worker_id="w",
    )
    assert c.allows_training()
    c.withdrawn_at = c.given_at
    assert not c.allows_training()
