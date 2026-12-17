"""Small shared helpers: JSONL IO, robust JSON extraction, hashing, script ratios, MinHash."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- JSONL


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return list(iter_jsonl(path))


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n


class JsonlAppender:
    """Thread-safe append-only JSONL writer (flushes every row so runs are resumable)."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._fh = path.open("a", encoding="utf-8")

    def write(self, row: dict[str, Any]) -> None:
        line = json.dumps(row, ensure_ascii=False) + "\n"
        with self._lock:
            self._fh.write(line)
            self._fh.flush()

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> JsonlAppender:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def done_ids(path: Path, key: str = "id") -> set[str]:
    return {r[key] for r in iter_jsonl(path) if key in r}


# ---------------------------------------------------------------- misc


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def stable_hash(*parts: object) -> int:
    """Deterministic (cross-process) integer hash of the given parts."""
    h = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


# ---------------------------------------------------------------- JSON extraction

_THINK_RE = re.compile(r"<(think|thinking|reasoning)>.*?</\1>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def _balanced_objects(text: str) -> Iterator[str]:
    """Yield every top-level balanced {...} substring, respecting JSON string quoting."""
    i, n = 0, len(text)
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        depth, in_str, esc = 0, False, False
        for j in range(i, n):
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    yield text[i : j + 1]
                    i = j
                    break
        i += 1


def extract_json(text: str) -> dict[str, Any] | None:
    """Pull the first JSON object out of messy model text.

    Handles ```json fences, chatter before/after, <think> blocks, and trailing commas.
    Returns None when nothing parses to a dict.
    """
    if not text:
        return None
    text = _THINK_RE.sub("", text).strip()
    candidates: list[str] = [text]
    candidates += [m.group(1).strip() for m in _FENCE_RE.finditer(text)]
    candidates += list(_balanced_objects(text))
    for cand in candidates:
        for variant in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
            try:
                obj = json.loads(variant)
            except (json.JSONDecodeError, ValueError):
                continue
            if isinstance(obj, dict):
                return obj
    return None


# ---------------------------------------------------------------- scripts

_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def to_ascii_digits(text: str) -> str:
    return text.translate(_DEVA_DIGITS)


def devanagari_ratio(text: str) -> float:
    """Share of alphabetic characters that are Devanagari (0 when there are no letters)."""
    letters = [c for c in text if unicodedata.category(c)[0] in ("L", "M")]
    if not letters:
        return 0.0
    deva = sum(1 for c in letters if "\u0900" <= c <= "\u097f")
    return deva / len(letters)


# ---------------------------------------------------------------- MinHash (no deps)

_PRIME = (1 << 61) - 1
_NUM_PERM = 64
_BANDS = 16  # 16 bands x 4 rows


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def shingles(text: str, k: int = 5) -> set[str]:
    t = _normalise(text)
    if len(t) <= k:
        return {t} if t else set()
    return {t[i : i + k] for i in range(len(t) - k + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _perm_params() -> list[tuple[int, int]]:
    return [(stable_hash("a", i) % (_PRIME - 1) + 1, stable_hash("b", i) % _PRIME) for i in range(_NUM_PERM)]


_PERMS = _perm_params()


def minhash_signature(sh: set[str]) -> tuple[int, ...]:
    hashes = [int.from_bytes(hashlib.blake2b(s.encode("utf-8"), digest_size=8).digest(), "big") for s in sh]
    if not hashes:
        return (0,) * _NUM_PERM
    return tuple(min((a * h + b) % _PRIME for h in hashes) for a, b in _PERMS)


def find_near_duplicates(texts: list[str], threshold: float = 0.85, k: int = 5) -> dict[int, int]:
    """Greedy near-duplicate detection. Returns {index_of_dropped: index_of_kept_original}.

    Earlier items win. Candidate pairs come from LSH banding over MinHash signatures; the
    decision uses exact char-k-gram Jaccard on the candidates.
    """
    rows = _BANDS
    r = _NUM_PERM // rows
    buckets: dict[tuple[int, tuple[int, ...]], list[int]] = {}
    sets: list[set[str]] = []
    dropped: dict[int, int] = {}
    kept: list[int] = []
    for idx, text in enumerate(texts):
        sh = shingles(text, k)
        sets.append(sh)
        sig = minhash_signature(sh)
        keys = [(b, sig[b * r : (b + 1) * r]) for b in range(rows)]
        match: int | None = None
        for key in keys:
            for other in buckets.get(key, ()):
                if other in dropped:
                    continue
                if jaccard(sh, sets[other]) >= threshold:
                    match = other
                    break
            if match is not None:
                break
        if match is not None:
            dropped[idx] = match
            continue
        kept.append(idx)
        for key in keys:
            buckets.setdefault(key, []).append(idx)
    return dropped
