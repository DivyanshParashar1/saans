import json

import pytest

from eval.talk_replay import _score, main, replay


def test_scripted_talk_regressions(tmp_path, capsys):
    report = tmp_path / "reports" / "talk.json"
    status = main(["--out", str(report)])
    output = capsys.readouterr().out
    assert status == 0, output
    rows = json.loads(report.read_text())
    assert len(rows) >= 17
    assert all(not row["issues"] for row in rows)
    assert "False confirmations: 0" in output
    assert "Missed confirmations: 0/" in output
    assert "Grounded suggestions:" in output
    assert all("transcript" not in row and "answer" not in row for row in rows)


@pytest.mark.parametrize(
    "expected, stored, issue",
    [
        ("PENDING", {"danger_signs.convulsions": False}, "false confirmation"),
        ("CONFIRMED", {}, "missed confirmation"),
    ],
)
def test_scoring_checks_actual_persistence_even_for_false_values(expected, stored, issue):
    note = {"fact": "danger_signs.convulsions", "value": False, "quote": "no fits"}
    case = {"id": "negative", "proposal": note, "transcript": "no fits", "expect": expected}
    proposed = {"visit": {"findings": {}}, "understood": [dict(note, status="PENDING")]}
    final = {"understood": [dict(note, status=expected)]}
    result = _score(case, proposed, final, stored)
    assert result["groundedSuggestion"]
    assert result["issues"] == [issue]


@pytest.mark.parametrize("content", ["[]", "- id: a\n- id: a"])
def test_invalid_cases_cannot_pass(tmp_path, content):
    path = tmp_path / "cases.yaml"
    path.write_text(content)
    with pytest.raises(ValueError, match="unique IDs"):
        replay(path)
