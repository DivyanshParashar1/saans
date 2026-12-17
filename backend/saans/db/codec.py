"""Pydantic model ⇄ DynamoDB item.

DynamoDB has no float type (boto3 wants ``Decimal``) and rejects empty sets; ``None`` values are left out
so sparse indexes stay sparse.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


def _to_dynamo(v: Any) -> Any:
    if isinstance(v, float):
        return Decimal(str(v))
    if isinstance(v, dict):
        return {k: _to_dynamo(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_to_dynamo(x) for x in v]
    return v


def _from_dynamo(v: Any) -> Any:
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, dict):
        return {k: _from_dynamo(x) for k, x in v.items()}
    if isinstance(v, list | set):
        return [_from_dynamo(x) for x in v]
    return v


def to_item(model: BaseModel, **extra: Any) -> dict[str, Any]:
    data = model.model_dump(by_alias=True, mode="json", exclude_none=True)
    data.update(extra)
    return _to_dynamo(data)


def from_item(cls: type[M], item: dict[str, Any]) -> M:
    return cls.model_validate(_from_dynamo(item))


def plain(item: dict[str, Any]) -> dict[str, Any]:
    """An item with Decimals turned back into int/float, for models chosen later (tagged unions)."""
    return _from_dynamo(item)
