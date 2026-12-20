"""District report, including the actual DynamoDB GSI and the HTTP role check."""

import json
from datetime import date, timedelta

import pytest

from saans.db import tables
from saans.db.repo import AnalyticsUnavailable

END = date(2026, 12, 19)
PATH = "/analytics/district"
MO = "dev-mo-mehta"


@pytest.fixture
def report(api, monkeypatch):
    monkeypatch.setattr("saans.api.district.today", lambda: END)
    return lambda **query: api.call("GET", PATH, who=MO, query=query)


def add(api, child, ago=0, risk="TREAT", facility=None, status="ASSESSED", **more):
    table = api.store._t(tables.VISITS)
    table.put_item(
        Item={
            "visitId": f"private-{table.item_count}",
            "visitDate": (END - timedelta(days=ago)).isoformat(),
            "facilityId": facility or api.ids["sub-centre facilityId"],
            "childId": child,
            "caregiverId": f"family-{child}",
            "status": status,
            "rules": {"riskClass": risk},
            "complaint": {"transcript": "private complaint"},
            **more,
        }
    )


def test_access_and_empty_period(api, report):
    assert api.call("GET", PATH)[0] == 403
    for invalid in ({"days": "31"}, {"district": "Lucknow"}, {"facilityId": "other"}, {"date": "2020-01-01"}):
        assert report(**invalid)[0] == 400
    status, result = report(days="30")
    assert status == 200
    assert len(result["trend"]) == 30 and result["startDate"] == "2026-11-20"
    assert result["facilityCount"] == 2 and result["reportingFacilities"] == 0
    assert result["visits"] == result["children"] == 0 and result["villages"] == []
    assert result["previousVisits"] == result["previousReferrals"] == result["unresolved"] == 0


@pytest.mark.parametrize("days", [7, 30])
def test_unrouted_indications_count_in_both_periods_but_not_the_arrival_queue(api, report, days):
    add(api, "a", risk="REFER_NOW", referralRouting="UNRESOLVED")
    add(api, "b", days - 1, "REFER_URGENT", status="CLOSED", referralRouting="UNRESOLVED")
    add(api, "c", 1, "REFER_EVAL", referral={"status": "SENT"})
    add(api, "d", 2, "REFER_NOW", referral={"status": "RECEIVED"})
    add(api, "e", days, "REFER_EVAL", referralRouting="UNRESOLVED")
    add(api, "f", days + 1, "REFER_URGENT", referral={"status": "SENT"})
    add(api, "g", 1, "TREAT")
    status, result = report(days=str(days))
    assert status == 200, result
    assert (result["visits"], result["referrals"], result["unresolved"]) == (5, 4, 2)
    assert (result["pending"], result["arrived"]) == (1, 1)
    assert (result["previousVisits"], result["previousReferrals"]) == (2, 2)
    assert result["trend"][0]["referrals"] == result["trend"][-1]["referrals"] == 1
    assert sum(day["referrals"] for day in result["trend"]) == result["referrals"]


@pytest.mark.parametrize("days", [7, 30])
def test_prior_referrals_use_visit_dates_and_stay_out_of_current_totals(api, report, days):
    sent = {"status": "SENT"}
    add(api, "a", days, "REFER_NOW", referral=sent)
    add(api, "b", 2 * days - 1, "REFER_URGENT", status="CLOSED", referral={"status": "RECEIVED"})
    add(api, "a", days + 1)
    add(api, "c", 2 * days, "REFER_NOW", referral=sent)
    add(api, "d", days, "REFER_NOW", status="ABANDONED", referral=sent)
    add(api, "e", days, "REFER_NOW", facility="outside", referral=sent)
    status, result = report(days=str(days))
    assert status == 200, result
    assert (result["previousReferrals"], result["previousVisits"]) == (2, 3)
    assert result["visits"] == result["referrals"] == result["pending"] == result["arrived"] == 0
    assert not any(day["referrals"] for day in result["trend"])
    assert "private" not in json.dumps(result)


def test_periods_repeat_visits_and_outcomes(api, report):
    add(api, "a", 6, "REFER_NOW", referral={"status": "SENT"})
    add(
        api,
        "b",
        4,
        "REFER_URGENT",
        referral={"status": "ARRIVED"},
        moReview={"reviewedAt": "2026-12-18", "note": "private note"},
    )
    add(api, "c", 3, "REFER_EVAL", referral={"status": "RECEIVED"})
    add(api, "a", 3, status="CLOSED", followUp={"dueDate": "2026-12-18"})
    add(api, "a", 2, followUp={"dueDate": "2026-12-19"})
    add(api, "c", 2, followUp={"dueDate": "2026-12-19", "doneAt": "2026-12-19"})
    add(api, "b", 0, "HOME_CARE", facility=api.ids["PHC facilityId"], followUp={"dueDate": "2026-12-24"})
    for offset in (7, 13, 14, -1):
        add(api, "a", offset)
    for stage in ("INTAKE", "EXAM", "REVIEW", "ABANDONED"):
        add(api, "a", status=stage)
    add(api, "x", facility="outside")
    status, result = report()
    assert status == 200, result
    assert (result["visits"], result["children"], result["previousVisits"]) == (7, 3, 2)
    assert result["previousReferrals"] == 0
    assert result["reportingFacilities"] == 2
    assert [r["visits"] for r in result["trend"]] == [1, 0, 1, 2, 2, 0, 1]
    assert result["classes"]["TREAT"] == 3
    assert [result[k] for k in ("referrals", "arrived", "pending", "reviewed")] == [3, 2, 1, 1]
    assert [result[k] for k in ("followUpsDue", "followUpsDone", "overdue")] == [3, 1, 1]
    assert not result["villages"] and result["unmappedVisits"] == 7
    assert "private" not in json.dumps(result)
    assert report(days="30")[1]["visits"] == 10


def test_only_large_local_groups_named(api, report):
    families = api.store._t(tables.CAREGIVERS)
    for i in range(11):
        child = str(i)
        place = {
            "state": "UTTAR   PRADESH",
            "district": " sitapur ",
            "block": "Sadar",
            "village": "Rampur" if i < 5 else "Hidden",
        }
        if i == 9:
            place["state"] = "Different state"
        if i == 10:
            place.pop("village")
        families.put_item(
            Item={"caregiverId": "family-" + child, "name": "Secret", "phone": "9999999999", "place": place}
        )
        add(api, child)
    add(api, "5")
    add(api, "0")
    status, result = report()
    assert status == 200, result
    assert result["villages"] == [{"name": "Rampur · Sadar", "children": 5, "visits": 6}]
    assert result["unmappedVisits"] == 7
    assert not any(
        term in json.dumps(result) for term in ("Secret", "9999999999", "family-", "Hidden", "childId")
    )


def test_throttling_does_not_show_partial_results(api, report, monkeypatch):
    def unavailable(*args):
        raise AnalyticsUnavailable("failed")

    monkeypatch.setattr(api.store, "district_visits", unavailable)
    status, body = report()
    assert status == 503 and body["error"]["code"] == "ANALYTICS_UNAVAILABLE"
