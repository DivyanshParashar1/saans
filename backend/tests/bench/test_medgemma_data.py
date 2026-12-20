import json
from unittest.mock import Mock

import pytest

from datagen.bedrock import LLMResponse
from datagen.sampler import sample_cases
from eval import medgemma_bedrock as job
from eval.medgemma_data import case_from, example, make_case, reference
from saans.agents.clinical import CLINICAL_SYSTEM


def sample(split="train"):
    c = next(c for c in sample_cases(20) if c.cls == "REFER_NOW")
    case = make_case(c)
    return example(case, reference(case), {"case_id": c.case_id, "split": split})


def test_matches_application():
    row = sample()
    messages = row["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant"]
    assert messages[0]["content"] == CLINICAL_SYSTEM
    case = case_from(row)
    assert case["rules"]["class"] == "REFER_NOW"
    assert set(case) == {"rules", "age_months", "findings", "history", "sex"}
    assert json.loads(messages[2]["content"]) == reference(case)


@pytest.mark.parametrize(
    "text",
    [
        "The child has been ill for 999 days. Refer now.",
        "Give 1 mg paracetamol. Refer now.",
        "This is a common cold. Wait at home for 1 day.",
        "This is an unsupported claim.",
        None,
        {},
    ],
)
def test_bad_candidates_rejected(text):
    assert job.candidate(sample(), text, job.NOVA, job.MISTRAL) is None


@pytest.mark.parametrize(
    "split,writer,judge", [("train", job.NOVA, job.MISTRAL), ("test_synthetic", job.MISTRAL, job.NOVA)]
)
@pytest.mark.parametrize("verdict", [True, False, "true"])
def test_independent_judge(split, writer, judge, verdict):
    row = sample(split)
    key = row["meta"]["case_id"]

    def reply(value):
        return LLMResponse(json.dumps({key: value}), 100, 40, 1.0)

    client = Mock()
    client.generate.side_effect = [reply(reference(case_from(row))["reasoning"]), reply(verdict)]
    run = job.Run(client, Mock(), 0, 1000)
    approved = run.batch([row])
    assert bool(approved) == (verdict is True)
    assert [call.args[0] for call in client.generate.call_args_list] == [writer, judge]
    assert run.used == 280


def test_wrong_account_stops_before_inference(monkeypatch):
    session = Mock()
    monkeypatch.setattr(job.boto3, "Session", session)
    session.return_value.client.return_value.get_caller_identity.return_value = {"Account": "000000000000"}
    with pytest.raises(SystemExit, match="Unexpected"):
        job.connect()
    session.assert_called_once_with(profile_name="hackathon-mfa", region_name="us-east-1")
    assert session.return_value.client.call_count == 1


def test_budget_checked_before_call():
    client = Mock()
    with pytest.raises(RuntimeError, match="budget"):
        job.Run(client, Mock(), 100, 100).batch([sample()])
    client.generate.assert_not_called()
