"""The seven tables and their indexes. ``infra/template.yaml`` must match this (a test checks it)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Index:
    name: str
    pk: str
    sk: str | None = None
    include: tuple[str, ...] = ()


@dataclass(frozen=True)
class TableSpec:
    name: str  # logical name; the physical name is ``saans-{stage}-{name}``
    pk: str
    sk: str | None = None
    indexes: tuple[Index, ...] = field(default_factory=tuple)
    stream: str | None = None  # StreamViewType, for the training-data pipeline

    def physical(self, stage: str | None = None) -> str:
        return f"saans-{stage or os.environ.get('SAANS_STAGE', 'dev')}-{self.name}"

    def key_attributes(self) -> list[str]:
        names = [self.pk, self.sk]
        for ix in self.indexes:
            names += [ix.pk, ix.sk]
        return sorted({n for n in names if n})


FACILITIES = TableSpec("facilities", pk="facilityId")
HEALTH_WORKERS = TableSpec(
    "health_workers",
    pk="workerId",
    indexes=(Index("byPhone", "phone"), Index("byFacility", "facilityId", "role")),
)
CAREGIVERS = TableSpec("caregivers", pk="caregiverId", indexes=(Index("byPhone", "phone"),))
CHILDREN = TableSpec("children", pk="childId", indexes=(Index("byCaregiver", "caregiverId", "dateOfBirth"),))
VISITS = TableSpec(
    "visits",
    pk="visitId",
    indexes=(
        Index("byChild", "childId", "visitId"),  # visitId is a ULID: sorts by start time
        Index("byWorker", "workerId", "visitId"),
        Index("byReferralTo", "referralTo", "visitId"),  # referralTo = "{facilityId}#{YYYY-MM-DD}"
        Index("byFollowUpDue", "followUpFacilityId", "followUpDue"),  # sparse: only open follow-ups
        Index(
            "byFacilityDate",
            "facilityId",
            "visitDate",
            ("childId", "caregiverId", "status", "rules", "referral", "moReview", "followUp"),
        ),
    ),
    stream="NEW_AND_OLD_IMAGES",
)
VISIT_EVENTS = TableSpec("visit_events", pk="visitId", sk="sk", stream="NEW_IMAGE")
CONSENTS = TableSpec("consents", pk="caregiverId", sk="consentId", stream="NEW_AND_OLD_IMAGES")

ALL_TABLES: tuple[TableSpec, ...] = (
    FACILITIES,
    HEALTH_WORKERS,
    CAREGIVERS,
    CHILDREN,
    VISITS,
    VISIT_EVENTS,
    CONSENTS,
)


def create_table_kwargs(spec: TableSpec, stage: str | None = None) -> dict:
    """``CreateTable`` arguments for a spec (used by tests and local setup)."""

    def schema(pk: str, sk: str | None) -> list[dict]:
        out = [{"AttributeName": pk, "KeyType": "HASH"}]
        if sk:
            out.append({"AttributeName": sk, "KeyType": "RANGE"})
        return out

    kw: dict = {
        "TableName": spec.physical(stage),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [{"AttributeName": a, "AttributeType": "S"} for a in spec.key_attributes()],
        "KeySchema": schema(spec.pk, spec.sk),
    }
    if spec.indexes:
        kw["GlobalSecondaryIndexes"] = [
            {
                "IndexName": ix.name,
                "KeySchema": schema(ix.pk, ix.sk),
                "Projection": (
                    {"ProjectionType": "INCLUDE", "NonKeyAttributes": list(ix.include)}
                    if ix.include
                    else {"ProjectionType": "ALL"}
                ),
            }
            for ix in spec.indexes
        ]
    if spec.stream:
        kw["StreamSpecification"] = {"StreamEnabled": True, "StreamViewType": spec.stream}
    return kw
