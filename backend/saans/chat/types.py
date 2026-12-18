"""Provider-neutral chat types: messages, tools, and the streamed events every provider yields."""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class ChatError(RuntimeError):
    """The provider could not produce a reply. Callers fall back instead of crashing."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the arguments (an "object" schema)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    tool_call_id: str
    content: str  # JSON text or plain text, as the tool returned it


@dataclass
class ChatMessage:
    """One turn. ``user`` turns carry text and/or tool results; ``assistant`` turns text and/or tool calls."""

    role: Literal["user", "assistant"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)

    @classmethod
    def user(cls, text: str) -> ChatMessage:
        return cls("user", text=text)

    @classmethod
    def assistant(cls, text: str = "", tool_calls: list[ToolCall] | None = None) -> ChatMessage:
        return cls("assistant", text=text, tool_calls=list(tool_calls or []))

    @classmethod
    def results(cls, results: list[ToolResult]) -> ChatMessage:
        return cls("user", tool_results=list(results))


# ---- streamed events -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class Done:
    stop_reason: str  # "end_turn" | "tool_use" | "max_tokens" | provider-specific
    input_tokens: int = 0
    output_tokens: int = 0


ChatEvent = TextDelta | ToolCall | Done


class ChatClient(Protocol):
    provider: str
    model_id: str

    def stream(
        self,
        system: str,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> Iterator[ChatEvent]:
        """Yield text as it arrives, each complete tool call, then one ``Done``. Raises ``ChatError``."""
        ...


@dataclass
class ChatResult:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    input_tokens: int
    output_tokens: int
    first_token_ms: int | None  # time to the first text or tool call
    total_ms: int

    def message(self) -> ChatMessage:
        """The assistant turn to append to the history."""
        return ChatMessage.assistant(self.text, self.tool_calls)


def collect(events: Iterator[ChatEvent], *, clock=time.monotonic) -> ChatResult:
    """Drain a stream into one result, timing the first token (the latency the mother hears)."""
    start = clock()
    first: float | None = None
    parts: list[str] = []
    calls: list[ToolCall] = []
    done = Done("end_turn")
    for ev in events:
        if isinstance(ev, (TextDelta, ToolCall)) and first is None:
            first = clock()
        if isinstance(ev, TextDelta):
            parts.append(ev.text)
        elif isinstance(ev, ToolCall):
            calls.append(ev)
        elif isinstance(ev, Done):
            done = ev
    end = clock()
    return ChatResult(
        text="".join(parts),
        tool_calls=calls,
        stop_reason=done.stop_reason,
        input_tokens=done.input_tokens,
        output_tokens=done.output_tokens,
        first_token_ms=None if first is None else int((first - start) * 1000),
        total_ms=int((end - start) * 1000),
    )
