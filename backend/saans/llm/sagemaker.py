"""MedGemma served from a SageMaker endpoint that speaks the OpenAI chat format."""

from __future__ import annotations

import json
import time
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

DEFAULT_REGION = "ap-southeast-2"
_RETRY_CODES = {
    "ThrottlingException",
    "ModelError",
    "ServiceUnavailable",
    "InternalFailure",
    "InternalServerError",
}


class ModelCallError(RuntimeError):
    """The endpoint could not produce a reply. Callers fall back instead of crashing."""


def parse_reply(payload: Any) -> str:
    """OpenAI-style ``choices[0].message.content``, also ``generated_text`` shapes."""
    if isinstance(payload, list) and payload:
        payload = payload[0]
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        raise ModelCallError(f"unexpected reply shape: {type(payload).__name__}")
    choices = payload.get("choices")
    if choices:
        first = choices[0]
        msg = first.get("message") or {}
        content = msg.get("content", first.get("text"))
        if isinstance(content, str):
            return content
    for key in ("generated_text", "text", "output"):
        if isinstance(payload.get(key), str):
            return payload[key]
    raise ModelCallError("reply has no text")


class SageMakerChatClient:
    def __init__(
        self,
        endpoint_name: str,
        region: str = DEFAULT_REGION,
        *,
        client: Any = None,
        timeout_s: float = 60.0,
        retries: int = 2,
        sleep=time.sleep,
    ) -> None:
        self.endpoint_name = endpoint_name
        self.model_id = f"sagemaker:{endpoint_name}"
        self.retries = retries
        self._sleep = sleep
        self._client = client or boto3.client(
            "sagemaker-runtime",
            region_name=region,
            config=Config(read_timeout=timeout_s, connect_timeout=5, retries={"max_attempts": 1}),
        )

    def generate(
        self, system: str, messages: list[dict[str, str]], max_tokens: int, temperature: float = 0.0
    ) -> str:
        body = {
            "messages": [{"role": "system", "content": system}, *messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                resp = self._client.invoke_endpoint(
                    EndpointName=self.endpoint_name,
                    ContentType="application/json",
                    Accept="application/json",
                    Body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                )
                raw = resp["Body"].read()
                try:
                    return parse_reply(json.loads(raw))
                except json.JSONDecodeError:
                    return raw.decode("utf-8", errors="replace")
            except ClientError as e:
                last = e
                code = e.response.get("Error", {}).get("Code", "")
                status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
                if code not in _RETRY_CODES and status < 500:
                    break
            except BotoCoreError as e:  # timeouts, connection resets
                last = e
            if attempt < self.retries:
                self._sleep(0.5 * 2**attempt)
        raise ModelCallError(f"endpoint {self.endpoint_name} failed: {last}") from last
