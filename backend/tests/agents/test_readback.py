"""Read-backs are phrased by the chat model; ``check_readback`` decides whether one may be spoken."""

import pytest

from saans.agents.questions import ASKABLE_FACTS
from saans.agents.readback import _STATEMENTS, check_readback, readback_meaning
from saans.models.events import SuggestionEvent


def suggestion(label, value):
    return SuggestionEvent(visit_id="visit1", label=label, value=value, quote="unrelated quote?")


def as_question(statement, language):
    return f"{statement}। क्या यह सही है?" if language == "hi" else f"{statement}. Is that right?"


@pytest.mark.parametrize("language", ["hi", "en"])
@pytest.mark.parametrize("label", [label for label in ASKABLE_FACTS if label != "cough_days"])
def test_plain_statement_of_each_fact_passes_and_its_opposite_fails(label, language):
    present, absent = _STATEMENTS[label]
    i = 0 if language == "hi" else 1
    for value, right, wrong in ((True, present[i], absent[i]), (False, absent[i], present[i])):
        s = suggestion(label, value)
        assert check_readback(as_question(right, language), s, language) == [], (label, value, right)
        assert check_readback(as_question(wrong, language), s, language), (label, value, wrong)


@pytest.mark.parametrize(
    "text,label,value,language",
    [
        ("आपने बताया कि बच्चे को झटके आए थे। क्या यह सही है?", "danger_signs.convulsions", True, "hi"),
        ("So he had fits last night, is that right?", "danger_signs.convulsions", True, "en"),
        ("You said her lips have not turned blue. Is that right?", "red_flags.cyanosis", False, "en"),
        ("So he has had a cough for 4 days, is that right?", "cough_days", 4, "en"),
        ("बच्चे को 3 दिन से खाँसी है। क्या यह सही है?", "cough_days", 3, "hi"),
        ("बच्चे को खाँसी नहीं है, है ना?", "cough_days", 0, "hi"),
        (
            "आपने बताया कि बच्चा कुछ भी खा-पी नहीं पा रहा है। क्या यह सही है?",
            "danger_signs.cannot_drink_or_feed",
            True,
            "hi",
        ),
    ],
)
def test_natural_model_phrasings_pass(text, label, value, language):
    assert check_readback(text, suggestion(label, value), language) == []


@pytest.mark.parametrize(
    "text,label,value,problem",
    [
        ("So he has had a cough for four days, is that right?", "cough_days", 4, "digits"),
        ("So he has had a cough for 5 days, is that right?", "cough_days", 4, "exactly: 4"),
        ("So there is no cough for 2 days, right?", "cough_days", 0, "no cough"),
        (
            "The baby is moving less and had fits. Is that right?",
            "infant_signs.reduced_movement",
            True,
            "only",
        ),
        ("He had fits.", "danger_signs.convulsions", True, "question"),
        ("Did he have fits? Is that right?", "danger_signs.convulsions", True, "question"),
        ("Is he drinking well?", "danger_signs.convulsions", True, "clearly say"),
        ("You said he did not have fits, is that right?", "danger_signs.convulsions", True, "no 'not'"),
        ("You said he had fits, is that right?", "danger_signs.convulsions", False, "NOT so"),
    ],
)
def test_wrong_read_backs_are_rejected_with_a_reason(text, label, value, problem):
    problems = check_readback(text, suggestion(label, value), "en")
    assert any(problem in p for p in problems), problems


@pytest.mark.parametrize(
    "label,value",
    [
        ("cough_days", True),
        ("cough_days", -1),
        ("cough_days", "3"),
        ("danger_signs.convulsions", "false"),
        ("danger_signs.convulsions", 1),
        ("unrecognized", True),
    ],
)
def test_meaning_never_coerces_invalid_suggestions(label, value):
    with pytest.raises(ValueError):
        readback_meaning(suggestion(label, value))
