"""ChatModelAdapter: the talking agent's chat model writes the slip through the ModelClient interface."""

import json

import pytest
from agent_helpers import make_findings, make_visit

from datagen.prompts.inference import build_slip_messages
from rules import Findings
from saans.agents.assessment import run_assessment, run_rules
from saans.chat import ChatError
from saans.chat.adapter import ChatModelAdapter
from saans.chat.fake import FakeChatClient, FakeTurn
from saans.llm.fake import FakeModelClient
from saans.models.enums import RiskClass


def slip_json(child):
    visit = make_visit(make_findings(signs=("convulsions",)))
    rules, _ = run_rules(visit, child)
    msgs = build_slip_messages(Findings.from_dict(visit.findings.to_rules_input(9)), rules, [])
    return FakeModelClient().generate(msgs[0]["content"], msgs[1:], 100)


class Boom:
    provider, model_id = "fake", "boom"

    def stream(self, *a, **k):
        raise RuntimeError("network down")
        yield  # pragma: no cover


def test_generate_sends_messages_and_returns_text():
    chat = FakeChatClient([FakeTurn("hello there")], model_id="chat-1")
    ad = ChatModelAdapter(chat)
    out = ad.generate("sys", [{"role": "user", "content": "hi"}], max_tokens=50, temperature=0.0)
    assert out == "hello there" and ad.model_id == "chat-1"
    call = chat.calls[0]
    assert call["system"] == "sys" and call["messages"][0].role == "user" and call["messages"][0].text == "hi"


def test_failures_become_chat_errors():
    with pytest.raises(ChatError):
        ChatModelAdapter(Boom()).generate("s", [{"role": "user", "content": "x"}], 10)
    with pytest.raises(ChatError):
        ChatModelAdapter(FakeChatClient([FakeTurn("")])).generate("s", [{"role": "user", "content": "x"}], 10)


def test_assessment_uses_the_chat_slip(child):
    raw = slip_json(child)
    chat = FakeChatClient([FakeTurn(raw)], model_id="didi-model")
    visit = make_visit(make_findings(signs=("convulsions",)))
    r = run_assessment(visit, child, ChatModelAdapter(chat))
    a = r.assessment
    assert not a.fallback_used and r.rules.risk_class == RiskClass.REFER_NOW
    assert a.model_id == a.writer_model_id == "didi-model"
    assert a.nurse_explanation == json.loads(raw)["nurse_explanation"]


def test_chat_failure_falls_back_to_the_template(child):
    visit = make_visit(make_findings(signs=("convulsions",)))
    r = run_assessment(visit, child, ChatModelAdapter(Boom()))
    assert r.assessment.fallback_used and r.rules.risk_class == RiskClass.REFER_NOW
    assert "Refer now" in r.assessment.nurse_explanation
    assert any("model_error" in w for w in r.warnings)


def test_chat_junk_falls_back_to_the_template(child):
    visit = make_visit(make_findings(signs=("convulsions",)))
    r = run_assessment(visit, child, ChatModelAdapter(FakeChatClient([FakeTurn("Sorry, I cannot help")])))
    assert r.assessment.fallback_used
