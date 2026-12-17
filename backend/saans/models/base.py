"""Base model: snake_case in Python, camelCase attribute names in DynamoDB."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from saans.ids import utcnow

SCHEMA_VERSION = 1


class Model(BaseModel):
    """Nested value object: no timestamps of its own."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class Item(Model):
    """A top-level DynamoDB item."""

    schema_version: int = SCHEMA_VERSION
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
