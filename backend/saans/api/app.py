"""Lambda entry point for API Gateway HTTP API (payload format 2.0). Routes: docs/API.md."""

from __future__ import annotations

import base64
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, ValidationError

from saans.api import routes
from saans.api.errors import ApiError, bad_request, forbidden
from saans.db.repo import Conflict, NotFound, Store
from saans.ids import today
from saans.models.people import HealthWorker
from saans.models.visit import Visit

_HEADERS = {"content-type": "application/json"}


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store(
            region=os.environ.get("AWS_REGION", "ap-southeast-2"), stage=os.environ.get("SAANS_STAGE")
        )
    return _store


def set_store(store: Store | None) -> None:
    """Tests and the local server inject their own store."""
    global _store
    _store = store


@dataclass
class Request:
    method: str
    path: str
    params: dict[str, str]
    query: dict[str, str]
    body: Any
    worker: HealthWorker
    store: Store

    def json_object(self) -> dict:
        if not isinstance(self.body, dict):
            raise bad_request("a JSON object body is required")
        return self.body

    def query_date(self, name: str = "date") -> date:
        raw = self.query.get(name)
        if not raw:
            return today()
        try:
            return date.fromisoformat(raw)
        except ValueError:
            raise bad_request(f"{name} must be YYYY-MM-DD") from None


Route = tuple[str, "re.Pattern[str]", Callable[[Request], Any], bool]
ROUTES: list[Route] = []


def route(method: str, pattern: str, mo_only: bool = False):
    regex = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "/?$")

    def deco(fn):
        ROUTES.append((method, regex, fn, mo_only))
        return fn

    return deco


for _method, _pattern, _fn, _mo_only in routes.TABLE:
    route(_method, _pattern, _mo_only)(_fn)


def dump(obj: Any) -> Any:
    """Models to camelCase JSON-able data; lists, dicts and tuples are walked."""
    if isinstance(obj, Visit):
        obj = obj.for_display()
    if isinstance(obj, BaseModel):
        return obj.model_dump(by_alias=True, mode="json", exclude_none=True)
    if isinstance(obj, list | tuple):
        return [dump(x) for x in obj]
    if isinstance(obj, dict):
        return {k: dump(v) for k, v in obj.items()}
    return obj


def _response(status: int, body: Any) -> dict:
    return {"statusCode": status, "headers": _HEADERS, "body": json.dumps(body)}


def _error(status: int, code: str, message: str, **extra) -> dict:
    return _response(status, {"error": {"code": code, "message": message, **extra}})


def _parse_body(event: dict) -> Any:
    raw = event.get("body")
    if not raw:
        return None
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        return json.loads(raw)
    except ValueError:
        raise bad_request("body is not valid JSON") from None


def _validation_message(e: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in err['loc']) or 'body'}: {err['msg']}" for err in e.errors()[:5]
    )


def _signed_in(event: dict, store: Store) -> HealthWorker:
    claims = ((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt", {}).get("claims") or {}
    sub = claims.get("sub")
    if not sub:
        raise forbidden("not signed in")
    try:
        worker = store.get_worker(sub)
    except NotFound:
        raise forbidden("unknown health worker") from None
    if not worker.active:
        raise forbidden("health worker is not active")
    return worker


def handler(event: dict, context: Any = None) -> dict:
    try:
        method = ((event.get("requestContext") or {}).get("http") or {}).get("method") or event.get(
            "httpMethod", ""
        )
        method = method.upper()
        path = event.get("rawPath") or event.get("path") or "/"
        allowed_methods = set()
        for m, regex, fn, mo_only in ROUTES:
            match = regex.match(path)
            if not match:
                continue
            if m != method:
                allowed_methods.add(m)
                continue
            store = get_store()
            worker = _signed_in(event, store)
            if mo_only and worker.role.value not in ("MO", "DOCTOR"):
                raise forbidden("only a medical officer can do this")
            req = Request(
                method=method,
                path=path,
                params=match.groupdict(),
                query=event.get("queryStringParameters") or {},
                body=_parse_body(event),
                worker=worker,
                store=store,
            )
            result = fn(req)
            status, payload = result if isinstance(result, tuple) else (200, result)
            return _response(status, dump(payload))
        if allowed_methods:
            return _error(405, "METHOD_NOT_ALLOWED", f"{method} not allowed on {path}")
        return _error(404, "NOT_FOUND", f"no such route: {path}")
    except ApiError as e:
        return _error(e.status, e.code, e.message, **e.extra)
    except NotFound as e:
        return _error(404, "NOT_FOUND", f"not found: {e}")
    except Conflict as e:
        return _error(409, "CONFLICT", str(e))
    except ValidationError as e:
        return _error(400, "BAD_REQUEST", _validation_message(e))
    except ValueError as e:
        return _error(400, "BAD_REQUEST", str(e))
