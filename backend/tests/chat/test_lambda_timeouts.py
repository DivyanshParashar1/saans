"""Offline coverage of the API's per-provider timeout and retry defaults."""

from unittest.mock import Mock

import pytest
from botocore.exceptions import ReadTimeoutError

from saans.chat import ChatError
from saans.chat.config import _secret_value, get_chat_client
from saans.llm.factory import get_model_client
from saans.llm.sagemaker import ModelCallError


@pytest.mark.parametrize("hosted", [True, False])
def test_sagemaker_timeout(monkeypatch, hosted):
    monkeypatch.delenv("MEDGEMMA_OLLAMA_MODEL", raising=False)
    monkeypatch.setenv("MEDGEMMA_ENDPOINT", "test")
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "api" if hosted else "")
    factory = Mock()
    monkeypatch.setattr("boto3.client", factory)
    factory.return_value.invoke_endpoint.side_effect = ReadTimeoutError(endpoint_url="test")
    model = get_model_client()
    config = factory.call_args.kwargs["config"]
    assert config.read_timeout == (9 if hosted else 60)
    assert config.connect_timeout == (1 if hosted else 5)
    assert config.retries == ({"total_max_attempts": 1} if hosted else {"max_attempts": 1})
    model._sleep = Mock()
    with pytest.raises(ModelCallError):
        model.generate("system", [], 20)
    assert factory.return_value.invoke_endpoint.call_count == (1 if hosted else 3)


@pytest.mark.parametrize("hosted", [True, False])
def test_bedrock_timeout(monkeypatch, hosted):
    factory = Mock()
    monkeypatch.setattr("boto3.client", factory)
    factory.return_value.converse_stream.side_effect = ReadTimeoutError(endpoint_url="test")
    chat = get_chat_client({"CHAT_PROVIDER": "bedrock", "AWS_LAMBDA_FUNCTION_NAME": "api" if hosted else ""})
    config = factory.call_args.kwargs["config"]
    assert config.read_timeout == (6 if hosted else 30)
    assert config.connect_timeout == (1 if hosted else 5)
    assert config.retries == ({"total_max_attempts": 1} if hosted else {"max_attempts": 1})
    chat._sleep = Mock()
    with pytest.raises(ChatError):
        list(chat.stream("system", []))
    assert factory.return_value.converse_stream.call_count == (1 if hosted else 3)


def test_openrouter_in_lambda(monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "api")
    factory = Mock()
    factory.return_value.get_secret_value.return_value = {"SecretString": "test"}
    monkeypatch.setattr("boto3.client", factory)
    _secret_value.cache_clear()
    try:
        chat = get_chat_client(
            {
                "CHAT_PROVIDER": "openrouter",
                "OPENROUTER_SECRET_ID": "test",
                "AWS_LAMBDA_FUNCTION_NAME": "api",
                "CHAT_TIMEOUT_S": "3.5",
            }
        )
    finally:
        _secret_value.cache_clear()
    config = factory.call_args.kwargs["config"]
    assert (config.connect_timeout, config.read_timeout, config.retries) == (1, 2, {"total_max_attempts": 1})
    chat._transport = Mock(return_value=(503, []))
    with pytest.raises(ChatError):
        list(chat.stream("system", []))
    assert chat._transport.call_count == 1
    assert chat._transport.call_args.args[-1] == 3.5
