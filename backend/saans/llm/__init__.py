"""Model client interface. Implementations: SageMaker MedGemma endpoint, and a fake for tests."""

from __future__ import annotations

from typing import Protocol


class ModelClient(Protocol):
    model_id: str

    def generate(
        self, system: str, messages: list[dict[str, str]], max_tokens: int, temperature: float = 0.0
    ) -> str:
        """Chat completion. ``messages`` are {"role": "user"|"assistant", "content": str}. Returns the text."""
        ...
