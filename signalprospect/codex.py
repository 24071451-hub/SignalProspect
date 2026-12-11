"""Run structured web research through the signed-in Codex CLI."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic


DEFAULT_MODEL = "gpt-6.2-sol"


class ResearchError(RuntimeError):
    """Research failed or returned an unusable result."""


def search(prompt: str, schema: dict, timeout: float) -> tuple[str, dict]:
    """Return the final structured response and metrics from the CLI event stream."""
    executable = shutil.which("codex.exe") or shutil.which("codex")
    if executable is None:
        raise ResearchError("Codex CLI was not found on PATH. Install it and sign in to run public research.")
    model = os.environ.get("SIGNALPROSPECT_MODEL", "").strip() or DEFAULT_MODEL
    started = monotonic()
    with TemporaryDirectory(prefix="signalprospect-") as directory:
        root = Path(directory)
        (root / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
        command = [
            executable, "--search", "exec", "--skip-git-repo-check", "--ephemeral",
            "--ignore-user-config", "--ignore-rules", "--sandbox", "read-only",
            "--model", model, "-c", "approval_policy=never", "-c", "project_doc_max_bytes=0",
            "--disable", "shell_tool", "--disable", "shell_snapshot", "--disable", "apps",
            "--disable", "plugins", "--disable", "remote_plugin", "--disable", "multi_agent",
            "--disable", "multi_agent_v2", "--enable", "skip_host_skill_discovery",
            "--json", "--output-schema", "schema.json", "--output-last-message", "result.json", "-",
        ]
        try:
            completed = subprocess.run(
                command, cwd=directory, input=prompt, capture_output=True,
                encoding="utf-8", errors="replace", timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ResearchError(f"Codex public research timed out after {timeout:g} seconds.") from exc
        except OSError as exc:
            raise ResearchError(f"Could not launch Codex CLI: {exc}") from exc

        try:
            events = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
        except json.JSONDecodeError as exc:
            raise ResearchError("Codex returned an invalid research event stream.") from exc
        if completed.returncode:
            errors = [event.get("message") for event in events if event.get("type") == "error"]
            detail = next((message for message in reversed(errors) if message), completed.stderr.strip())
            raise ResearchError(f"Codex public research failed (exit {completed.returncode}): {detail[-800:]}")
        try:
            result = (root / "result.json").read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ResearchError("Codex did not return a valid structured research result.") from exc

    web_searches = 0
    for event in events:
        item = event.get("item", {})
        if event.get("type") == "item.completed" and item.get("type") == "web_search":
            if (item.get("action") or {}).get("type", "search") == "search":
                web_searches += 1
    return result, {
        "wall_seconds": round(monotonic() - started, 3),
        "web_searches": web_searches,
        "model": model,
    }
