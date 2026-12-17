"""ULIDs: 26-character, time-sortable, URL-safe IDs (Crockford base32)."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_id(at: datetime | None = None) -> str:
    """48-bit millisecond timestamp + 80 random bits, so IDs sort by creation time."""
    ms = int((at.timestamp() if at else time.time()) * 1000)
    value = (ms << 80) | int.from_bytes(os.urandom(10), "big")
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
