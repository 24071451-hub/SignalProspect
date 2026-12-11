"""Render a single saved snapshot into a shortlist, review view, or CSV."""
import csv
import json

from .shortlist import compare


def inspect_run(run, *, baseline=False, include_all=False):
    report = run.baseline if baseline else run.refinement or run.baseline
    people = compare(run.baseline, None if baseline else run.refinement)
    qualified = [row for row in people if row["name"] and row["status"] == "qualified"]
    refined = bool(run.refinement) and not baseline
    displayed = qualified[:run.limit]
    changes = []
    if refined:
        for row in people:
            old, new = row["baseline_rank"], row["rank"]
            if row["change_status"] == "new" or (old is not None and new != old):
                changes.append({"name": row["name"] or row["company"], "baseline_rank": old, "rank": new})
    if refined:
        stop_reason = "Completed the single follow-up allowed per run."
    elif not report:
        stop_reason = "Resume this run to start the baseline."
    elif report["next_action"] == "stop":
        stop_reason = "The profile evidence is sufficient or the useful public search has been exhausted."
    elif report["next_action"] == "clarify":
        stop_reason = "A targeting question needs an answer."
    else:
        stop_reason = "The baseline is saved and a research question is available for refinement."
    return {
        "run_id": run.pk, "product": run.product, "target": run.target, "limit": run.limit,
        "stage": "refinement" if run.refinement and not baseline else "baseline" if report else "pending",
        "qualified_count": len(qualified),
        "review_count": sum(row["status"] == "review" for row in people),
        "hard_requirements": (report or {}).get("hard_requirements", []),
        "preferences": (report or {}).get("preferences", []),
        "decision": report["next_action"] if report else "pending",
        "reason": report["reason"] if report else "No research stage has been saved yet.",
        "stop_reason": stop_reason, "rank_changes": changes,
        "metrics": {name: stage["metrics"] for name, stage in (
            ("baseline", run.baseline), ("refinement", None if baseline else run.refinement)
        ) if stage and "metrics" in stage},
        "candidates": people if include_all else displayed,
    }


def print_shortlist(view):
    print(f"Run {view['run_id']} | {view['stage']} | {view['qualified_count']} qualified"
          f" | target {view['limit']} | {view['review_count']} for review")
    print(view["stop_reason"])
    print(f"Research note ({view['decision']}): {view['reason']}")
    if view["stage"] == "refinement":
        count = sum(item["baseline_rank"] is not None for item in view["rank_changes"])
        added = sum(item["baseline_rank"] is None for item in view["rank_changes"])
        print(f"Recorded changes: {added} added, {count} moved in the saved ranking.")
    for row in view["candidates"]:
        label = f"{row['name']} — {row['role']}, {row['company']}" if row["name"] else row["company"]
        print(f"\n{row['rank'] or '•'}. {label} [{row['status']}, {row['change_status']}]")
        print(f"  Fit: {row['fit']}")
        if row["why_now"]:
            print(f"  Timing: {row['why_now']}")
        if row["unknowns"]:
            print(f"  Unknown: {row['unknowns']}")
        print(f"  Next: {row['next_step']}")
        for item in row["evidence"]:
            label = " ".join(filter(None, (item["kind"], item["date"])))
            print(f"  {label}: {item['claim']} — {item['url']}")
    if view["review_count"]:
        print(f"\nFor review: signalprospect show {view['run_id']} --all")


def write_csv(view, stream):
    fields = ["rank", "name", "role", "company", "profile_url", "company_url", "status", "fit", "why_now",
              "next_step", "unknowns", "baseline_rank", "change_status", "evidence"]
    writer = csv.DictWriter(stream, fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in view["candidates"]:
        values = {**row, "evidence": json.dumps(row["evidence"], ensure_ascii=False)}
        # Public source text is untrusted when the CSV is opened in a spreadsheet.
        for field, value in values.items():
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                values[field] = "'" + value
        writer.writerow(values)
