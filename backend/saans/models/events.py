"""Append-only log per visit (``visit_events``): the intake conversation, chip decisions, agent runs.

Sort key ``{type}#{ULID}``: ULIDs sort by time, so one query per type returns events in order.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from saans.ids import new_id, utcnow
from saans.models.base import Model
from saans.models.enums import AgentName, EventType, Speaker, SuggestionStatus, VisitStatus


class _Event(Model):
    visit_id: str
    event_id: str = Field(default_factory=new_id)
    at: datetime = Field(default_factory=utcnow)
    schema_version: int = 1

    @property
    def sk(self) -> str:
        return f"{self.type}#{self.event_id}"


class TurnEvent(_Event):
    type: Literal[EventType.TURN] = EventType.TURN
    speaker: Speaker
    text_hi: str
    text_en: str | None = None
    target_fact: str | None = None  # which protocol fact the agent's question asks about
    readback_suggestion_id: str | None = None  # only server-rendered, single-fact readbacks
    stt_confidence: float | None = None
    audio_key: str | None = None


class SuggestionEvent(_Event):
    """A chip the intake agent proposed. The worker's tap is the extraction training label."""

    type: Literal[EventType.SUGGESTION] = EventType.SUGGESTION
    label: str  # e.g. "danger_signs.convulsions", "cough_days"
    value: Any
    quote: str  # words from the caregiver's answer that support it
    turn_ref: str | None = None
    status: SuggestionStatus = SuggestionStatus.SUGGESTED
    decided_by: str | None = None
    decided_at: datetime | None = None


class ToolCall(Model):
    name: str
    ms: int
    ok: bool


class AgentRunEvent(_Event):
    type: Literal[EventType.AGENT_RUN] = EventType.AGENT_RUN
    agent: AgentName
    tools: list[ToolCall] = Field(default_factory=list)
    model_id: str
    endpoint: str | None = None
    prompt_version: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int | None = None
    error: str | None = None


class GuardrailEvent(_Event):
    type: Literal[EventType.GUARDRAIL] = EventType.GUARDRAIL
    field: str
    action: str
    policies: list[str] = Field(default_factory=list)


class EditEvent(_Event):
    type: Literal[EventType.EDIT] = EventType.EDIT
    field: str
    from_value: Any = Field(default=None, alias="from")
    to_value: Any = Field(default=None, alias="to")
    by: str


class StatusEvent(_Event):
    type: Literal[EventType.STATUS] = EventType.STATUS
    from_status: VisitStatus | str | None = Field(default=None, alias="from")
    to_status: VisitStatus | str = Field(alias="to")
    by: str | None = None


VisitEvent = Annotated[
    TurnEvent | SuggestionEvent | AgentRunEvent | GuardrailEvent | EditEvent | StatusEvent,
    Field(discriminator="type"),
]
