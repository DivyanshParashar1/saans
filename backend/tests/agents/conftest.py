from datetime import date

import pytest

from saans.models.enums import Relation, Sex
from saans.models.people import Caregiver, Child, Place


@pytest.fixture
def caregiver():
    return Caregiver(
        caregiver_id="g1",
        phone="9876543210",
        name="Kavita",
        name_hi="कविता",
        relation=Relation.MOTHER,
        place=Place(district="Kangra", state="HP"),
        registered_by_worker_id="w1",
        registered_at_facility_id="F1",
    )


@pytest.fixture
def child():
    return Child(
        child_id="c1",
        caregiver_id="g1",
        name="Aarav",
        name_hi="आरव",
        sex=Sex.M,
        date_of_birth=date(2026, 3, 1),
    )
