"""Minimal ``.env`` loader for local runs (no extra dependency). Never used inside Lambda."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[1] / ".env"  # backend/.env


def load_env_file(path: Path | str = DEFAULT_PATH, *, override: bool = False) -> list[str]:
    """Read KEY=VALUE lines into ``os.environ``; existing variables win unless ``override``. Returns keys set."""
    p = Path(path)
    if not p.is_file():
        return []
    loaded: list[str] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key and (override or key not in os.environ):
            os.environ[key] = value
            loaded.append(key)
    return loaded
