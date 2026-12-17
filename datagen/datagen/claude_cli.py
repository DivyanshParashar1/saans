"""Generate text through headless Claude Code (`claude -p`) on the user's Claude subscription.

A generator whose model_id starts with ``claude-cli:`` (e.g. ``claude-cli:haiku``) is routed here
instead of Bedrock. Each call runs ``claude -p`` with no tools, no MCP servers, no settings and no
saved session, from an empty working directory, so the model only sees our system + user prompt.
Temperature cannot be set this way: give such generators ``supports_temperature: false``.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any

from datagen.bedrock import BedrockError, GuardrailResult, LLMClient, LLMResponse

CLI_PREFIX = "claude-cli:"

# Error text that means "wait and try again" (subscription rate limits, overload, network).
_RETRYABLE_HINTS = (
    "rate limit",
    "rate_limit",
    "overloaded",
    "429",
    "529",
    "timeout",
    "timed out",
    "try again",
)


def is_cli_model(model_id: str) -> bool:
    return model_id.startswith(CLI_PREFIX)


class ClaudeCLIClient:
    def __init__(
        self,
        *,
        binary: str = "claude",
        max_parallel: int = 3,
        timeout_s: float = 300.0,
        max_retries: int = 5,
        base_delay: float = 20.0,
        max_delay: float = 300.0,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.binary = binary
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay
        self._run = runner
        self._sleep = sleep
        self._slots = threading.BoundedSemaphore(max_parallel)
        self._cwd = tempfile.mkdtemp(prefix="datagen-claude-cli-")

    def command(self, model: str, system: str) -> list[str]:
        cmd = [
            self.binary,
            "-p",
            "--model",
            model,
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "",
            "--no-session-persistence",
            "--output-format",
            "json",
        ]
        if system:
            cmd += ["--system-prompt", system]
        return cmd

    def _once(self, model: str, system: str, user: str) -> dict[str, Any]:
        with self._slots:
            proc = self._run(
                self.command(model, system),
                input=user,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                cwd=self._cwd,
            )
        try:
            out = json.loads(proc.stdout)
        except (json.JSONDecodeError, TypeError):
            raise BedrockError(
                f"claude-cli exit={proc.returncode}: {(proc.stderr or proc.stdout or '')[:300]}"
            ) from None
        if out.get("is_error") or proc.returncode != 0:
            raise BedrockError(f"claude-cli error: {str(out.get('result'))[:300]}")
        return out

    def generate(
        self, model_id: str, system: str, user: str, *, temperature: float | None, max_tokens: int
    ) -> LLMResponse:
        model = model_id[len(CLI_PREFIX) :] if is_cli_model(model_id) else model_id
        attempt = 0
        t0 = time.perf_counter()
        while True:
            try:
                out = self._once(model, system, user)
                break
            except (BedrockError, subprocess.TimeoutExpired) as e:
                retryable = isinstance(e, subprocess.TimeoutExpired) or any(
                    h in str(e).lower() for h in _RETRYABLE_HINTS
                )
                if not retryable or attempt >= self.max_retries:
                    raise BedrockError(str(e)) from e
                delay = min(self.max_delay, self.base_delay * (2**attempt))
                self._sleep(delay * random.uniform(0.5, 1.0))
                attempt += 1
        usage = out.get("usage") or {}
        input_tokens = (
            int(usage.get("input_tokens", 0))
            + int(usage.get("cache_creation_input_tokens", 0))
            + int(usage.get("cache_read_input_tokens", 0))
        )
        return LLMResponse(
            text=str(out.get("result") or ""),
            input_tokens=input_tokens,
            output_tokens=int(usage.get("output_tokens", 0)),
            latency_s=round(time.perf_counter() - t0, 3),
            stop_reason=out.get("stop_reason") or out.get("subtype"),
        )

    def apply_guardrail(self, text: str) -> GuardrailResult | None:
        return None

    def close(self) -> None:
        shutil.rmtree(self._cwd, ignore_errors=True)


class RoutingClient:
    """Send ``claude-cli:*`` model ids to headless Claude Code and everything else to Bedrock."""

    def __init__(self, bedrock: LLMClient, cli: LLMClient) -> None:
        self.bedrock = bedrock
        self.cli = cli

    def generate(
        self, model_id: str, system: str, user: str, *, temperature: float | None, max_tokens: int
    ) -> LLMResponse:
        target = self.cli if is_cli_model(model_id) else self.bedrock
        return target.generate(model_id, system, user, temperature=temperature, max_tokens=max_tokens)

    def apply_guardrail(self, text: str) -> GuardrailResult | None:
        return self.bedrock.apply_guardrail(text)
