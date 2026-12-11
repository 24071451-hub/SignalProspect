import json
from datetime import UTC, datetime

import pytest

from signalprospect import list_research
from signalprospect.codex import ResearchError


WINDOW = {
    "since": datetime(2026, 12, 1, tzinfo=UTC),
    "as_of": datetime(2026, 12, 8, tzinfo=UTC),
}
SOURCE = "https://example.com/project"
MONITORED = {"id": 1, "name": "Central Station", "location": "Hamilton", "company": "Example Co"}
EVENT = {
    **{key: value for key, value in MONITORED.items() if key != "id"},
    "stage": "awarded",
    "event_date": "2026-12-03",
    "source_url": SOURCE,
    "claim": "Example Co announced the contract award.",
    "participants": [],
}
OUTSIDE_EVENT = {**EVENT, "event_date": "2026-11-15"}
RECHECK_CONTACTS = [
    {
        "name": "Pat West", "company": "Example Co", "role": "Project manager",
        "profile_url": "", "company_url": "", "status": "qualified", "source_url": SOURCE,
        "claim": "The project owner identifies Pat West as the current project manager.",
    },
    {
        "name": "", "company": "Example Construction", "role": "",
        "profile_url": "", "company_url": "", "status": "review", "source_url": SOURCE,
        "claim": "The project owner identifies Example Construction as a subcontractor.",
    },
]


@pytest.mark.parametrize(("events", "status", "accepted"), [
    ([EVENT], "verified_update", [EVENT]),
    ([OUTSIDE_EVENT, EVENT], "verified_update", [EVENT]),
    ([OUTSIDE_EVENT], "inconclusive", []),
])
def test_independent_discovery_and_recheck_with_no_discovery_contacts(monkeypatch, events, status, accepted):
    calls = []

    def search(prompt, _schema, timeout):
        inputs = json.loads(prompt.split("Inputs (JSON):\n", 1)[1])
        calls.append((inputs, timeout))
        if "monitored_projects" in inputs:
            result = {"rechecks": [{
                "id": 1,
                "status": "verified_update",
                "detail": "The project owner announced the award.",
                "sources": [SOURCE],
                "events": events,
                "contacts": RECHECK_CONTACTS,
            }]}
        else:
            result = {"contacts": [], "projects": [OUTSIDE_EVENT], "limitations": "Public announcements only."}
        return json.dumps(result), {"web_searches": 1}

    monkeypatch.setattr(list_research, "search", search)
    result = list_research.research_list("Scheduling software", "Canadian rail", {"projects": [MONITORED]}, **WINDOW)
    assert calls[0][0] == {
        "product": "Scheduling software", "target": "Canadian rail", "since": "2026-12-01", "as_of": "2026-12-08",
    }
    assert calls[1][0]["monitored_projects"] == [MONITORED]
    assert 0 < calls[1][1] <= calls[0][1] <= 300
    assert result["contacts"] == RECHECK_CONTACTS
    assert result["projects"] == [{**event, "monitored_id": 1} for event in accepted]
    assert "outside the requested window" in result["coverage"]["discovery_limitations"]
    check = result["coverage"]["rechecks"][0]
    assert check["status"] == status
    assert ("outside the requested window" in check["detail"]) == (OUTSIDE_EVENT in events)


@pytest.mark.parametrize(("rechecks", "web_searches", "error"), [
    ([], 1, "exactly one outcome"),
    ([], 0, "without a completed web search"),
])
def test_missing_recheck_coverage_is_a_failure(monkeypatch, rechecks, web_searches, error):
    responses = iter([
        ({"contacts": [], "projects": [], "limitations": "Public announcements only."}, 1),
        ({"rechecks": rechecks}, web_searches),
    ])

    def search(*_args):
        payload, count = next(responses)
        return json.dumps(payload), {"web_searches": count}

    monkeypatch.setattr(list_research, "search", search)
    with pytest.raises(ResearchError, match=error):
        list_research.research_list("Scheduling software", "Canadian rail", {"projects": [MONITORED]}, **WINDOW)


@pytest.mark.parametrize("changes", [
    {"source_url": "https://user:secret@example.com/project"},
    {"stage": "construction"},
    {"event_date": "20261203"},
    {"participants": [{"name": "Pat West", "company": "Example Co", "role": "Project manager"}]},
])
def test_offline_validation_requires_supported_dated_project_facts(changes):
    with pytest.raises(ResearchError, match="Invalid list research payload") as error:
        list_research.validate_payload({"contacts": [], "projects": [{**EVENT, **changes}]})
    assert "secret" not in str(error.value)
