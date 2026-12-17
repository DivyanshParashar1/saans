"""The two agents' public interface. The API calls only these two functions.

Intake agent: gathers information only (asks questions, proposes chips). Decides nothing.
Assessment agent: runs the rules engine (which decides the class), then MedGemma explains, writes the slip
and care steps, and may only add escalations on top. It never lowers a rules result.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from saans.models.events import SuggestionEvent, TurnEvent
from saans.models.people import Caregiver, Child
from saans.models.visit import Assessment, Outputs, RulesSnapshot, Visit


@dataclass
class IntakeResult:
    """One intake turn. The API stores the events and the updated ``visit.intake``."""

    events: list[
        TurnEvent | SuggestionEvent
    ]  # caregiver turn (if any), suggestions, the agent's next question
    question_hi: str | None  # next question for Saans Didi to speak; None when intake is done
    target_fact: str | None  # which protocol fact the question asks about, e.g. "danger_signs.convulsions"
    done: bool


@dataclass
class AssessmentResult:
    rules: RulesSnapshot
    assessment: Assessment
    outputs: Outputs | None = None  # Polly audio + family page in S3, when configured
    warnings: list[str] = field(default_factory=list)


# Signatures (implemented in saans/agents/intake.py and saans/agents/assessment.py):
#
# def run_intake_turn(visit: Visit, child: Child, caregiver: Caregiver, history: list,
#                     caregiver_text: str | None, model: ModelClient) -> IntakeResult
#     caregiver_text=None starts the conversation (greeting + first question).
#
# def run_assessment(visit: Visit, child: Child, model: ModelClient, *, guardrail=None,
#                    speech=None) -> AssessmentResult
#     Raises ValueError if required findings are missing. Falls back to template text if the model
#     fails or its output breaks a safety check (assessment.fallback_used = True).

__all__ = ["AssessmentResult", "IntakeResult", "Visit", "Child", "Caregiver"]
