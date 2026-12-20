"""Validate before persistence and flag invalid records from older clients."""

import pytest

from saans.models.enums import FindingSource
from saans.models.visit import Findings, Measured, MissingFindings


@pytest.mark.parametrize(
    "field,key,value",
    [
        ("spo2", "spo2", 101),
        ("spo2", "spo2", -1),
        ("spo2", "spo2", 95.5),
        ("weightKg", "weight_kg", 0),
        ("weight_kg", "weight_kg", -1),
        ("weightKg", "weight_kg", 1e200),
        ("tempC", "temp_c", float("nan")),
        ("breathRate", "breath_rate", float("inf")),
        ("coughDays", "cough_days", True),
    ],
)
def test_bad_value_is_rejected_before_saving(api, field, key, value):
    vid = api.start_visit()
    before = api.store.get_visit(vid)
    events = api.store.events(vid)
    status, result = api.call(
        "PATCH", f"/visits/{vid}/findings", {"field": field, "value": value, "source": "MANUAL"}
    )
    assert status == 400 and result["error"]["missing"] == [key]
    assert result["error"]["field"] == key
    assert api.store.get_visit(vid) == before
    assert api.store.events(vid) == events


@pytest.mark.parametrize("field,value", [("spo2", 100), ("spo2", 0), ("weightKg", 0.9)])
def test_numeric_boundaries_match_engine(api, field, value):
    status, _ = api.call(
        "PATCH", f"/visits/{api.start_visit()}/findings", {"field": field, "value": value, "source": "MANUAL"}
    )
    assert status == 200


def test_existing_invalid_readings_are_flagged_for_correction():
    readings = Findings(
        weight_kg=Measured[float](value=0, source=FindingSource.MANUAL),
        spo2=Measured[int](value=101, source=FindingSource.MANUAL),
    )
    with pytest.raises(MissingFindings) as error:
        readings.to_rules_input(9)
    assert {"weight_kg", "spo2"} <= set(error.value.missing)
