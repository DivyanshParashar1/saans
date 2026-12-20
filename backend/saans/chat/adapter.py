"""Lets a chat client (the talking agent's model) act as a ``ModelClient``.

The assessment writes the slip through ``ModelClient.generate``; this adapter sends that call to the chat model,
then the assessment validates the entire reply before releasing any text.
"""

from __future__ import annotations

from saans.chat.types import ChatClient, ChatError, ChatMessage, collect


class ChatModelAdapter:
    def __init__(self, client: ChatClient) -> None:
        self._client = client

    @property
    def model_id(self) -> str:
        return self._client.model_id

    def generate(
        self, system: str, messages: list[dict[str, str]], max_tokens: int, temperature: float = 0.0
    ) -> str:
        turns = [ChatMessage(role=m["role"], text=m["content"]) for m in messages]  # type: ignore[arg-type]
        try:
            result = collect(
                self._client.stream(system, turns, max_tokens=max_tokens, temperature=temperature)
            )
        except ChatError:
            raise
        except Exception as e:
            raise ChatError(f"chat model failed: {type(e).__name__}: {e}") from e
        if result.tool_calls or result.stop_reason not in {"end_turn", "stop"}:
            raise ChatError("slip writer did not return a complete text response")
        if not result.text.strip():
            raise ChatError("chat model returned no text")
        return result.text
