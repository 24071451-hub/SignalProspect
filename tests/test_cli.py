import argparse
import csv
import io
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from signalprospect import cli, report


def test_clarification_and_resume_do_not_repeat_the_baseline(monkeypatch):
    run = SimpleNamespace(pk=3, product="lighting", target="hotels", limit=2, refinement=None,
                          baseline={"next_action": "clarify", "reason": "Design or maintenance?"})
    result = {"next_action": "stop", "reason": "Evidence is sufficient.", "candidates": []}
    research = Mock(return_value=result)
    save = Mock(return_value=run)
    monkeypatch.setattr(cli, "research", research)
    monkeypatch.setattr(cli.store, "save_stage", save)
    args = argparse.Namespace(timeout=45, answer=None)
    assert cli.progress_run(run, args) is run
    research.assert_not_called()
    args.answer = "Design."
    cli.progress_run(run, args)
    assert research.call_args.kwargs["history"]["clarification"] == "Design."
    assert "clarification" not in run.baseline
    save.assert_called_once_with(3, "refinement", result)
    run.refinement = result
    cli.progress_run(run, args)
    assert research.call_count == 1


def test_show_and_export_respect_the_shortlist_limit_and_preserve_source_links(monkeypatch):
    run = SimpleNamespace(pk=3, product="scanners", target="librarians", limit=1, refinement=None,
                          baseline={"next_action": "stop", "reason": "The role is confirmed."})
    evidence = [{"kind": "role", "claim": "Runs imaging.", "date": "", "url": "https://example.org/team"}]
    rows = [{"name": name, "company": "Library", "status": status, "evidence": evidence,
             "fit": "=unknown", "baseline_rank": None, "rank": index, "change_status": "baseline"}
            for index, (name, status) in enumerate([("Muñoz", "qualified"), ("Ford", "qualified"),
                                                    ("", "review")], 1)]
    monkeypatch.setattr(report, "compare", lambda *_: rows)
    view = report.inspect_run(run)
    assert view["qualified_count"] == 2 and view["review_count"] == 1
    assert report.inspect_run(run, include_all=True)["candidates"] == rows
    out = io.StringIO()
    report.write_csv(view, out)
    exported, = csv.DictReader(io.StringIO(out.getvalue()))
    assert exported["name"] == "Muñoz" and exported["fit"] == "'=unknown"
    assert json.loads(exported["evidence"]) == evidence


def test_first_start_creates_a_local_database_and_handles_an_unknown_run(tmp_path):
    database = tmp_path / "new.sqlite3"
    completed = subprocess.run(
        [sys.executable, "-m", "signalprospect", "show", "999", "--db", str(database)],
        capture_output=True, text=True, check=False,
    )
    assert database.is_file()
    assert completed.returncode == 1
    assert "Run 999 was not found" in completed.stderr
