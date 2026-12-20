"""Scripted chat client for tests and local runs without any provider."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from saans.chat.types import ChatEvent, ChatMessage, Done, TextDelta, ToolCall, ToolSpec


@dataclass
class FakeTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


def _default_turn(system: str, messages: list[ChatMessage] | None = None) -> FakeTurn:
    """What the stand-in says when its script is used up: a read-back when asked for one, else a short question,
    in the language the system prompt asks for. Tests and local runs only: Lambda refuses the fake provider."""
    hindi = "Speak only Hindi" in system or "Say it in Hindi" in system
    if system.startswith("You are Saans Didi, talking by voice") and "The fact: " in system:
        from saans.agents.readback import _STATEMENTS

        meaning = system.split("The fact: ", 1)[1].split("\n", 1)[0].strip()
        for present, absent in _STATEMENTS.values():
            for hi, en in (present, absent):
                if en == meaning:
                    return FakeTurn(f"{hi}। क्या यह सही है?" if hindi else f"{en}. Is that right?")
        if meaning == "The child does not have a cough":
            return FakeTurn("बच्चे को खाँसी नहीं है। क्या यह सही है?" if hindi else f"{meaning}. Is that right?")
        if meaning.startswith("The child has had a cough for "):
            days = int(meaning.split("for ", 1)[1].split()[0])
            return FakeTurn(
                f"बच्चे को {days} दिन से खाँसी है। क्या यह सही है?" if hindi else f"{meaning}. Is that right?"
            )
    last = (messages or [None])[-1]
    if last is not None and last.role == "user" and (last.text or "").startswith("(Time is up"):
        return FakeTurn(
            "धन्यवाद। अब नर्स बच्चे की जाँच करेंगी।" if hindi else "Thank you. The nurse will now examine the child."
        )
    return FakeTurn("धन्यवाद। कृपया और बताइए?" if hindi else "Thank you. Please tell me more?")


class FakeChatClient:
    """Replays ``script`` turn by turn (then a default, see ``_default_turn``), streaming text word by word."""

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
        turn = self._script.pop(0) if self._script else _default_turn(system, messages)
        words = turn.text.split(" ") if turn.text else []
        for i, w in enumerate(words):
            yield TextDelta(w if i == 0 else " " + w)
        yield from turn.tool_calls
        yield Done("tool_use" if turn.tool_calls else "end_turn", 10, len(words))
