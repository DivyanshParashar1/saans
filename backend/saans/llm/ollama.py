"""MedGemma served by a local Ollama (OpenAI-compatible ``/v1/chat/completions``). Offline testing only."""

from __future__ import annotations

import json
import urllib.request

from saans.llm.sagemaker import ModelCallError, parse_reply


class OllamaChatClient:
    def __init__(
        self, model: str, base_url: str = "http://localhost:11434", timeout_s: float = 300.0
    ) -> None:
        self.model = model
        self.model_id = f"ollama:{model}"
        self.url = base_url.rstrip("/") + "/v1/chat/completions"
        self.timeout_s = timeout_s

    def generate(
        self, system: str, messages: list[dict[str, str]], max_tokens: int, temperature: float = 0.0
    ) -> str:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        req = urllib.request.Request(
            self.url,
            data=json.dumps(body, ensure_ascii=False).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                return parse_reply(json.loads(r.read()))
        except (OSError, ValueError) as e:  # URLError, timeouts, bad JSON
            raise ModelCallError(f"ollama {self.model} failed: {e}") from e
