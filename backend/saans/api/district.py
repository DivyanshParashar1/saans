"""District workload for a medical officer. Never return a visit or a household record."""

from collections import Counter, defaultdict
from datetime import date, timedelta

from botocore.exceptions import BotoCoreError, ClientError

from saans.api.errors import ApiError, bad_request, forbidden
from saans.db.repo import AnalyticsUnavailable
from saans.ids import today
from saans.models.enums import REFERRAL_CLASSES, RiskClass

MIN_CHILDREN = 5
TOP_VILLAGES = 10


def _clean(value: str | None) -> str:
    return " ".join((value or "").split())


def _geography(rows, places, state, district):
    # Separate same-named villages in different blocks. No cross-tabs for small groups.
    children = defaultdict(set)
    counts = Counter()
    names = {}
    for row in rows:
        place = places.get(row["caregiverId"], {})
        if _clean(place.get("state")).casefold() != state.casefold():
            continue
        if _clean(place.get("district")).casefold() != district.casefold():
            continue
        village = _clean(place.get("village"))
        block = _clean(place.get("block"))
        if not village:
            continue
        key = (village.casefold(), block.casefold())
        names.setdefault(key, f"{village} · {block}" if block else village)
        counts[key] += 1
        children[key].add(row["childId"])
    ordered = sorted(children, key=lambda k: (-len(children[k]), -counts[k], k))
    return [
        {"name": names[k], "children": len(children[k]), "visits": counts[k]}
        for k in ordered
        if len(children[k]) >= MIN_CHILDREN
    ][:TOP_VILLAGES]


def _summary(store, state: str, district: str, days: int, end: date):
    start = end - timedelta(days=days - 1)
    previous = start - timedelta(days=days)
    facilities = store.district_facilities(state, district)
    trend = {}
    for n in range(days):
        day = (start + timedelta(days=n)).isoformat()
        trend[day] = {"date": day, "visits": 0, "referrals": 0}

    rows = []
    previous_visits = previous_referrals = 0
    classes = {risk.value: 0 for risk in RiskClass}
    reporting = set()
    referrals = unresolved = arrived = reviewed = due = done = overdue = 0
    for facility in facilities:
        for row in store.district_visits(facility, previous, end):
            referral = row.get("referral")
            risk = row.get("rules", {}).get("riskClass")
            # The district index projects the rule decision and the routed referral.
            # A referral decision without a destination has no referral record.
            indicated = risk in REFERRAL_CLASSES or bool(referral)
            if row["visitDate"] < start.isoformat():
                previous_visits += 1
                if indicated:
                    previous_referrals += 1
                continue
            rows.append(row)
            reporting.add(facility)
            day = trend[row["visitDate"]]
            day["visits"] += 1
            if risk in classes:
                classes[risk] += 1
            if indicated:
                referrals += 1
                day["referrals"] += 1
                if not referral:
                    unresolved += 1
            if referral:
                if referral.get("receivedAt") or referral.get("status") in ("RECEIVED", "ARRIVED"):
                    arrived += 1
                if row.get("moReview", {}).get("reviewedAt"):
                    reviewed += 1
            follow = row.get("followUp")
            if follow and follow["dueDate"] <= end.isoformat():
                due += 1
                if follow.get("doneAt"):
                    done += 1
                elif follow["dueDate"] < end.isoformat():
                    overdue += 1

    children = {row["childId"] for row in rows}
    villages = []
    if len(children) >= MIN_CHILDREN:
        places = store.caregiver_places({row["caregiverId"] for row in rows})
        villages = _geography(rows, places, state, district)
    return {
        "state": state,
        "district": district,
        "days": days,
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "facilityCount": len(facilities),
        "reportingFacilities": len(reporting),
        "visits": len(rows),
        "children": len(children),
        "previousVisits": previous_visits,
        "previousReferrals": previous_referrals,
        "classes": classes,
        "trend": list(trend.values()),
        "referrals": referrals,
        "arrived": arrived,
        "unresolved": unresolved,
        "pending": referrals - unresolved - arrived,
        "reviewed": reviewed,
        "followUpsDue": due,
        "followUpsDone": done,
        "overdue": overdue,
        "villages": villages,
        "unmappedVisits": len(rows) - sum(v["visits"] for v in villages),
    }


def district_summary(req):
    if set(req.query) - {"days"} or req.query.get("days", "7") not in {"7", "30"}:
        raise bad_request("only days=7 or days=30 is supported")
    try:
        place = req.store.get_facility(req.worker.facility_id).place
        state, district = _clean(place.state), _clean(place.district)
        if not state or not district:
            raise forbidden("worker facility has no assigned district")
        return _summary(req.store, state, district, int(req.query.get("days", "7")), today())
    except (AnalyticsUnavailable, BotoCoreError, ClientError) as exc:
        raise ApiError(503, "ANALYTICS_UNAVAILABLE", "District data unavailable. Retry later.") from exc
