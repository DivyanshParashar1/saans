"""PIN hashing: ``pbkdf2$<iterations>$<salt_b64>$<hash_b64>`` (PBKDF2-HMAC-SHA256)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re

ITERATIONS = 210_000
_PIN_RE = re.compile(r"^\d{4}$")


def valid_pin(pin: str) -> bool:
    return bool(_PIN_RE.fullmatch(pin or ""))


def hash_pin(pin: str, *, iterations: int = ITERATIONS, salt: bytes | None = None) -> str:
    if not valid_pin(pin):
        raise ValueError("PIN must be exactly 4 digits")
    salt = salt if salt is not None else os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, iterations)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"pbkdf2${iterations}${b64(salt)}${b64(digest)}"


def verify_pin(pin: str, stored: str | None) -> bool:
    """Constant-time check. Malformed or missing hashes never verify (a dummy hash is still computed)."""
    try:
        scheme, iters, salt_b64, hash_b64 = (stored or "").split("$")
        if scheme != "pbkdf2":
            raise ValueError
        iterations = int(iters)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
    except (ValueError, TypeError):
        iterations, salt, expected = 1000, b"\0" * 16, b"\0" * 32
        hashlib.pbkdf2_hmac("sha256", (pin or "").encode(), salt, iterations)
        return False
    actual = hashlib.pbkdf2_hmac("sha256", (pin or "").encode(), salt, iterations)
    return hmac.compare_digest(actual, expected)
