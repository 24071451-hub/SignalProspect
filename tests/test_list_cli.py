import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from signalprospect.list_cli import next_weekly


def test_weekly_slot_follows_local_wall_clock():
    assert next_weekly(datetime(2026, 12, 7, 1, tzinfo=UTC), "Asia/Kuala_Lumpur", 0, 9) == datetime(
        2026, 12, 14, 1, tzinfo=UTC)
    assert next_weekly(datetime(2026, 3, 2, 14, tzinfo=UTC), "America/New_York", 0, 9) == datetime(
        2026, 3, 9, 13, tzinfo=UTC)


def test_two_week_demo_via_installed_commands(tmp_path):
    database = tmp_path / "demo.sqlite3"
    fixtures = Path(__file__).resolve().parents[1] / "examples" / "malaysia-lighting"

    def run(*args, code=0):
        result = subprocess.run([sys.executable, "-m", "signalprospect", "list", *map(str, args),
                                 "--db", str(database)], capture_output=True, encoding="utf8")
        assert result.returncode == code, result.stderr
        return json.loads(result.stdout) if result.stdout.strip() else None

    list_id = run("create", "--name", "Hotel lighting", "--product", "Lighting", "--target", "Specifiers",
                  "--simulation", "--at", "2026-11-29T01:00:00Z")["id"]
    run("update", list_id, "--at", "2026-11-30T01:00:00Z", "--observations", fixtures / "week-1.json")
    run("update", list_id, "--at", "2026-12-07T01:00:00Z", "--observations", tmp_path / "missing.json", code=1)
    failed = run("show", list_id, "--json")
    assert failed["updates"][0]["status"] == "failed" and failed["last_success"].startswith("2026-11-30")
    args = ("update", list_id, "--at", "2026-12-07T01:00:00Z", "--observations", fixtures / "week-2.json")
    assert run(*args)["status"] == "succeeded"
    assert run(*args)["status"] == "not_due"
    assert run("tick") is None
    saved = run("show", list_id, "--json")
    assert len(saved["updates"]) == 2
    summary = saved["updates"][0]["summary"]
    assert [c["name"] for c in summary["new_contacts"]] == ["Farid Lim"]
    assert [c["name"] for c in summary["review_contacts"]] == ["Maya Teoh"]
    assert [(p["previous_stage"], p["stage"]) for p in summary["project_progress"]] == [("announced", "tender_open")]
    ids = {r["member_id"] for p in saved["projects"] for r in p["participants"] if r["name"] == "Nur Aina Rahman"}
    assert len(ids) == 1 and len(saved["projects"]) == 2 and len(saved["contacts"]) == 3


def test_due_tick_runs_live_fetch_once_and_catches_up_after_sleep(tmp_path):
    # Django configures one database per process. Test the scheduler entry point in isolation.
    program = """
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
import sys
from signalprospect import cli, store
store.initialize_store(sys.argv[1])
from signalprospect.models import ProspectList
now = datetime.now(UTC)
due = now - timedelta(weeks=3)
row = ProspectList.objects.create(name='Due list', product='Lighting', target='Hotels', next_due=due)
ProspectList.objects.create(name='Simulation', product='Lighting', target='Hotels', next_due=due, simulation=True)
with patch('signalprospect.list_research.research_list', return_value={'contacts': [], 'projects': []}) as fetch:
    assert cli.main(['list', 'tick', '--db', sys.argv[1]]) == 0
    assert cli.main(['list', 'tick', '--db', sys.argv[1]]) == 0
    fetch.assert_called_once()
    assert fetch.call_args.args[:2] == ('Lighting', 'Hotels')
    assert fetch.call_args.kwargs['since'] < due
    assert str(fetch.call_args.kwargs['as_of'].tzinfo) == 'Asia/Kuala_Lumpur'
row.refresh_from_db()
assert row.updates.count() == 1 and row.next_due > now and row.last_success >= now
assert not ProspectList.objects.get(simulation=True).updates.exists()
"""
    result = subprocess.run([sys.executable, "-c", program, str(tmp_path / "live.sqlite3")],
                            capture_output=True, encoding="utf8")
    assert result.returncode == 0, result.stderr
