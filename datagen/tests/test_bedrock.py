import boto3
import pytest
from botocore.stub import Stubber

from datagen.bedrock import BedrockConverseClient, BedrockError, MockClient


def make(stub_guardrail: bool = False, **kw):
    client = boto3.client(
        "bedrock-runtime", region_name="ap-south-1", aws_access_key_id="x", aws_secret_access_key="y"
    )
    stub = Stubber(client)
    sleeps: list[float] = []
    kwargs = dict(client=client, sleep=sleeps.append, base_delay=1.0, max_retries=3)
    if stub_guardrail:
        kwargs.update(guardrail_id="gr-123", guardrail_version="1")
    kwargs.update(kw)
    return BedrockConverseClient(**kwargs), stub, sleeps


def ok_response(text="hello", **extra):
    content = [{"text": text}]
    content = extra.pop("content", content)
    return {
        "output": {"message": {"role": "assistant", "content": content}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 11, "outputTokens": 7, "totalTokens": 18},
        "metrics": {"latencyMs": 5},
    }


def test_converse_success_params_and_usage():
    c, stub, _ = make()
    stub.add_response(
        "converse",
        ok_response('```json\n{"a": 1}\n```'),
        expected_params={
            "modelId": "in.moonshotai.kimi-k3",
            "messages": [{"role": "user", "content": [{"text": "hi"}]}],
            "system": [{"text": "sys"}],
            "inferenceConfig": {"temperature": 0.5, "maxTokens": 100},
        },
    )
    with stub:
        r = c.generate("in.moonshotai.kimi-k3", "sys", "hi", temperature=0.5, max_tokens=100)
    assert r.text == '```json\n{"a": 1}\n```'
    assert (r.input_tokens, r.output_tokens) == (11, 7)
    assert r.latency_s >= 0 and r.stop_reason == "end_turn"


def test_reasoning_blocks_are_skipped_and_no_system_omitted():
    c, stub, _ = make()
    content = [{"reasoningContent": {"reasoningText": {"text": "thinking"}}}, {"text": "answer"}]
    stub.add_response(
        "converse",
        ok_response(content=content),
        expected_params={
            "modelId": "m",
            "messages": [{"role": "user", "content": [{"text": "hi"}]}],
            "inferenceConfig": {"temperature": 0.0, "maxTokens": 5},
        },
    )
    with stub:
        assert c.generate("m", "", "hi", temperature=0.0, max_tokens=5).text == "answer"


def test_temperature_none_is_omitted():
    c, stub, _ = make()
    stub.add_response(
        "converse",
        ok_response("ok"),
        expected_params={
            "modelId": "in.moonshotai.kimi-k3.1",
            "messages": [{"role": "user", "content": [{"text": "hi"}]}],
            "inferenceConfig": {"maxTokens": 50},
        },
    )
    with stub:
        assert c.generate("in.moonshotai.kimi-k3.1", "", "hi", temperature=None, max_tokens=50).text == "ok"


@pytest.mark.parametrize(
    "code", ["ThrottlingException", "ServiceUnavailableException", "ModelTimeoutException"]
)
def test_retries_then_succeeds_with_exponential_backoff(code):
    c, stub, sleeps = make()
    stub.add_client_error("converse", service_error_code=code, http_status_code=429)
    stub.add_client_error("converse", service_error_code=code, http_status_code=429)
    stub.add_response("converse", ok_response("finally"))
    with stub:
        r = c.generate("m", "s", "u", temperature=0.1, max_tokens=10)
    assert r.text == "finally"
    assert len(sleeps) == 2
    assert 0.5 <= sleeps[0] <= 1.0 and 1.0 <= sleeps[1] <= 2.0  # jittered exponential


def test_gives_up_after_max_retries():
    c, stub, sleeps = make(max_retries=2)
    for _ in range(3):
        stub.add_client_error("converse", service_error_code="ThrottlingException", http_status_code=429)
    with stub, pytest.raises(BedrockError, match="ThrottlingException"):
        c.generate("m", "s", "u", temperature=0.1, max_tokens=10)
    assert len(sleeps) == 2


def test_non_retryable_error_raises_immediately():
    c, stub, sleeps = make()
    stub.add_client_error("converse", service_error_code="ValidationException", http_status_code=400)
    with stub, pytest.raises(BedrockError, match="ValidationException"):
        c.generate("m", "s", "u", temperature=0.1, max_tokens=10)
    assert sleeps == []


def test_guardrail_call_blocked_and_clean():
    c, stub, _ = make(stub_guardrail=True)
    params = {
        "guardrailIdentifier": "gr-123",
        "guardrailVersion": "1",
        "source": "OUTPUT",
        "content": [{"text": {"text": "give 5 mg"}}],
    }
    base = {
        "usage": {
            "topicPolicyUnits": 1,
            "contentPolicyUnits": 0,
            "wordPolicyUnits": 0,
            "sensitiveInformationPolicyUnits": 0,
            "sensitiveInformationPolicyFreeUnits": 0,
            "contextualGroundingPolicyUnits": 0,
        },
        "outputs": [],
        "assessments": [],
    }
    stub.add_response("apply_guardrail", {**base, "action": "GUARDRAIL_INTERVENED"}, expected_params=params)
    stub.add_response("apply_guardrail", {**base, "action": "NONE"})
    with stub:
        r1 = c.apply_guardrail("give 5 mg")
        r2 = c.apply_guardrail("fine")
    assert r1 and r1.blocked and r1.action == "GUARDRAIL_INTERVENED"
    assert r2 and not r2.blocked


def test_guardrail_skipped_when_not_configured():
    c, stub, _ = make()
    with stub:  # no calls expected
        assert c.apply_guardrail("anything") is None
        stub.assert_no_pending_responses()


def test_mock_client_is_deterministic_and_tracks_guardrail():
    m = MockClient()
    a = m.generate("x", "", "ping", temperature=0, max_tokens=5)
    b = m.generate("x", "", "ping", temperature=0, max_tokens=5)
    assert a.text == b.text == "OK"
    assert m.apply_guardrail("t") is None
    assert MockClient(guardrail_enabled=True).apply_guardrail("BLOCKME").blocked


def test_list_models_with_pagination():
    from datagen.bedrock import list_models

    client = boto3.client(
        "bedrock", region_name="ap-south-1", aws_access_key_id="x", aws_secret_access_key="y"
    )
    stub = Stubber(client)
    stub.add_response(
        "list_foundation_models",
        {
            "modelSummaries": [
                {
                    "modelArn": "arn:aws:bedrock:ap-south-1::foundation-model/a.b",
                    "modelId": "a.b",
                    "providerName": "A",
                    "modelName": "B",
                    "outputModalities": ["TEXT"],
                    "inferenceTypesSupported": ["ON_DEMAND"],
                }
            ]
        },
    )
    prof = {
        "inferenceProfileName": "n",
        "inferenceProfileArn": "arn:aws:bedrock:ap-south-1:1:inference-profile/in.x",
        "models": [{"modelArn": "arn:aws:bedrock:ap-south-1::foundation-model/a.b"}],
        "inferenceProfileId": "in.x",
        "status": "ACTIVE",
        "type": "SYSTEM_DEFINED",
    }
    stub.add_response("list_inference_profiles", {"inferenceProfileSummaries": [prof], "nextToken": "t"})
    stub.add_response(
        "list_inference_profiles", {"inferenceProfileSummaries": [{**prof, "inferenceProfileId": "in.y"}]}
    )
    with stub:
        out = list_models("ap-south-1", client=client)
    assert [m["id"] for m in out["foundation_models"]] == ["a.b"]
    assert [p["id"] for p in out["inference_profiles"]] == ["in.x", "in.y"]


def test_auth_failure_stops_the_pool(tmp_path):
    from datagen import run
    from datagen.bedrock import CredentialsExpired, is_auth_failure
    from datagen.config import Config

    class LoginRefreshRequired(Exception):
        pass

    assert is_auth_failure(LoginRefreshRequired("session expired"))
    assert not is_auth_failure(RuntimeError("ValidationException: bad input"))

    def boom():
        raise LoginRefreshRequired("Your session has expired")

    cfg = Config()
    cfg.concurrency = 1
    paths = run.Paths(tmp_path)
    paths.raw.mkdir(parents=True, exist_ok=True)
    work = [(f"r{i}", boom) for i in range(50)]
    with pytest.raises(CredentialsExpired, match="aws login"):
        run._run_pool(work, paths.complaints, paths, cfg, run.Budget(10**9, 0))
