"""Which chat model Saans Didi uses, chosen by environment variables (locally: ``backend/.env``).

    CHAT_PROVIDER   openrouter | bedrock | claude-cli | fake          (default: fake)
    CHAT_MODEL      an alias from MODELS, or a raw provider model id  (default: qwen3-235b)
    CHAT_BEDROCK_REGION   region for Bedrock calls          (default: AWS_REGION, else ap-southeast-2)
    CHAT_BEDROCK_PROFILE  local only: AWS profile for Bedrock calls (default: the ambient credentials)
    OPENROUTER_API_KEY    the key itself (local .env only, never committed)
    OPENROUTER_SECRET_ID  or: a Secrets Manager secret holding it (deployed Lambda)
    CHAT_TIMEOUT_S        per-call read timeout             (default: 6 in Lambda, 30 locally)

Swapping models is a one-line change: ``CHAT_MODEL=qwen3-235b`` or ``CHAT_PROVIDER=bedrock``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache

from saans.chat.types import ChatClient, ChatError

DEFAULT_MODEL = "qwen3-235b"
DEFAULT_REGION = "ap-southeast-2"


@dataclass(frozen=True)
class ModelEntry:
    openrouter: str
    # Bedrock id per region ("*" = any other region). Claude needs an inference profile: au. in Sydney,
    # in. in Mumbai, global. elsewhere.
    bedrock: dict[str, str] = field(default_factory=dict)

    def bedrock_id(self, region: str) -> str:
        return self.bedrock.get(region) or self.bedrock["*"]


# Every model here is listed on both OpenRouter and Bedrock (checked 18 Dec 2026, Sydney and Mumbai).
MODELS: dict[str, ModelEntry] = {
    "claude-haiku-4.5": ModelEntry(
        "anthropic/claude-haiku-4.5",
        {
            "ap-southeast-2": "au.anthropic.claude-haiku-4-5-20251001-v1:0",
            "ap-south-1": "in.anthropic.claude-haiku-4-5-20251001-v1:0",
            "us-east-1": "us.anthropic.claude-haiku-4-5-20251001-v1:0",
            "*": "global.anthropic.claude-haiku-4-5-20251001-v1:0",
        },
    ),
    "claude-sonnet-4.6": ModelEntry(
        "anthropic/claude-sonnet-4.6", {"*": "global.anthropic.claude-sonnet-4-6"}
    ),
    "qwen3-235b": ModelEntry("qwen/qwen3-235b-a22b-2507", {"*": "qwen.qwen3-235b-a22b-2507-v1:0"}),
    "nova-2-lite": ModelEntry("amazon/nova-2-lite-v1", {"*": "global.amazon.nova-2-lite-v1:0"}),
    "kimi-k2.5": ModelEntry("moonshotai/kimi-k2.5", {"*": "moonshotai.kimi-k2.5"}),
}


def resolve_model_id(provider: str, model: str, region: str = DEFAULT_REGION) -> str:
    """Alias → the provider's id. Anything not in MODELS is passed through as a raw id."""
    entry = MODELS.get(model)
    if entry is None:
        return model
    return entry.openrouter if provider == "openrouter" else entry.bedrock_id(region)


@lru_cache(maxsize=4)
def _secret_value(secret_id: str, region: str) -> str:
    import boto3
    from botocore.config import Config

    config = None
    if os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        config = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1})
    client = boto3.client("secretsmanager", region_name=region, config=config)
    raw = client.get_secret_value(SecretId=secret_id)["SecretString"]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw.strip()
    if isinstance(data, dict) and data:  # {"openrouter-key": "sk-or-..."} or similar
        return str(next(iter(data.values()))).strip()
    return raw.strip()


def openrouter_key(env: os._Environ | dict = os.environ) -> str:
    if env.get("OPENROUTER_API_KEY"):
        return env["OPENROUTER_API_KEY"].strip()
    secret = env.get("OPENROUTER_SECRET_ID")
    if secret:
        return _secret_value(secret, env.get("AWS_REGION", DEFAULT_REGION))
    return ""


def get_chat_client(env: os._Environ | dict = os.environ) -> ChatClient:
    provider = (env.get("CHAT_PROVIDER") or "fake").strip().lower()
    model = (env.get("CHAT_MODEL") or DEFAULT_MODEL).strip()
    if provider in {"fake", "claude-cli"} and env.get("AWS_LAMBDA_FUNCTION_NAME"):
        # A deployed API never talks through a scripted stand-in: no provider means the conversation fails.
        raise ChatError("CHAT_PROVIDER is not set to a real model (openrouter or bedrock)")
    # The conversation loop already retries a failed call. In Lambda keep
    # that single retry layer so a failure is reported within the API timeout.
    hosted = bool(env.get("AWS_LAMBDA_FUNCTION_NAME"))
    timeout = float(env.get("CHAT_TIMEOUT_S") or (6 if hosted else 30))
    retries = 0 if hosted else 2
    if provider == "fake":
        from saans.chat.fake import FakeChatClient

        return FakeChatClient()
    if provider == "openrouter":
        from saans.chat.openrouter import OpenRouterChatClient

        return OpenRouterChatClient(
            resolve_model_id("openrouter", model), openrouter_key(env), timeout_s=timeout, retries=retries
        )
    if provider == "bedrock":
        from saans.chat.bedrock import BedrockChatClient

        region = env.get("CHAT_BEDROCK_REGION") or env.get("AWS_REGION") or DEFAULT_REGION
        return BedrockChatClient(
            resolve_model_id("bedrock", model, region),
            region,
            timeout_s=timeout,
            retries=retries,
            hosted=hosted,
            profile=None if hosted else (env.get("CHAT_BEDROCK_PROFILE") or None),
        )
    if provider == "claude-cli":  # local testing only: headless Claude Code, e.g. CHAT_MODEL=sonnet
        from saans.chat.claude_cli import ClaudeCliChatClient

        return ClaudeCliChatClient(
            model if env.get("CHAT_MODEL") else "sonnet", timeout_s=max(timeout, 120.0)
        )
    raise ChatError(f"unknown CHAT_PROVIDER {provider!r} (use openrouter, bedrock, claude-cli or fake)")
