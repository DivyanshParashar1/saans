from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from saans.db.codec import from_item, to_item
from saans.db.tables import ALL_TABLES, create_table_kwargs
from saans.models.enums import FindingSource
from saans.models.visit import Findings, Measured, Visit

TEMPLATE = Path(__file__).resolve().parents[2] / "infra" / "template.yaml"


def _keys(schema):
    return {k["KeyType"]: k["AttributeName"] for k in schema}


def test_template_matches_table_specs():
    resources = yaml.safe_load(TEMPLATE.read_text())["Resources"]
    tables = {
        r["Properties"]["TableName"]["Fn::Sub"].removeprefix("saans-${Stage}-"): r["Properties"]
        for r in resources.values()
        if r["Type"] == "AWS::DynamoDB::Table"
    }
    assert set(tables) == {s.name for s in ALL_TABLES}
    for spec in ALL_TABLES:
        want = create_table_kwargs(spec)
        got = tables[spec.name]
        assert _keys(got["KeySchema"]) == _keys(want["KeySchema"]), spec.name
        assert sorted(a["AttributeName"] for a in got["AttributeDefinitions"]) == spec.key_attributes(), (
            spec.name
        )
        want_ix = {i["IndexName"]: _keys(i["KeySchema"]) for i in want.get("GlobalSecondaryIndexes", [])}
        got_ix = {i["IndexName"]: _keys(i["KeySchema"]) for i in got.get("GlobalSecondaryIndexes", [])}
        assert got_ix == want_ix, spec.name
        assert got.get("StreamSpecification", {}).get("StreamViewType") == spec.stream, spec.name
        assert got["BillingMode"] == "PAY_PER_REQUEST"
        assert got["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"] is True


def test_codec_round_trip_with_floats_and_sparse_keys():
    v = Visit(
        child_id="c",
        caregiver_id="g",
        worker_id="w",
        facility_id="F",
        visit_date=date(2026, 12, 17),
        age_months=9,
        findings=Findings(
            temp_c=Measured(value=38.5, source=FindingSource.DEVICE),
            breath_rate=Measured(value=52, source=FindingSource.COUNTED),
        ),
    )
    item = to_item(v)
    assert item["findings"]["tempC"]["value"] == Decimal("38.5")
    assert "referralTo" not in item and "followUpDue" not in item
    back = from_item(Visit, item)
    assert back.findings.temp_c.value == 38.5 and back.findings.breath_rate.value == 52
    assert back == v
