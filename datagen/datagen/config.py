"""Config loading and validation (config.yaml)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    name: str
    family: str
    model_id: str
    role: str = "train"  # train | test (generators only)
    supports_temperature: bool = True  # some models (e.g. Kimi K3.x) reject the temperature field
    weight: float = 1.0  # share of train cases among train generators (relative)
    tasks: tuple[str, ...] = ("complaint", "slip")  # which tasks this generator writes

    def temp(self, value: float) -> float | None:
        """The temperature to send for this model: None when the model rejects the field."""
        return value if self.supports_temperature else None

    @property
    def is_placeholder(self) -> bool:
        return self.model_id.upper().startswith("TODO")


@dataclass
class Counts:
    cases: int = 200
    complaints_per_case: int = 2  # train cases are voiced by this many train generators
    slips_per_case: int = 1
    test_fraction: float = 0.15  # share of cases reserved for test generators
    boundary_fraction: float = 0.30
    history_fraction: float = 0.25
    val_fraction: float = 0.05


@dataclass
class FilterCfg:
    min_complaint_chars: int = 12
    max_complaint_chars: int = 900
    min_label_agreement: float = 0.8
    min_judge_score: int = 4
    complaint_dup_threshold: float = 0.85
    slip_dup_threshold: float = 0.92
    max_family_line_words: int = 20
    min_devanagari_ratio_line: float = 0.8


@dataclass
class Config:
    region: str = "ap-south-1"
    aws_profile: str | None = None
    seed: int = 42
    output_dir: str = "data"
    concurrency: int = 4
    claude_cli_parallel: int = 3  # max parallel `claude -p` calls
    temperature: dict[str, float] = field(
        default_factory=lambda: {"complaint": 0.9, "slip": 0.7, "judge": 0.0}
    )
    max_tokens: dict[str, int] = field(default_factory=lambda: {"complaint": 600, "slip": 1200, "judge": 500})
    generators: list[ModelSpec] = field(default_factory=list)
    judges: list[ModelSpec] = field(default_factory=list)
    counts: Counts = field(default_factory=Counts)
    max_total_tokens: int = 5_000_000
    filters: FilterCfg = field(default_factory=FilterCfg)
    guardrail_id: str | None = None
    guardrail_version: str | None = None

    @property
    def guardrail_enabled(self) -> bool:
        return bool(self.guardrail_id and self.guardrail_version)

    def generators_with_role(self, role: str, task: str | None = None) -> list[ModelSpec]:
        return [g for g in self.generators if g.role == role and (task is None or task in g.tasks)]

    def judges_for(self, generator_family: str) -> list[ModelSpec]:
        return [j for j in self.judges if j.family != generator_family]

    def validate(self) -> None:
        names = [g.name for g in self.generators]
        if len(set(names)) != len(names):
            raise ConfigError("generator names must be unique")
        for g in self.generators:
            if g.role not in ("train", "test"):
                raise ConfigError(f"generator {g.name}: role must be train|test")
        if not self.generators_with_role("train"):
            raise ConfigError("need at least one train generator")
        if not self.generators_with_role("test"):
            raise ConfigError("need at least one test generator")
        for g in self.generators:
            if not self.judges_for(g.family):
                raise ConfigError(f"no judge with a family different from generator {g.name} ({g.family})")
        for g in self.generators:
            if not g.tasks or set(g.tasks) - {"complaint", "slip"}:
                raise ConfigError(f"generator {g.name}: tasks must be a subset of [complaint, slip]")
        for task, n in (("complaint", self.counts.complaints_per_case), ("slip", self.counts.slips_per_case)):
            for role in ("train", "test"):
                if not self.generators_with_role(role, task):
                    raise ConfigError(f"no {role} generator writes {task}s")
            if n > len(self.generators_with_role("train", task)):
                raise ConfigError(f"{task}s_per_case exceeds number of train generators for {task}s")
        if self.claude_cli_parallel < 1:
            raise ConfigError("claude_cli_parallel must be >= 1")
        if any(g.weight <= 0 for g in self.generators):
            raise ConfigError("generator weight must be > 0")
        if self.concurrency < 1:
            raise ConfigError("concurrency must be >= 1")


def _spec(d: dict[str, Any], default_role: str) -> ModelSpec:
    try:
        return ModelSpec(
            d["name"],
            d["family"],
            str(d["model_id"]),
            d.get("role", default_role),
            bool(d.get("supports_temperature", True)),
            float(d.get("weight", 1.0)),
            tuple(d.get("tasks", ("complaint", "slip"))),
        )
    except KeyError as e:
        raise ConfigError(f"model entry missing key {e}: {d}") from e


def parse_config(raw: dict[str, Any]) -> Config:
    cfg = Config()
    for key in ("region", "aws_profile", "seed", "output_dir", "concurrency", "claude_cli_parallel"):
        if key in raw:
            setattr(cfg, key, raw[key])
    cfg.temperature.update(raw.get("temperature", {}))
    cfg.max_tokens.update(raw.get("max_tokens", {}))
    cfg.generators = [_spec(g, "train") for g in raw.get("generators", [])]
    cfg.judges = [_spec(j, "judge") for j in raw.get("judges", [])]
    for k, v in raw.get("counts", {}).items():
        if not hasattr(cfg.counts, k):
            raise ConfigError(f"unknown counts key: {k}")
        setattr(cfg.counts, k, v)
    for k, v in raw.get("filters", {}).items():
        if not hasattr(cfg.filters, k):
            raise ConfigError(f"unknown filters key: {k}")
        setattr(cfg.filters, k, v)
    cfg.max_total_tokens = int(raw.get("budget", {}).get("max_total_tokens", cfg.max_total_tokens))
    g = raw.get("guardrail") or {}
    cfg.guardrail_id = g.get("id") or None
    cfg.guardrail_version = str(g["version"]) if g.get("version") else None
    cfg.validate()
    return cfg


def load_config(path: str | Path) -> Config:
    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    return parse_config(raw)
