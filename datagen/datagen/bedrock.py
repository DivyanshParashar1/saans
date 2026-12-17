"""LLM client interface: real Bedrock Converse client and a deterministic mock."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from datagen.mock import mock_generate

RETRYABLE_CODES = frozenset(
    {
        "ThrottlingException",
        "TooManyRequestsException",
        "ServiceUnavailableException",
        "ModelTimeoutException",
        "InternalServerException",
        "ModelNotReadyException",
    }
)


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    stop_reason: str | None = None


@dataclass
class GuardrailResult:
    blocked: bool
    action: str  # "NONE" | "GUARDRAIL_INTERVENED"


class LLMClient(Protocol):
    def generate(
        self, model_id: str, system: str, user: str, *, temperature: float | None, max_tokens: int
    ) -> LLMResponse: ...

    def apply_guardrail(self, text: str) -> GuardrailResult | None:
        """Return None when no guardrail is configured."""
        ...


class BedrockError(RuntimeError):
    pass


class CredentialsExpired(BedrockError):
    """AWS credentials are gone or expired: every further call would fail, so the run stops."""


_AUTH_MARKERS = (
    "LoginRefreshRequired",
    "ExpiredToken",
    "NoCredentials",
    "UnrecognizedClient",
    "InvalidClientTokenId",
    "TokenRefreshRequired",
    "SSOTokenLoadError",
)


def is_auth_failure(e: BaseException) -> bool:
    text = f"{type(e).__name__}: {e}"
    return isinstance(e, CredentialsExpired) or any(m in text for m in _AUTH_MARKERS)


class BedrockConverseClient:
    """Thin wrapper over bedrock-runtime `converse` with backoff and optional ApplyGuardrail."""

    def __init__(
        self,
        region: str = "ap-south-1",
        profile: str | None = None,
        *,
        guardrail_id: str | None = None,
        guardrail_version: str | None = None,
        max_retries: int = 6,
        base_delay: float = 1.0,
        max_delay: float = 30.0,
        client: Any = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if client is None:
            import boto3
            from botocore.config import Config as BotoConfig

            session = boto3.Session(profile_name=profile, region_name=region)
            client = session.client(
                "bedrock-runtime",
                config=BotoConfig(
                    retries={"mode": "adaptive", "max_attempts": 3},
                    read_timeout=120,
                    connect_timeout=10,
                ),
            )
        self._client = client
        self.guardrail_id = guardrail_id
        self.guardrail_version = guardrail_version
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay
        self._sleep = sleep

    # -- retry helper
    def _with_retries(self, fn: Callable[[], Any]) -> Any:
        from botocore.exceptions import ClientError, ReadTimeoutError

        attempt = 0
        while True:
            try:
                return fn()
            except (ClientError, ReadTimeoutError) as e:
                code = (
                    e.response.get("Error", {}).get("Code", "")
                    if isinstance(e, ClientError)
                    else "ModelTimeoutException"
                )
                if code not in RETRYABLE_CODES or attempt >= self.max_retries:
                    raise BedrockError(f"{code or type(e).__name__}: {e}") from e
                delay = min(self.max_delay, self.base_delay * (2**attempt))
                self._sleep(delay * random.uniform(0.5, 1.0))  # jitter
                attempt += 1

    def generate(
        self, model_id: str, system: str, user: str, *, temperature: float | None, max_tokens: int
    ) -> LLMResponse:
        inference: dict[str, Any] = {"maxTokens": max_tokens}
        if temperature is not None:  # None = model rejects the field (e.g. Kimi K3.x)
            inference["temperature"] = temperature
        request: dict[str, Any] = {
            "modelId": model_id,
            "messages": [{"role": "user", "content": [{"text": user}]}],
            "inferenceConfig": inference,
        }
        if system:
            request["system"] = [{"text": system}]
        t0 = time.perf_counter()
        resp = self._with_retries(lambda: self._client.converse(**request))
        latency = time.perf_counter() - t0
        blocks = resp.get("output", {}).get("message", {}).get("content", [])
        # Skip reasoningContent / toolUse blocks; keep only text.
        text = "".join(b["text"] for b in blocks if "text" in b)
        usage = resp.get("usage", {})
        return LLMResponse(
            text=text,
            input_tokens=int(usage.get("inputTokens", 0)),
            output_tokens=int(usage.get("outputTokens", 0)),
            latency_s=round(latency, 3),
            stop_reason=resp.get("stopReason"),
        )

    def apply_guardrail(self, text: str) -> GuardrailResult | None:
        if not (self.guardrail_id and self.guardrail_version):
            return None
        resp = self._with_retries(
            lambda: self._client.apply_guardrail(
                guardrailIdentifier=self.guardrail_id,
                guardrailVersion=self.guardrail_version,
                source="OUTPUT",
                content=[{"text": {"text": text}}],
            )
        )
        action = resp.get("action", "NONE")
        return GuardrailResult(blocked=action == "GUARDRAIL_INTERVENED", action=action)


class MockClient:
    """Deterministic offline client. Outputs derive from the prompt via datagen.mock."""

    def __init__(self, bad_rate: float = 0.0, guardrail_enabled: bool = False) -> None:
        self.bad_rate = bad_rate
        self.guardrail_enabled = guardrail_enabled

    def generate(
        self, model_id: str, system: str, user: str, *, temperature: float | None, max_tokens: int
    ) -> LLMResponse:
        text = mock_generate(model_id, system, user, self.bad_rate)
        return LLMResponse(
            text=text,
            input_tokens=(len(system) + len(user)) // 4,
            output_tokens=max(1, len(text) // 4),
            latency_s=0.001,
            stop_reason="end_turn",
        )

    def apply_guardrail(self, text: str) -> GuardrailResult | None:
        if not self.guardrail_enabled:
            return None
        blocked = "BLOCKME" in text
        return GuardrailResult(blocked, "GUARDRAIL_INTERVENED" if blocked else "NONE")


def list_models(
    region: str, profile: str | None = None, client: Any = None
) -> dict[str, list[dict[str, str]]]:
    """Foundation models and inference profiles visible in the region (for filling config.yaml)."""
    if client is None:
        import boto3

        client = boto3.Session(profile_name=profile, region_name=region).client("bedrock")
    bedrock = client
    models = [
        {
            "id": m["modelId"],
            "provider": m.get("providerName", ""),
            "name": m.get("modelName", ""),
            "output": ",".join(m.get("outputModalities", [])),
            "inference": ",".join(m.get("inferenceTypesSupported", [])),
        }
        for m in bedrock.list_foundation_models().get("modelSummaries", [])
    ]
    profiles: list[dict[str, str]] = []
    token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"maxResults": 100}
        if token:
            kwargs["nextToken"] = token
        resp = bedrock.list_inference_profiles(**kwargs)
        profiles += [
            {
                "id": p["inferenceProfileId"],
                "name": p.get("inferenceProfileName", ""),
                "type": p.get("type", ""),
            }
            for p in resp.get("inferenceProfileSummaries", [])
        ]
        token = resp.get("nextToken")
        if not token:
            break
    return {"foundation_models": models, "inference_profiles": profiles}
