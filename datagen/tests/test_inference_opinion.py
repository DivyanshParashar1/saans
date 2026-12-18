import json

from datagen.prompts.inference import (
    INFERENCE_PROMPT_VERSION,
    OPINION_INSTRUCTION,
    SLIP_WITH_OPINION_PROMPT_VERSION,
    build_slip_messages,
    build_slip_messages_with_opinion,
)
from datagen.sampler import sample_cases
from rules import Findings, apply_history_caution, classify

OPINION = {
    "probable_condition": "Pneumonia",
    "reasoning": "Fast breathing with fever.",
    "precautions": ["Keep the child warm"],
}


def _inputs():
    c = sample_cases(5, seed=1)[0]
    f = Findings.from_dict(c.findings)
    return f, apply_history_caution(classify(f), c.history), c.history


def test_without_opinion_matches_old_builder():
    f, res, hist = _inputs()
    assert build_slip_messages_with_opinion(f, res, hist) == build_slip_messages(f, res, hist)
    assert build_slip_messages_with_opinion(f, res, hist, {}) == build_slip_messages(f, res, hist)


def test_opinion_is_added_with_the_instruction():
    f, res, hist = _inputs()
    msgs = build_slip_messages_with_opinion(f, res, hist, OPINION)
    user = msgs[1]["content"]
    assert "<clinical_opinion>" in user and OPINION_INSTRUCTION in user
    block = user.split("<clinical_opinion>\n")[1].split("\n</clinical_opinion>")[0]
    assert json.loads(block)["probable_condition"] == "Pneumonia"
    assert user.endswith("Return the JSON.")
    assert "<facts>" in user and msgs[0] == build_slip_messages(f, res, hist)[0]


def test_prompt_versions_differ():
    assert SLIP_WITH_OPINION_PROMPT_VERSION != INFERENCE_PROMPT_VERSION
