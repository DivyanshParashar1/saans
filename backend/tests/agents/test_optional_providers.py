"""Provider contracts with no external network, CLI sessions or API keys."""

import io
import json
import subprocess
from unittest.mock import Mock

import pytest

from saans import stt
from saans.chat.claude_cli import ClaudeCliChatClient
from saans.chat.types import ChatError, ChatMessage, Done, TextDelta, ToolCall, ToolResult, ToolSpec
from saans.llm.ollama import OllamaChatClient
from saans.llm.sagemaker import ModelCallError
from saans.stt import GnaniTranscriber, get_transcriber


@pytest.fixture
def http(monkeypatch):
    opener = Mock()
    monkeypatch.setattr("urllib.request.urlopen", opener)
    return opener


def test_gnani_transcriber_multipart_and_precedence(http, monkeypatch):
    monkeypatch.setenv("GNANI_API_KEY", "test-key")
    monkeypatch.setenv("GNANI_STT_MODEL", "test-model")
    monkeypatch.setenv("STT_URL", "http://unused")
    provider = get_transcriber()
    assert isinstance(provider, GnaniTranscriber)
    http.return_value = io.BytesIO('{"transcript": " खाँसी है ", "model": "prisma"}'.encode())
    result = provider.transcribe(b"RIFF\x00data")
    assert result.text == "खाँसी है" and result.provider == "prisma"
    request = http.call_args.args[0]
    assert request.full_url == GnaniTranscriber.URL and request.get_method() == "POST"
    assert request.get_header("X-api-key-id") == "test-key"
    assert request.get_header("User-agent").startswith("Saans/")
    boundary = request.get_header("Content-type").split("boundary=")[1].encode()
    assert request.data.endswith(b"--" + boundary + b"--\r\n")
    assert b'name="model"\r\n\r\ntest-model' in request.data
    assert b'name="language_code"\r\n\r\nindic-auto' in request.data
    assert b"audio/wav\r\n\r\nRIFF\x00data" in request.data


def test_gnani_invalid_language_and_missing_transcript(http):
    provider = GnaniTranscriber("test-key")
    with pytest.raises(ValueError):
        provider.transcribe(b"audio", "xx")
    http.assert_not_called()
    http.return_value = io.BytesIO(b'{"transcript":null}')
    with pytest.raises(RuntimeError, match="no transcript"):
        provider.transcribe(b"audio", "en")


def test_gnani_secret_refresh_and_rotation(monkeypatch):
    monkeypatch.delenv("GNANI_API_KEY", raising=False)
    monkeypatch.setenv("GNANI_SECRET_ID", "test/gnani")
    monkeypatch.setattr(stt, "_secret_cache", None)
    clock = Mock(return_value=1)
    monkeypatch.setattr(stt, "time", Mock(monotonic=clock))
    client = Mock()
    monkeypatch.setattr("boto3.client", lambda *args, **kwargs: client)
    client.get_secret_value.side_effect = [
        {"SecretString": '{"unrelated":"unused"}'},
        {"SecretString": '{"GNANI_API_KEY":"first"}'},
        {"SecretString": "second"},
    ]
    with pytest.raises(RuntimeError):
        get_transcriber(require_gnani=True)
    for _ in range(2):
        assert get_transcriber(require_gnani=True).api_key == "first"
    assert client.get_secret_value.call_count == 2
    clock.return_value = 62
    assert get_transcriber(require_gnani=True).api_key == "second"


def test_ollama_local_request(http):
    client = OllamaChatClient("medgemma", base_url="http://localhost:11434/", timeout_s=3)
    http.return_value = io.BytesIO('{"choices":[{"message":{"content":"ठीक"}}]}'.encode())
    messages = [{"role": "user", "content": "बात"}]
    assert client.generate("system", messages, 81, 0.2) == "ठीक"
    request = http.call_args.args[0]
    assert request.full_url == "http://localhost:11434/v1/chat/completions"
    assert http.call_args.kwargs["timeout"] == 3
    assert json.loads(request.data) == {
        "model": "medgemma",
        "messages": [{"role": "system", "content": "system"}, *messages],
        "temperature": 0.2,
        "max_tokens": 81,
        "stream": False,
    }


@pytest.mark.parametrize("response", [b"not json", b"{}", TimeoutError()])
def test_ollama_error_contract(http, response):
    if isinstance(response, Exception):
        http.side_effect = response
    else:
        http.return_value = io.BytesIO(response)
    with pytest.raises(ModelCallError):
        OllamaChatClient("medgemma").generate("", [], 20)


@pytest.fixture
def cli(monkeypatch, tmp_path):
    monkeypatch.setattr("saans.chat.claude_cli.shutil.which", lambda binary: "/mock/claude")
    monkeypatch.setattr("saans.chat.claude_cli.tempfile.mkdtemp", lambda **kw: str(tmp_path))
    run = Mock()
    return ClaudeCliChatClient(model="sonnet", timeout_s=4, runner=run), run


def test_claude_plain_text_and_subprocess(cli):
    client, run = cli
    run.return_value = subprocess.CompletedProcess(
        [], 0, json.dumps({"result": " नमस्ते ", "usage": {"input_tokens": 10, "output_tokens": 4}})
    )
    history = [
        ChatMessage.user("खाँसी"),
        ChatMessage.assistant(tool_calls=[ToolCall("t", "note", {})]),
        ChatMessage.results([ToolResult("t", "ok")]),
    ]
    assert list(client.stream("system", history)) == [TextDelta("नमस्ते"), Done("end_turn", 10, 4)]
    cmd = run.call_args.args[0]
    assert cmd[:4] == ["claude", "-p", "--model", "sonnet"]
    assert "--no-session-persistence" in cmd and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--tools") + 1] == ""
    assert run.call_args.kwargs["timeout"] == 4
    prompt = run.call_args.kwargs["input"]
    assert "[user] खाँसी" in prompt and "[tool result] ok" in prompt and '"name": "note"' in prompt


def test_claude_tool_response(cli):
    client, run = cli
    raw = """```json
{"tool_call":{"name":"note","arguments":{"days":4}}}
```"""
    run.return_value = subprocess.CompletedProcess([], 0, json.dumps({"result": raw}))
    call, done = list(
        client.stream("system", [], tools=[ToolSpec("note", "Record days", {"type": "object"})])
    )
    assert isinstance(call, ToolCall) and call.name == "note" and call.arguments == {"days": 4}
    assert done == Done("tool_use")
    assert "Record days" in run.call_args.args[0][-1]


@pytest.mark.parametrize(
    "response",
    [
        subprocess.TimeoutExpired("claude", 4),
        subprocess.CompletedProcess([], 1, '{"result":"error"}'),
        subprocess.CompletedProcess([], 0, '{"is_error":true}'),
        subprocess.CompletedProcess([], 0, "not json"),
    ],
)
def test_claude_errors(cli, response):
    client, run = cli
    if isinstance(response, Exception):
        run.side_effect = response
    else:
        run.return_value = response
    with pytest.raises(ChatError):
        list(client.stream("system", []))
