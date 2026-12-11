"""SignalProspect's public-web CLI. Only the research stages invoke Codex."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import store
from .list_cli import add_list_commands, run_list_command
from .report import inspect_run, print_shortlist, write_csv
from .research import ResearchError, research


def positive(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def arguments(argv):
    parser = argparse.ArgumentParser(prog="signalprospect", description=__doc__)
    parsers = parser.add_subparsers(dest="command", required=True)
    find = parsers.add_parser("find", help="Find people using your product and target customer.")
    find.add_argument("--product", required=True, help="What do you sell?")
    find.add_argument("--target", required=True, help="Who would you like to reach?")
    find.add_argument("--limit", type=positive, default=5, help="Target number of qualified people (default 5).")
    find.add_argument("--profile-only", action="store_true", help="Save the baseline and stop before follow-up.")
    refine = parsers.add_parser("refine", help="Resume a run or act on its recorded research question.")
    refine.add_argument("--answer", help="Answer a clarification requested by this run.")
    show = parsers.add_parser("show", help="Inspect a saved shortlist, sources and open questions.")
    show.add_argument("--json", action="store_true", help="Print machine-readable run and shortlist details.")
    export = parsers.add_parser("export", help="Write the qualified shortlist as UTF-8 CSV.")
    export.add_argument("--output", type=Path, help="Save directly to a CSV file (otherwise stdout).")
    for command in (show, export):
        command.add_argument("--baseline", action="store_true", help="Read the frozen profile-only result.")
        command.add_argument("--all", action="store_true", help="Include all people and company-only leads.")
    for command in (show, export, refine):
        command.add_argument("run_id", type=positive)
    for command in (find, refine):
        command.add_argument("--timeout", type=positive, default=300, help="Seconds allowed per Codex call.")
    admin = parsers.add_parser("admin", help="Inspect research runs in the local Django Admin.")
    add_list_commands(parsers)
    admin.add_argument("--create-user", action="store_true", help="Create a local admin account and exit.")
    for command in (find, refine, show, export, admin):
        command.add_argument("--db", type=Path, default=os.environ.get("SIGNALPROSPECT_DB"),
                             help="SQLite file (default ~/.signalprospect/research.sqlite3).")
    args = parser.parse_args(argv)
    if args.command == "find" and (not args.product.strip() or not args.target.strip()):
        parser.error("product and target must contain text")
    return args


def progress_run(run, args):
    if not run.baseline:
        print(f"Researching profiles for run {run.pk}...", file=sys.stderr, flush=True)
        result = research(run.product, run.target, limit=run.limit, timeout=args.timeout)
        run = store.save_stage(run.pk, "baseline", result)
    baseline = run.baseline
    if run.refinement or getattr(args, "profile_only", False) or baseline["next_action"] == "stop":
        return run
    answer = getattr(args, "answer", None)
    if baseline["next_action"] == "clarify" and not (answer and answer.strip()):
        print(f'Use signalprospect refine {run.pk} --answer "..." to answer the research question.',
              file=sys.stderr)
        return run
    print(f"Researching the follow-up for run {run.pk}...", file=sys.stderr, flush=True)
    history = dict(baseline)
    if answer:
        history["clarification"] = answer.strip()
    result = research(run.product, run.target, history=history, limit=run.limit, timeout=args.timeout)
    if result["next_action"] == "clarify":
        raise ResearchError(f'{result["reason"]} Supply the details with refine {run.pk} --answer "...".')
    if answer:
        result["clarification"] = answer.strip()
    return store.save_stage(run.pk, "refinement", result)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    args = arguments(argv)
    from django.core.exceptions import ObjectDoesNotExist
    from django.db import DatabaseError

    run = None
    try:
        store.initialize_store(args.db or Path.home() / ".signalprospect" / "research.sqlite3")
        if args.command == "list":
            return run_list_command(args)
        if args.command == "admin":
            from django.core.management import call_command

            if args.create_user:
                call_command("createsuperuser")
            else:
                print("Local workspace: http://127.0.0.1:8000/admin/", flush=True)
                call_command("runserver", "127.0.0.1:8000", use_reloader=False, insecure_serving=True)
            return 0
        run = (store.create_run(args.product.strip(), args.target.strip(), args.limit)
               if args.command == "find" else store.load_run(args.run_id))
        if args.command in {"find", "refine"}:
            run = progress_run(run, args)
        view = inspect_run(run, baseline=getattr(args, "baseline", False),
                           include_all=getattr(args, "all", False))
        if args.command == "export":
            if args.output:
                with args.output.open("w", encoding="utf-8", newline="") as stream:
                    write_csv(view, stream)
            else:
                write_csv(view, sys.stdout)
        elif getattr(args, "json", False):
            print(json.dumps(view, indent=2, ensure_ascii=False))
        else:
            print_shortlist(view)
        return 0
    except ObjectDoesNotExist:
        label = f"List {args.list_id}" if args.command == "list" else f"Run {args.run_id}"
        print(f"{label} was not found in this database.", file=sys.stderr)
    except (ResearchError, ValueError, DatabaseError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        if run and args.command in {"find", "refine"}:
            db_option = f' --db "{args.db}"' if args.db else ""
            print(f"Resume this run with: signalprospect refine {run.pk}{db_option}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
