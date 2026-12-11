import json
import subprocess
from pathlib import Path

import pytest

from signalprospect import codex
from signalprospect.research import ResearchError, research


@pytest.fixture
def finding():
    return {
        "hard_requirements": [],
        "requires_active_event": False,
        "preferences": [],
        "next_action": "stop",
        "decision_impact": "none",
        "decision_gap": "",
        "reason": "The lead meets the requirements.",
        "candidates": [{
            "name": "Jane Doe",
            "company": "Example Co",
            "role": "CFO",
            "profile_url": "https://example.com/team/jane-doe",
            "company_url": "https://example.com/",
            "status": "qualified",
            "fit": "Relevant finance lead.",
            "next_step": "Review the sourced role.",
            "unknowns": "",
            "evidence": [{
                "claim": "Example Co names Jane Doe as CFO.",
                "url": "https://example.com/team/jane-doe",
                "kind": "role",
                "date": "",
            }],
            "why_now": "The purchase might be imminent.",
        }],
    }


@pytest.fixture
def cli(monkeypatch, finding):
    calls = []
    actions = ["search", "open_page"]

    def run(command, *, cwd, input, **kwargs):
        assert command[1:3] == ["--search", "exec"]
        schema_path = Path(cwd) / command[command.index("--output-schema") + 1]
        assert json.loads(schema_path.read_text(encoding="utf-8"))["additionalProperties"] is False
        output_path = Path(cwd) / command[command.index("--output-last-message") + 1]
        output_path.write_text(json.dumps(finding), encoding="utf-8")
        events = [
            {"type": "item.completed", "item": {"type": "web_search", "action": {"type": action}}}
            for action in actions
        ]
        calls.append((command, input))
        return subprocess.CompletedProcess(command, 0, "\n".join(map(json.dumps, events)), "")

    monkeypatch.setattr(codex.shutil, "which", lambda name: name)
    monkeypatch.setattr(codex.subprocess, "run", run)
    monkeypatch.delenv("SIGNALPROSPECT_MODEL", raising=False)
    return calls, actions


@pytest.mark.parametrize(("profile_path", "role_path", "expected_profile"), [
    ("/press-kit", "/press-kit", ""),
    ("/team/jane-doe", "/press-kit", ""),
    ("/team/jane-doe", "/team/jane-doe", "https://example.com/team/jane-doe"),
])
def test_stable_fit_uses_person_specific_sourced_profiles(
    cli, finding, profile_path, role_path, expected_profile
):
    candidate = finding["candidates"][0]
    candidate["profile_url"] = "https://example.com" + profile_path
    candidate["evidence"][0]["url"] = "https://example.com" + role_path

    output = research("Finance automation", "Finance executives", limit=1)
    assert output["candidates"][0]["profile_url"] == expected_profile
    assert output["candidates"][0]["evidence"] == candidate["evidence"]
    assert output["candidates"][0]["why_now"] == ""
    assert output["next_action"] == "stop"
    assert output["metrics"]["web_searches"] == 1
    assert output["metrics"]["model"] == "gpt-6.2-sol"


def test_model_override(monkeypatch, cli):
    calls, _ = cli
    monkeypatch.setenv("SIGNALPROSPECT_MODEL", "gpt-5.4")
    output = research("Finance automation", "Finance executives")
    command, _ = calls[0]
    assert command[command.index("--model") + 1] == "gpt-5.4"
    assert output["metrics"]["model"] == "gpt-5.4"


def test_completed_page_open_alone_is_not_a_search(cli):
    _, actions = cli
    actions[:] = ["open_page"]
    with pytest.raises(ResearchError, match="without a completed web search"):
        research("Finance automation", "Finance executives")


@pytest.mark.parametrize(("impact", "gap", "expected_action"), [
    ("none", "Tailor a sample for Jane Doe", "stop"),
    ("contact", "", "stop"),
    ("contact", "Does Example Co name another controller responsible for systems?", "follow_up"),
])
def test_follow_up_requires_a_specific_decision_gap(cli, finding, impact, gap, expected_action):
    finding.update(next_action="follow_up", decision_impact=impact, decision_gap=gap)
    output = research("Finance automation", "Finance executives")
    assert output["next_action"] == expected_action
    if expected_action == "stop":
        assert output["decision_impact"] == "none"
        assert output["decision_gap"] == ""


def test_event_route_preserves_role_fit_and_searches_the_market(cli, finding):
    calls, _ = cli
    finding.update(
        requires_active_event=True, next_action="event", decision_impact="eligibility",
        decision_gap="Which regional banks have announced an open finance modernization project?",
    )
    output = research("Finance automation", "Regional banks with an active project")
    lead = output["candidates"][0]
    assert output["next_action"] == "event"
    assert lead["status"] == "review"
    assert lead["evidence"] == finding["candidates"][0]["evidence"]
    assert "active opportunity still needs verification" in lead["fit"]
    assert lead["why_now"] == ""
    assert "No source establishes the required event." in lead["unknowns"]

    finding.update(requires_active_event=False, next_action="stop")
    finding["candidates"][0].update(name="John Doe", company="New Co", profile_url="")
    finding["candidates"][0]["evidence"] = [
        {
            "claim": "New Co announced an open finance modernization project.",
            "url": "https://new.example.com/news/finance-modernization",
            "kind": "event",
            "date": "2026-11-01",
        },
        {
            "claim": "New Co names John Doe as CFO.",
            "url": "https://new.example.com/team/john-doe",
            "kind": "role",
            "date": "",
        },
    ]
    refined = research("Finance automation", "Regional banks with an active project", history=output)
    assert refined["requires_active_event"] is True
    assert refined["candidates"][0]["status"] == "qualified"
    assert refined["candidates"][0]["company"] == "New Co"
    assert "search the target market independently of the baseline names" in calls[-1][1]
    assert output["decision_gap"] in calls[-1][1]


@pytest.mark.parametrize(("evidence", "error"), [
    ([], "without a company, fit, next step, or evidence"),
    ([{"claim": "", "url": "https://example.com/", "kind": "role", "date": ""}], "without a claim"),
    ([{"claim": "Example Co names Jane Doe as CFO.", "url": "https://user:secret@example.com/",
       "kind": "role", "date": ""}], "valid structured research result"),
])
def test_research_rejects_incomplete_or_credentialed_evidence(cli, finding, evidence, error):
    finding["candidates"][0]["evidence"] = evidence
    with pytest.raises(ResearchError, match=error) as captured:
        research("Finance automation", "Finance executives")
    assert "secret" not in str(captured.value)


def test_missing_cli_has_a_direct_error(monkeypatch):
    monkeypatch.setattr(codex.shutil, "which", lambda name: None)
    with pytest.raises(ResearchError, match="was not found on PATH"):
        research("Finance automation", "Finance executives")
