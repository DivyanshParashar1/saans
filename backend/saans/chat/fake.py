"""Scripted chat client for tests and local runs without any provider."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from saans.chat.types import ChatEvent, ChatMessage, Done, TextDelta, ToolCall, ToolSpec


@dataclass
class FakeTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class FakeChatClient:
    """Replays ``script`` turn by turn (then repeats a polite default), streaming text word by word."""

    provider = "fake"

    def __init__(self, script: list[FakeTurn] | None = None, model_id: str = "fake-chat") -> None:
        self.model_id = model_id
        self._script = list(script or [])
        self.calls: list[dict] = []  # what each call received, for assertions

    def stream(
        self,
        system: str,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> Iterator[ChatEvent]:
        self.calls.append({"system": system, "messages": list(messages), "tools": list(tools or [])})
        turn = self._script.pop(0) if self._script else FakeTurn("Thank you. Please tell me more.")
        words = turn.text.split(" ") if turn.text else []
        for i, w in enumerate(words):
            yield TextDelta(w if i == 0 else " " + w)
        yield from turn.tool_calls
        yield Done("tool_use" if turn.tool_calls else "end_turn", 10, len(words))
