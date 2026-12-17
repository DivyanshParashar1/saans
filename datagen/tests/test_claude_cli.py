import json
import subprocess

import pytest

from datagen.bedrock import BedrockError, LLMResponse
from datagen.claude_cli import ClaudeCLIClient, RoutingClient, is_cli_model
from datagen.config import ModelSpec
from datagen.run import weighted_pick


def fake_run(stdout, returncode=0, calls=None):
    def run(cmd, **kw):
        if calls is not None:
            calls.append((cmd, kw))
        out = stdout.pop(0) if isinstance(stdout, list) else stdout
        return subprocess.CompletedProcess(cmd, returncode, out, "")

    return run


def ok(result="answer", **usage):
    u = {"input_tokens": 2, "cache_creation_input_tokens": 900, "output_tokens": 40, **usage}
    return json.dumps({"is_error": False, "result": result, "usage": u})


def test_cli_command_and_usage():
    calls = []
    c = ClaudeCLIClient(runner=fake_run(ok('{"complaint": "x"}'), calls=calls))
    r = c.generate("claude-cli:haiku", "SYS", "USER", temperature=None, max_tokens=10)
    assert r.text == '{"complaint": "x"}' and (r.input_tokens, r.output_tokens) == (902, 40)
    cmd, kw = calls[0]
    assert cmd[:4] == ["claude", "-p", "--model", "haiku"]
    assert cmd[cmd.index("--tools") + 1] == "" and "--strict-mcp-config" in cmd
    assert cmd[-2:] == ["--system-prompt", "SYS"] and kw["input"] == "USER"
    c.close()


def test_cli_retries_rate_limit_then_succeeds():
    err = json.dumps({"is_error": True, "result": "Rate limit reached, try again later"})
    c = ClaudeCLIClient(runner=fake_run([err, ok()]), sleep=lambda s: None)
    assert c.generate("claude-cli:haiku", "", "u", temperature=None, max_tokens=5).text == "answer"


def test_cli_non_retryable_error_raises():
    err = json.dumps({"is_error": True, "result": "Invalid model name"})
    c = ClaudeCLIClient(runner=fake_run([err]), sleep=lambda s: None)
    with pytest.raises(BedrockError, match="Invalid model"):
        c.generate("claude-cli:bad", "", "u", temperature=None, max_tokens=5)


def test_routing_client():
    class Stub:
        def __init__(self, tag):
            self.tag = tag

        def generate(self, model_id, system, user, *, temperature, max_tokens):
            return LLMResponse(self.tag, 1, 1, 0.0)

        def apply_guardrail(self, text):
            return None

    r = RoutingClient(Stub("bedrock"), Stub("cli"))
    assert r.generate("claude-cli:haiku", "", "", temperature=None, max_tokens=1).text == "cli"
    assert r.generate("apac.amazon.nova-pro-v1:0", "", "", temperature=0.5, max_tokens=1).text == "bedrock"
    assert is_cli_model("claude-cli:haiku") and not is_cli_model("openai.gpt-oss-120b-1:0")


def test_weighted_pick_follows_weights():
    a = ModelSpec("a", "x", "m1", "train", True, 0.8)
    b = ModelSpec("b", "y", "m2", "train", True, 0.2)
    firsts = [weighted_pick([a, b], 1, h * 7919)[0].name for h in range(5000)]
    share = firsts.count("a") / len(firsts)
    assert 0.76 < share < 0.84
    assert [g.name for g in weighted_pick([a, b], 2, 123)] in (["a", "b"], ["b", "a"])


def test_generator_tasks_route_slips():
    from datagen.config import parse_config
    from datagen.run import plan_jobs

    cfg = parse_config(
        {
            "generators": [
                {"name": "nova", "family": "amazon", "model_id": "n", "weight": 0.8, "tasks": ["complaint"]},
                {"name": "haiku", "family": "anthropic", "model_id": "claude-cli:haiku", "weight": 0.2},
                {"name": "kimi", "family": "moonshot", "model_id": "k", "role": "test"},
            ],
            "judges": [{"name": "j", "family": "openai", "model_id": "o"}],
            "counts": {"complaints_per_case": 1},
        }
    )
    cases = [{"case_id": f"c{i}", "pool": "train", "cls": "TREAT"} for i in range(200)] + [
        {"case_id": "t1", "pool": "test", "cls": "TREAT"}
    ]
    slips = plan_jobs(cfg, cases, "slip")
    assert {j.generator.name for j in slips if j.case["pool"] == "train"} == {"haiku"}
    assert {j.generator.name for j in slips if j.case["pool"] == "test"} == {"kimi"}
    comp = [j.generator.name for j in plan_jobs(cfg, cases, "complaint") if j.case["pool"] == "train"]
    assert 0.7 < comp.count("nova") / len(comp) < 0.9


def test_tasks_validation():
    import pytest as _pytest

    from datagen.config import ConfigError, parse_config

    raw = {
        "generators": [
            {"name": "a", "family": "x", "model_id": "m", "role": "train", "tasks": ["complaint"]},
            {"name": "t", "family": "y", "model_id": "m2", "role": "test"},
        ],
        "judges": [{"name": "j", "family": "z", "model_id": "m3"}],
        "counts": {"complaints_per_case": 1},
    }
    with _pytest.raises(ConfigError, match="no train generator writes slips"):
        parse_config(raw)
