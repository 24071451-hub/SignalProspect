"""Weekly prospect lists, manual updates, and the unattended scheduler entry point."""
import argparse
import json
import os
import sys
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
OVERLAP = timedelta(days=2)


def instant(value):
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use an ISO date and time including a UTC offset") from exc
    if stamp.tzinfo is None:
        raise argparse.ArgumentTypeError("include a UTC offset or Z")
    return stamp.astimezone(UTC)


def next_weekly(after, zone, weekday, hour):
    """Next wall-clock slot; a missing DST hour moves forward, a repeated hour runs once."""
    local = after.astimezone(ZoneInfo(zone))
    day = local.date() + timedelta(days=(weekday - local.weekday()) % 7)
    slot = datetime.combine(day, time(hour), tzinfo=local.tzinfo).astimezone(UTC)
    if slot <= after:
        slot = datetime.combine(day + timedelta(days=7), time(hour), tzinfo=local.tzinfo).astimezone(UTC)
    return slot


def add_list_commands(parsers):
    group = parsers.add_parser("list", help="Manage persistent prospect lists and their weekly updates.")
    commands = group.add_subparsers(dest="list_command", required=True)
    create = commands.add_parser("create", help="Create a list with a weekly schedule.")
    for field in ("name", "product", "target"):
        create.add_argument("--" + field, required=True)
    create.add_argument("--timezone", default="Asia/Kuala_Lumpur", help="IANA time zone.")
    create.add_argument("--weekday", choices=WEEKDAYS, default="mon")
    create.add_argument("--hour", type=int, choices=range(24), default=9, metavar="0-23")
    create.add_argument("--simulation", action="store_true", help="Use observation files and exclude from scheduling.")
    ls = commands.add_parser("ls", help="List saved schedules.")
    show = commands.add_parser("show", help="View members, tracked projects and update history.")
    show.add_argument("--json", action="store_true")
    update = commands.add_parser("update", help="Process the due slot for one list.")
    update.add_argument("--observations", type=Path, help="Extracted fixture JSON for a simulation.")
    tick = commands.add_parser("tick", help="Update all due live lists.")
    for command in (create, update):
        command.add_argument("--at", type=instant, help="Simulated clock time, including UTC offset.")
    for command in (show, update):
        command.add_argument("list_id", type=int)
    for command in (ls, show, create, update, tick):
        command.add_argument("--db", type=Path, default=os.environ.get("SIGNALPROSPECT_DB"), help="SQLite database path.")


def _print(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _schedule(row):
    return {"id": row.pk, "name": row.name, "simulation": row.simulation,
            "schedule": f"{WEEKDAYS[row.weekday].title()} {row.hour:02d}:00 {row.timezone}",
            "next_due": row.next_due.astimezone(ZoneInfo(row.timezone)).isoformat()}


def _update(row, as_of, observations=None):
    from . import list_store
    from .list_research import research_list, validate_payload

    if row.simulation != bool(observations):
        raise ValueError("Simulations require --observations; live lists accept only public-web research.")
    if row.next_due > as_of:
        return {"id": row.pk, "status": "not_due", "next_due": row.next_due}
    update, claimed = list_store.begin_update(row.pk, row.next_due)
    if not claimed:
        return {"id": row.pk, "status": update.status if update else "not_due"}
    try:
        if observations:
            payload = validate_payload(json.loads(observations.read_text(encoding="utf-8-sig")))
        else:
            since = (row.last_success or row.next_due - timedelta(weeks=1)) - OVERLAP
            local = ZoneInfo(row.timezone)
            payload = research_list(row.product, row.target, list_store.research_context(row),
                                    since=since.astimezone(local), as_of=as_of.astimezone(local))
        next_due = next_weekly(as_of, row.timezone, row.weekday, row.hour)
        update = list_store.finish_update(update, payload, next_due, as_of)
    except Exception as error:
        try:
            list_store.fail_update(update, str(error))
        except RuntimeError as claim_error:
            error.add_note(str(claim_error))
        raise
    return {"id": row.pk, "slot": update.scheduled_slot, "status": update.status, "summary": update.summary}


def print_list(row, view):
    print(f"{row.name} | {_schedule(row)['schedule']}")
    print(f"Next update: {_schedule(row)['next_due']}")
    for heading, status in (("Qualified contacts", "qualified"), ("For review", "review")):
        contacts = [item for item in view["contacts"] if item["status"] == status]
        print(f"\n{heading} ({len(contacts)})")
        for item in contacts:
            print(f"  {item['name'] or '(company only)'} | {item['company']} | {item['role']}")
            print(f"    {item['claim']}  {item['source_url']}")
    print(f"\nTracked projects ({len(view['projects'])})")
    for project in view["projects"]:
        print(f"  {project['name']} | {project['stage']} | {project['event_date']}")
    if view["updates"]:
        last = view["updates"][0]
        print(f"\nLatest update: {last['scheduled_slot']} | {last['status']}")
        if last['reason']:
            print(last['reason'])
        delta = last["summary"]
        for key in ("new_contacts", "new_projects", "project_progress", "new_relations", "review_contacts", "project_review"):
            records = delta.get(key, [])
            print(f"  {key.replace('_', ' ')}: {len(records)}")
            for item in records:
                if key == "project_progress":
                    print(f"    {item['name']}: {item['previous_stage']} -> {item['stage']}  {item['source_url']}")
                elif key == "new_relations":
                    print(f"    {item['name']} | {item['project']}")
                else:
                    print(f"    {item.get('name') or item.get('company')}")
        coverage = delta.get("coverage") or {}
        if coverage.get("discovery_limitations"):
            print(f"  Search coverage: {coverage['discovery_limitations']}")
        for check in coverage.get("rechecks", []):
            if check["status"] == "inconclusive":
                print(f"  Unresolved project #{check['id']}: {check['detail']}")


def run_list_command(args):
    from django.db import IntegrityError
    from .models import ProspectList
    from .list_store import list_view

    now = datetime.now(UTC)
    action = args.list_command
    if action == "create":
        if args.at and not args.simulation:
            raise ValueError("--at is available only for simulations")
        fields = {key: getattr(args, key).strip() for key in ("name", "product", "target")}
        if not all(fields.values()):
            raise ValueError("Name, product and target must contain text.")
        try:
            next_due = next_weekly(args.at or now, args.timezone, WEEKDAYS.index(args.weekday), args.hour)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown time zone: {args.timezone}") from exc
        try:
            row = ProspectList.objects.create(**fields, timezone=args.timezone, weekday=WEEKDAYS.index(args.weekday),
                                               hour=args.hour, simulation=args.simulation, next_due=next_due)
        except IntegrityError:
            if ProspectList.objects.filter(name=fields["name"]).exists():
                raise ValueError("A list with that name exists. Use 'list ls' to find its ID.") from None
            raise
        _print(_schedule(row))
    elif action == "ls":
        _print([_schedule(row) for row in ProspectList.objects.order_by("name")])
    elif action == "tick":
        failed = False
        for row in ProspectList.objects.filter(simulation=False, next_due__lte=now).order_by("next_due", "pk"):
            try:
                _print(_update(row, now))
            except Exception as error:
                print(f"List {row.pk} failed: {error}", file=sys.stderr)
                failed = True
        return int(failed)
    else:
        row = ProspectList.objects.get(pk=args.list_id)
        if action == "update":
            if args.at and not row.simulation:
                raise ValueError("--at is available only for simulations")
            _print(_update(row, args.at or now, args.observations))
        else:
            view = list_view(row)
            if args.json:
                _print(view)
            else:
                print_list(row, view)
    return 0
