"""Chat-model layer: provider parsing, retries, config swapping, .env loading. No network."""

from __future__ import annotations

import json
import os

import pytest
from botocore.exceptions import ClientError

from saans.chat import ChatError, ChatMessage, Done, TextDelta, ToolCall, ToolResult, ToolSpec, collect
from saans.chat import config as cfg
from saans.chat.bedrock import BedrockChatClient, parse_stream, to_converse_messages
from saans.chat.fake import FakeChatClient, FakeTurn
from saans.chat.openrouter import OpenRouterChatClient, parse_sse, to_openai_messages
from saans.envfile import load_env_file

TOOL = ToolSpec(
    "record_finding", "Record a symptom.", {"type": "object", "properties": {"fact": {"type": "string"}}}
)


def sse(*chunks) -> list[bytes]:
    lines = [b": OPENROUTER PROCESSING", b""]
    for c in chunks:
        lines += [b"data: " + json.dumps(c).encode(), b""]
    return [*lines, b"data: [DONE]"]


# ---- OpenRouter ------------------------------------------------------------------------------------------


def test_sse_joins_text_and_tool_call_fragments():
    events = list(
        parse_sse(
            sse(
                {"choices": [{"delta": {"content": "Theek "}}]},
                {"choices": [{"delta": {"content": "hai."}}]},
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "c1",
                                        "function": {"name": "record_finding", "arguments": '{"fa'},
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [{"index": 0, "function": {"arguments": 'ct": "convulsions"}'}}]
                            }
                        }
                    ]
                },
                {
                    "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 9},
                },
            )
        )
    )
    assert events == [
        TextDelta("Theek "),
        TextDelta("hai."),
        ToolCall("c1", "record_finding", {"fact": "convulsions"}),
        Done("tool_use", 50, 9),
    ]


def test_sse_error_chunk_raises():
    with pytest.raises(ChatError, match="credits"):
        list(parse_sse(sse({"error": {"message": "insufficient credits"}})))


def test_sse_bad_tool_json_raises():
    bad = {
        "choices": [
            {
                "delta": {
                    "tool_calls": [{"index": 0, "id": "c", "function": {"name": "x", "arguments": "{nope"}}]
                }
            }
        ]
    }
    with pytest.raises(ChatError, match="invalid JSON"):
        list(parse_sse(sse(bad)))


def test_openai_messages_keep_tool_order():
    call = ToolCall("c1", "record_finding", {"fact": "cough_days", "value": 4})
    msgs = to_openai_messages(
        "sys",
        [
            ChatMessage.user("4 din se khansi"),
            ChatMessage.assistant("", [call]),
            ChatMessage.results([ToolResult("c1", '{"ok": true}')]),
        ],
    )
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "tool"]
    assert (
        msgs[2]["content"] is None
        and json.loads(msgs[2]["tool_calls"][0]["function"]["arguments"])["value"] == 4
    )
    assert msgs[3] == {"role": "tool", "tool_call_id": "c1", "content": '{"ok": true}'}


class Transport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, url, headers, body, timeout):
        self.requests.append({"url": url, "headers": headers, "body": json.loads(body)})
        return self.responses.pop(0)


def test_openrouter_retries_then_streams_and_denies_data_collection():
    t = Transport(
        (429, [b"rate limited"]),
        (200, sse({"choices": [{"delta": {"content": "Namaste"}, "finish_reason": "stop"}]})),
    )
    client = OpenRouterChatClient("anthropic/claude-haiku-4.5", "sk-test", transport=t, sleep=lambda s: None)
    r = collect(client.stream("sys", [ChatMessage.user("hi")], tools=[TOOL], max_tokens=50))
    assert r.text == "Namaste" and r.stop_reason == "end_turn"
    body = t.requests[-1]["body"]
    assert body["provider"] == {"data_collection": "deny"}
    assert body["model"] == "anthropic/claude-haiku-4.5" and body["stream"] is True
    assert body["tools"][0]["function"]["name"] == "record_finding"
    assert len(t.requests) == 2


def test_openrouter_auth_error_is_not_retried():
    t = Transport((401, [b'{"error":"bad key"}']))
    client = OpenRouterChatClient("m", "sk-bad", transport=t, sleep=lambda s: None)
    with pytest.raises(ChatError, match="HTTP 401"):
        list(client.stream("sys", [ChatMessage.user("hi")]))
    assert len(t.requests) == 1


def test_openrouter_needs_a_key():
    with pytest.raises(ChatError, match="OpenRouter API key"):
        OpenRouterChatClient("m", "")


# ---- Bedrock ---------------------------------------------------------------------------------------------


def test_bedrock_stream_text_tool_and_usage():
    stream = [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "Achha, "}}},
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "samjhi."}}},
        {"contentBlockStop": {"contentBlockIndex": 0}},
        {
            "contentBlockStart": {
                "contentBlockIndex": 1,
                "start": {"toolUse": {"toolUseId": "t1", "name": "record_finding"}},
            }
        },
        {"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": '{"fact": '}}}},
        {"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": '"convulsions"}'}}}},
        {"contentBlockStop": {"contentBlockIndex": 1}},
        {"messageStop": {"stopReason": "tool_use"}},
        {"metadata": {"usage": {"inputTokens": 40, "outputTokens": 12}}},
    ]
    assert list(parse_stream(stream)) == [
        TextDelta("Achha, "),
        TextDelta("samjhi."),
        ToolCall("t1", "record_finding", {"fact": "convulsions"}),
        Done("tool_use", 40, 12),
    ]


def test_bedrock_stream_error_event_raises():
    with pytest.raises(ChatError, match="throttlingException"):
        list(parse_stream([{"throttlingException": {"message": "slow down"}}]))


def test_converse_messages_drop_empty_turns_and_map_tools():
    call = ToolCall("t1", "record_finding", {"fact": "x"})
    msgs = to_converse_messages(
        [
            ChatMessage.user("hi"),
            ChatMessage.assistant("", [call]),
            ChatMessage.results([ToolResult("t1", "ok")]),
            ChatMessage.user(""),
        ]
    )
    assert msgs == [
        {"role": "user", "content": [{"text": "hi"}]},
        {
            "role": "assistant",
            "content": [{"toolUse": {"toolUseId": "t1", "name": "record_finding", "input": {"fact": "x"}}}],
        },
        {"role": "user", "content": [{"toolResult": {"toolUseId": "t1", "content": [{"text": "ok"}]}}]},
    ]


class BedrockStub:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def converse_stream(self, **kwargs):
        self.calls.append(kwargs)
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return {"stream": o}


def _client_error(code, msg="x"):
    return ClientError({"Error": {"Code": code, "Message": msg}}, "ConverseStream")


def test_bedrock_account_block_fails_fast():
    stub = BedrockStub(
        _client_error("ValidationException", "Error 002: Access to Bedrock models is not allowed")
    )
    client = BedrockChatClient(
        "au.anthropic.claude-haiku-4-5-20251001-v1:0", "ap-southeast-2", client=stub, sleep=lambda s: None
    )
    with pytest.raises(ChatError, match="Error 002"):
        list(client.stream("sys", [ChatMessage.user("hi")]))
    assert len(stub.calls) == 1


def test_bedrock_retries_throttling_and_sends_tool_config():
    ok = [
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "Ji"}}},
        {"messageStop": {"stopReason": "end_turn"}},
    ]
    stub = BedrockStub(_client_error("ThrottlingException"), ok)
    client = BedrockChatClient("m", "ap-southeast-2", client=stub, sleep=lambda s: None)
    r = collect(client.stream("sys", [ChatMessage.user("hi")], tools=[TOOL], max_tokens=60))
    assert r.text == "Ji" and len(stub.calls) == 2
    sent = stub.calls[-1]
    assert sent["system"] == [{"text": "sys"}] and sent["inferenceConfig"]["maxTokens"] == 60
    assert sent["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"]["json"] == TOOL.parameters


# ---- config: swapping by environment ---------------------------------------------------------------------


def test_aliases_resolve_per_provider_and_region():
    assert cfg.resolve_model_id("openrouter", "claude-haiku-4.5") == "anthropic/claude-haiku-4.5"
    assert cfg.resolve_model_id("bedrock", "claude-haiku-4.5", "ap-southeast-2").startswith("au.anthropic.")
    assert cfg.resolve_model_id("bedrock", "claude-haiku-4.5", "ap-south-1").startswith("in.anthropic.")
    assert cfg.resolve_model_id("bedrock", "claude-haiku-4.5", "us-east-1").startswith("us.anthropic.")
    assert cfg.resolve_model_id("bedrock", "qwen3-235b", "ap-south-1") == "qwen.qwen3-235b-a22b-2507-v1:0"
    assert cfg.resolve_model_id("openrouter", "some/raw-model") == "some/raw-model"


def test_every_alias_has_both_providers():
    for name, entry in cfg.MODELS.items():
        assert entry.openrouter, name
        assert entry.bedrock_id("ap-southeast-2") and entry.bedrock_id("ap-south-1"), name


def test_env_picks_the_client():
    assert cfg.get_chat_client({}).provider == "fake"
    c = cfg.get_chat_client(
        {"CHAT_PROVIDER": "openrouter", "CHAT_MODEL": "qwen3-235b", "OPENROUTER_API_KEY": "sk-x"}
    )
    assert (c.provider, c.model_id) == ("openrouter", "qwen/qwen3-235b-a22b-2507")
    base = cfg.get_chat_client({"CHAT_PROVIDER": "bedrock", "AWS_REGION": "ap-southeast-2"})
    assert base.model_id == "qwen.qwen3-235b-a22b-2507-v1:0"
    b = cfg.get_chat_client(
        {"CHAT_PROVIDER": "bedrock", "CHAT_BEDROCK_REGION": "ap-south-1", "CHAT_MODEL": "claude-haiku-4.5"}
    )
    assert (b.provider, b.model_id) == ("bedrock", "in.anthropic.claude-haiku-4-5-20251001-v1:0")
    with pytest.raises(ChatError, match="unknown CHAT_PROVIDER"):
        cfg.get_chat_client({"CHAT_PROVIDER": "gemini"})
    with pytest.raises(ChatError, match="API key"):
        cfg.get_chat_client({"CHAT_PROVIDER": "openrouter"})


def test_key_from_secret_accepts_json_or_plain(monkeypatch):
    seen = {}

    def fake_secret(secret_id, region):
        seen["id"], seen["region"] = secret_id, region
        return "sk-from-secret"

    monkeypatch.setattr(cfg, "_secret_value", fake_secret)
    assert cfg.openrouter_key({"OPENROUTER_SECRET_ID": "saans/openrouter-key"}) == "sk-from-secret"
    assert seen == {"id": "saans/openrouter-key", "region": "ap-southeast-2"}
    assert (
        cfg.openrouter_key({"OPENROUTER_API_KEY": " sk-direct ", "OPENROUTER_SECRET_ID": "x"}) == "sk-direct"
    )


# ---- fake, collect, .env ---------------------------------------------------------------------------------


def test_fake_streams_script_and_collect_times_first_token():
    call = ToolCall("f1", "record_finding", {"fact": "convulsions"})
    fake = FakeChatClient([FakeTurn("Kab se?", [call])])
    ticks = iter([0.0, 0.25, 0.9])
    r = collect(fake.stream("sys", [ChatMessage.user("jhatke")], tools=[TOOL]), clock=lambda: next(ticks))
    assert (r.text, r.tool_calls, r.stop_reason) == ("Kab se?", [call], "tool_use")
    assert (r.first_token_ms, r.total_ms) == (250, 900)
    assert fake.calls[0]["tools"] == [TOOL]


def test_env_file_loader(tmp_path, monkeypatch):
    for k in ("SAANS_T_A", "SAANS_T_B", "SAANS_T_C", "SAANS_T_D"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SAANS_T_D", "kept")
    f = tmp_path / ".env"
    f.write_text(
        '# comment\nSAANS_T_A=openrouter\nexport SAANS_T_B="claude-haiku-4.5"\nSAANS_T_C=x # note\nSAANS_T_D=new\nnot a line\n'
    )
    assert load_env_file(f) == ["SAANS_T_A", "SAANS_T_B", "SAANS_T_C"]
    assert (os.environ["SAANS_T_A"], os.environ["SAANS_T_B"], os.environ["SAANS_T_C"]) == (
        "openrouter",
        "claude-haiku-4.5",
        "x",
    )
    assert os.environ["SAANS_T_D"] == "kept"
    assert load_env_file(tmp_path / "missing.env") == []


def test_smoke_cli_runs_on_fake(capsys, monkeypatch):
    from saans.chat import smoke

    monkeypatch.setattr(smoke, "load_env_file", lambda: [])
    monkeypatch.setenv("CHAT_PROVIDER", "fake")
    assert smoke.main([]) == 0
    assert "provider=fake" in capsys.readouterr().out


@pytest.mark.parametrize(
    "reason", [None, "max_tokens", "guardrail_intervened", "content_filtered", "unknown"]
)
def test_partial_or_blocked_bedrock_responses_fail_closed(reason):
    stream = [{"contentBlockDelta": {"delta": {"text": "some partial reply"}}}]
    if reason is not None:
        stream.append({"messageStop": {"stopReason": reason}})
    with pytest.raises(ChatError):
        collect(parse_stream(stream))


@pytest.mark.parametrize("raw", ['{"value":false,"value":true}', "[1]", '{"value":NaN}', '{"value":1e500}'])
def test_malformed_tool_arguments_never_produce_a_note(raw):
    with pytest.raises(ChatError):
        list(
            parse_stream(
                [
                    {"contentBlockStart": {"start": {"toolUse": {"name": "note_finding", "toolUseId": "x"}}}},
                    {"contentBlockDelta": {"delta": {"toolUse": {"input": raw}}}},
                    {"contentBlockStop": {}},
                    {"messageStop": {"stopReason": "tool_use"}},
                ]
            )
        )
