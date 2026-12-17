import json
from collections import Counter
from pathlib import Path

import pytest

from datagen import run
from datagen.bedrock import LLMResponse, MockClient
from datagen.classinfo import LABEL_KEYS
from datagen.config import ConfigError, load_config, parse_config
from datagen.prompts.inference import build_extract_messages, build_slip_messages
from datagen.sampler import sample_cases
from datagen.util import iter_jsonl, read_jsonl
from rules import Findings, apply_history_caution, classify
from tests.helpers import small_cfg

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def env(tmp_path):
    cfg = small_cfg(counts={"cases": 60, "complaints_per_case": 2, "slips_per_case": 1})
    paths = run.Paths(tmp_path / "out")
    return cfg, paths


def full_run(cfg, paths, client=None, **kw):
    client = client or MockClient(bad_rate=kw.get("bad_rate", 0.1))
    run.step_sample(cfg, paths, None)
    run.step_generate("complaint", cfg, paths, client)
    run.step_generate("slip", cfg, paths, client)
    run.step_judge(cfg, paths, client)
    run.step_filter(cfg, paths, client)
    run.step_split(cfg, paths)
    run.step_export(cfg, paths)


# ------------------------------------------------------------ config


def test_shipped_config_loads_and_has_three_families():
    cfg = load_config(ROOT / "config.yaml")
    # train and test generators come from different families; judges add a third family
    train = {g.family for g in cfg.generators_with_role("train")}
    test = {g.family for g in cfg.generators_with_role("test")}
    assert train and test and not (train & test)
    assert len({m.family for m in [*cfg.generators, *cfg.judges]}) >= 3
    assert not any(m.is_placeholder for m in [*cfg.generators, *cfg.judges])
    run.ensure_real_ready(cfg)  # real model ids are filled in


def test_placeholder_model_ids_block_real_mode(tmp_path):
    text = (ROOT / "config.yaml").read_text(encoding="utf-8")
    first_id = load_config(ROOT / "config.yaml").generators[0].model_id
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(text.replace(first_id, "TODO_model_id"), encoding="utf-8")
    with pytest.raises(ConfigError, match="placeholder"):
        run.ensure_real_ready(load_config(cfg_path))
    # the CLI refuses before any AWS call
    assert run.main(["gen-complaints", "--config", str(cfg_path), "--out", str(tmp_path / "o")]) == 2
    assert run.main(["smoke", "--config", str(cfg_path)]) == 1


def test_supports_temperature_flag(tmp_path):
    cfg = load_config(ROOT / "config.yaml")
    kimi = next(g for g in cfg.generators if g.family == "moonshot")
    assert kimi.supports_temperature is False and kimi.temp(0.9) is None
    assert cfg.generators[0].temp(0.9) == 0.9


def test_config_requires_cross_family_judge():
    raw = {
        "generators": [
            {"name": "a", "family": "x", "model_id": "1", "role": "train"},
            {"name": "b", "family": "y", "model_id": "2", "role": "test"},
        ],
        "judges": [{"name": "j", "family": "x", "model_id": "3"}],
    }
    with pytest.raises(ConfigError, match="different from generator"):
        parse_config(raw)
    with pytest.raises(ConfigError, match="train"):
        parse_config(
            {"generators": [{"name": "b", "family": "y", "model_id": "2", "role": "test"}], "judges": []}
        )


def test_judge_always_different_family():
    cfg = small_cfg()
    for fam in ("anthropic", "openai", "moonshot"):
        for i in range(30):
            row = {"id": f"r{i}", "generator": {"family": fam}}
            assert run.pick_judge(cfg, row).family != fam


# ------------------------------------------------------------ plan / roles


def test_plan_jobs_respects_roles_and_counts():
    cfg = small_cfg(counts={"cases": 80, "complaints_per_case": 2, "slips_per_case": 1})
    cases = [c.to_dict() for c in sample_cases(80, 3)]
    by_case = {c["case_id"]: c for c in cases}
    for task, per in (("complaint", 2), ("slip", 1)):
        jobs = run.plan_jobs(cfg, cases, task)
        per_case = Counter(j.case["case_id"] for j in jobs)
        for j in jobs:
            assert j.generator.role == by_case[j.case["case_id"]]["pool"]
        for cid, n in per_case.items():
            assert n == (1 if by_case[cid]["pool"] == "test" else per)
        if task == "slip":
            assert all(j.case["cls"] != "OUT_OF_SCOPE" for j in jobs)
        for cid in per_case:  # train cases get distinct generators
            gens = [j.generator.name for j in jobs if j.case["case_id"] == cid]
            assert len(gens) == len(set(gens))


# ------------------------------------------------------------ end to end + provenance


def test_end_to_end_mock(env):
    cfg, paths = env
    full_run(cfg, paths)
    for name in ("train", "val", "test_synthetic"):
        assert (paths.final / f"{name}.jsonl").stat().st_size > 0, name
    assert (paths.final / "dataset_card.md").read_text().startswith("# Saans Check synthetic dataset")

    # provenance fields on every generated row
    required = {
        "id",
        "case_id",
        "task",
        "generator",
        "prompt_version",
        "temperature",
        "seed",
        "timestamp",
        "input_tokens",
        "output_tokens",
        "latency_s",
        "raw_text",
    }
    for p in (paths.complaints, paths.slips):
        for r in iter_jsonl(p):
            assert required <= set(r)
            assert {"name", "family", "model_id"} <= set(r["generator"])

    # no case_id overlap, roles respected
    splits = {n: read_jsonl(paths.final / f"{n}.jsonl") for n in ("train", "val", "test_synthetic")}
    ids = {n: {r["meta"]["case_id"] for r in rows} for n, rows in splits.items()}
    assert (
        not ids["train"] & ids["val"]
        and not ids["train"] & ids["test_synthetic"]
        and not ids["val"] & ids["test_synthetic"]
    )
    assert {r["meta"]["generator"] for r in splits["test_synthetic"]} == {"g-kimi"}
    assert "g-kimi" not in {r["meta"]["generator"] for r in splits["train"] + splits["val"]}

    # filter rejected something and recorded reasons
    drops = read_jsonl(paths.dropped)
    assert drops and all(d["reasons"] for d in drops)
    stats = run.step_stats(cfg, paths)
    assert "drop reasons" in stats and "g-claude" in stats


def test_export_format_matches_inference_prompts(env):
    cfg, paths = env
    full_run(cfg, paths, MockClient(bad_rate=0.0))
    cases = {c["case_id"]: c for c in read_jsonl(paths.cases)}
    seen = set()
    for r in read_jsonl(paths.final / "train.jsonl"):
        roles = [m["role"] for m in r["messages"]]
        assert roles == ["system", "user", "assistant"]
        assert r["task"] in ("extract", "slip") and {
            "case_id",
            "class",
            "generator",
            "prompt_version",
        } <= set(r["meta"])
        case = cases[r["meta"]["case_id"]]
        target = json.loads(r["messages"][2]["content"])
        if r["task"] == "extract":
            complaint = (
                r["messages"][1]["content"].split("Mother's complaint:\n")[1].split("\n\nReturn the JSON.")[0]
            )
            assert r["messages"][:2] == build_extract_messages(complaint)
            assert list(target) == list(LABEL_KEYS) and target == {k: case["labels"][k] for k in LABEL_KEYS}
        else:
            f = Findings.from_dict(case["findings"])
            res = apply_history_caution(classify(f), case["history"])
            assert r["messages"][:2] == build_slip_messages(f, res, case["history"])
            assert set(target) == {"nurse_explanation", "mo_note", "family_hi", "care_hi"}
        seen.add(r["task"])
    assert seen == {"extract", "slip"}


def test_bad_outputs_are_caught_with_specific_reasons(tmp_path):
    cfg = small_cfg(counts={"cases": 150, "complaints_per_case": 2, "slips_per_case": 1})
    paths = run.Paths(tmp_path / "bad")
    full_run(cfg, paths, MockClient(bad_rate=0.5))
    reasons = Counter(r for d in read_jsonl(paths.dropped) for r in d["reasons"])
    for expected in (
        "json_invalid",
        "jargon_leak",
        "wrong_script",
        "judge_danger_disagree",
        "dose_pattern",
        "drug_name",
        "class_mismatch",
        "family_count",
    ):
        assert reasons[expected] > 0, (expected, dict(reasons))
    # nothing defective survives
    from datagen.filters import dose_violations

    for r in read_jsonl(paths.kept["slip"]):
        assert not dose_violations(json.dumps(r["parsed"], ensure_ascii=False))
    for r in read_jsonl(paths.kept["complaint"]):
        assert "SpO2" not in r["parsed"]


def test_clean_mock_outputs_mostly_survive(tmp_path):
    cfg = small_cfg(counts={"cases": 100, "complaints_per_case": 2, "slips_per_case": 1})
    paths = run.Paths(tmp_path / "clean")
    full_run(cfg, paths, MockClient(bad_rate=0.0))
    raw = len(read_jsonl(paths.complaints)) + len(read_jsonl(paths.slips))
    kept = len(read_jsonl(paths.kept["complaint"])) + len(read_jsonl(paths.kept["slip"]))
    assert kept / raw > 0.9


# ------------------------------------------------------------ resume, budget, errors


class CountingClient(MockClient):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.calls = 0

    def generate(self, *a, **k):
        self.calls += 1
        return super().generate(*a, **k)


def test_resume_skips_done_ids_and_fills_gaps(env):
    cfg, paths = env
    run.step_sample(cfg, paths, None)
    c1 = CountingClient()
    run.step_generate("complaint", cfg, paths, c1)
    n = c1.calls
    assert n > 0
    c2 = CountingClient()
    s = run.step_generate("complaint", cfg, paths, c2)
    assert c2.calls == 0 and s.skipped_existing == n
    # simulate a crash that lost the last 5 rows
    rows = read_jsonl(paths.complaints)
    paths.complaints.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows[:-5]))
    c3 = CountingClient()
    run.step_generate("complaint", cfg, paths, c3)
    assert c3.calls == 5
    assert len(read_jsonl(paths.complaints)) == n
    assert len({r["id"] for r in read_jsonl(paths.complaints)}) == n  # no duplicates
    # judge is resumable too
    j1 = CountingClient()
    run.step_judge(cfg, paths, j1)
    j2 = CountingClient()
    run.step_judge(cfg, paths, j2)
    assert j1.calls > 0 and j2.calls == 0


def test_sample_reuses_existing_cases(env):
    cfg, paths = env
    run.step_sample(cfg, paths, 30)
    before = paths.cases.read_text()
    run.step_sample(cfg, paths, 50)  # ignored: existing cases are kept
    assert paths.cases.read_text() == before
    run.step_sample(cfg, paths, 50, force=True)
    assert len(read_jsonl(paths.cases)) == 50


def test_pilot_limit_per_generator(env):
    cfg, paths = env
    run.step_sample(cfg, paths, None)
    run.step_generate("complaint", cfg, paths, MockClient(), max_rows=7)
    c = Counter(r["generator"]["name"] for r in read_jsonl(paths.complaints))
    assert set(c.values()) == {7} and len(c) == 3


def test_budget_guard_stops_cleanly(env):
    cfg, paths = env
    cfg.max_total_tokens = 3000
    cfg.concurrency = 1
    run.step_sample(cfg, paths, None)
    s = run.step_generate("complaint", cfg, paths, MockClient())
    assert s.budget_stopped > 0 and 0 < s.done < s.attempted
    used = run.tokens_used(paths)
    assert 3000 <= used < 3000 + 2000  # overshoot bounded by one in-flight call
    # raising the budget lets a rerun finish the rest
    cfg.max_total_tokens = 10_000_000
    run.step_generate("complaint", cfg, paths, MockClient())
    assert len(read_jsonl(paths.complaints)) == s.attempted


class FlakyClient(MockClient):
    def __init__(self):
        super().__init__()
        self.n = 0

    def generate(self, *a, **k):
        self.n += 1
        if self.n % 4 == 0:
            raise RuntimeError("boom")
        return super().generate(*a, **k)


def test_errors_are_logged_not_stored_and_retried_next_run(env):
    cfg, paths = env
    cfg.concurrency = 1
    run.step_sample(cfg, paths, None)
    s = run.step_generate("complaint", cfg, paths, FlakyClient())
    assert s.errors > 0
    assert len(read_jsonl(paths.errors)) == s.errors
    assert len(read_jsonl(paths.complaints)) == s.done
    s2 = run.step_generate("complaint", cfg, paths, MockClient())
    assert s2.done == s.errors


def test_judge_uses_cross_family_models_and_skips_unparseable(env):
    cfg, paths = env
    full_run(cfg, paths, MockClient(bad_rate=0.4))
    gens = {r["id"]: r["generator"]["family"] for t in (paths.complaints, paths.slips) for r in iter_jsonl(t)}
    judgments = read_jsonl(paths.judgments)
    assert judgments
    for j in judgments:
        assert j["judge"]["family"] != gens[j["target_id"]]
    assert len(judgments) < len(gens)  # unparseable generations were not judged


def test_guardrail_step_blocks_slips(env):
    cfg, paths = env
    cfg.guardrail_id, cfg.guardrail_version = "gr", "1"

    class BlockingClient(MockClient):
        def apply_guardrail(self, text):
            from datagen.bedrock import GuardrailResult

            blocked = "REFER_NOW" in text or "Refer now" in text
            return GuardrailResult(blocked, "GUARDRAIL_INTERVENED" if blocked else "NONE")

    full_run(cfg, paths, BlockingClient(bad_rate=0.0))
    drops = read_jsonl(paths.dropped)
    assert any("guardrail_blocked" in d["reasons"] and d["class"] == "REFER_NOW" for d in drops)
    assert paths.guardrail.exists()
    for r in read_jsonl(paths.final / "train.jsonl"):
        if r["task"] == "slip":
            assert r["meta"]["class"] != "REFER_NOW"


# ------------------------------------------------------------ CLI


def test_cli_smoke_and_all_mock(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    out = tmp_path / "cli"
    assert run.main(["smoke", "--mock", "--config", str(ROOT / "config.yaml")]) == 0
    assert "OK" in capsys.readouterr().out
    assert (
        run.main(
            ["all", "--mock", "--config", str(ROOT / "config.yaml"), "--n-cases", "40", "--out", str(out)]
        )
        == 0
    )
    assert (out / "final" / "train.jsonl").stat().st_size > 0
    assert run.main(["stats", "--mock", "--config", str(ROOT / "config.yaml"), "--out", str(out)]) == 0


def test_llmresponse_dataclass():
    r = LLMResponse("t", 1, 2, 0.1)
    assert r.stop_reason is None
