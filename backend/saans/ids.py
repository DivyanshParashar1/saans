"""ULIDs: 26-character, time-sortable, URL-safe IDs (Crockford base32)."""

from __future__ import annotations

import os
import threading
import time
from datetime import UTC, date, datetime, timedelta, timezone

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


_lock = threading.Lock()
_last = 0


def new_id(at: datetime | None = None) -> str:
    """48-bit millisecond timestamp + 80 random bits, so IDs sort by creation time.

    Monotonic within a process: an ID made in the same millisecond as the previous one is the previous
    one + 1, so events written in one request always sort in the order they were created.
    """
    global _last
    ms = int((at.timestamp() if at else time.time()) * 1000)
    value = (ms << 80) | int.from_bytes(os.urandom(10), "big")
    if at is None:
        with _lock:
            if value >> 80 == _last >> 80 and value <= _last:
                value = _last + 1
            _last = max(value, _last)
    out = []
    for _ in range(26):
        out.append(_ALPHABET[value & 31])
        value >>= 5
    return "".join(reversed(out))


def id_time(ulid: str) -> datetime:
    """The creation time encoded in a ULID."""
    value = 0
    for ch in ulid[:10]:
        value = value * 32 + _ALPHABET.index(ch)
    return datetime.fromtimestamp(value / 1000, tz=UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


# Calendar days (visit date, the MO's board, follow-up due dates) are India days, whatever the server's clock.
# IST has no daylight saving, so a fixed offset is exact and needs no tz database on Lambda.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def local_date(at: datetime) -> date:
    """The India calendar day of an aware timestamp."""
    return at.astimezone(IST).date()


def today() -> date:
    return local_date(utcnow())
