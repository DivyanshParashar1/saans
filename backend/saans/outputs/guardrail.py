"""Bedrock Guardrails check on the text a family will hear and read."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import boto3
from botocore.config import Config

from saans.models.visit import GuardrailResult

_POLICY_KEYS = (
    "topicPolicy",
    "contentPolicy",
    "wordPolicy",
    "sensitiveInformationPolicy",
    "contextualGroundingPolicy",
)


@dataclass
class GuardrailCheck:
    intervened: bool
    blocked: list[str] = field(default_factory=list)

    def to_result(self) -> GuardrailResult:
        return GuardrailResult(
            action="GUARDRAIL_INTERVENED" if self.intervened else "NONE", blocked=self.blocked
        )


class BedrockGuardrail:
    def __init__(
        self,
        guardrail_id: str,
        version: str = "DRAFT",
        region: str | None = None,
        *,
        client: Any = None,
    ) -> None:
        self.guardrail_id = guardrail_id
        self.version = version
        self._client = client or boto3.client(
            "bedrock-runtime",
            region_name=region or os.environ.get("AWS_REGION", "ap-southeast-2"),
            config=Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}),
        )

    def check(self, texts: list[str]) -> GuardrailCheck:
        """Apply the guardrail to model output (source OUTPUT). Raises if the service call fails."""
        resp = self._client.apply_guardrail(
            guardrailIdentifier=self.guardrail_id,
            guardrailVersion=self.version,
            source="OUTPUT",
            content=[{"text": {"text": t}} for t in texts if t.strip()],
        )
        if resp.get("action") == "NONE":
            return GuardrailCheck(False)
        if resp.get("action") != "GUARDRAIL_INTERVENED":
            raise ValueError("Missing or unknown guardrail action")
        blocked: list[str] = []
        for a in resp.get("assessments", []):
            for key in _POLICY_KEYS:
                if a.get(key) and key not in blocked:
                    blocked.append(key)
        return GuardrailCheck(True, blocked)


def from_env() -> BedrockGuardrail | None:
    gid = os.environ.get("GUARDRAIL_ID")
    if not gid:
        return None
    return BedrockGuardrail(gid, os.environ.get("GUARDRAIL_VERSION", "DRAFT"))
