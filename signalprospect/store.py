"""Persist research runs and their immutable checkpoints."""
from __future__ import annotations

import os
from pathlib import Path

from .shortlist import compare, prepare


def initialize_store(db_path: str | Path) -> None:
    import django
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    path = Path(db_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not settings.configured:
        os.environ["SIGNALPROSPECT_DB"] = str(path)
        os.environ["DJANGO_SETTINGS_MODULE"] = "signalprospect.settings"
    django.setup()
    if Path(connection.settings_dict["NAME"]).resolve() != path:
        raise RuntimeError("Django is already configured for a different database")
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        call_command("migrate", interactive=False, verbosity=0)


def create_run(product: str, target: str, limit: int):
    from .models import ResearchRun

    return ResearchRun.objects.create(product=product, target=target, limit=limit)


def load_run(run_id: int):
    from .models import ResearchRun

    return ResearchRun.objects.get(pk=run_id)


def save_stage(run_id: int, stage: str, result: dict):
    from django.db import transaction

    if stage not in {"baseline", "refinement"}:
        raise ValueError(f"Unknown research stage {stage!r}")
    prepared = prepare(result)
    with transaction.atomic():
        run = load_run(run_id)
        if stage == "refinement" and run.baseline is None:
            raise ValueError("Save the baseline before refinement")
        previous = getattr(run, stage)
        if previous is not None:
            if previous != prepared:
                raise ValueError(f"The {stage} checkpoint for run {run_id} is already saved")
            return run
        setattr(run, stage, prepared)
        run.save(update_fields=[stage])
    return run


def rows(run_id: int, *, baseline: bool = False) -> list[dict]:
    run = load_run(run_id)
    return compare(run.baseline, None if baseline else run.refinement)
