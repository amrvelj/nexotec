"""KAN-1921 (ADR-427): the due handlers are registered in one composition root, `app/due_handler_registry.py`,
which both processes that run due rows call at start-up: the worker (`register_process_registries`, which
`run` and `--drain` call) and the web app (`app/main.py`), whose drain on demand runs a due pass too
(KAN-1912). A handler registered in one of them only would leave its rows to be dead-lettered in the other.

The web app registers at import, so each process's start-up is run in a fresh interpreter, with one demo
handler put into the registry before it starts."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_START = """
import json
from app import due_handler_registry as registry
from app.core import due_work

registry.DUE_HANDLERS = (registry.DueHandlerEntry("demo.kan1921", lambda db, item: None),)
{start}
print(json.dumps(due_work.registered_handler_names()))
"""

_WEB = "import app.main  # noqa: F401"
_WORKER = "from app import worker\nworker.register_process_registries()"


def _registered_after(start: str) -> list[str]:
    done = subprocess.run(
        [sys.executable, "-c", _START.format(start=start)],
        cwd=ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_web_app_and_the_worker_hold_the_same_due_handlers() -> None:
    web = _registered_after(_WEB)
    worker = _registered_after(_WORKER)
    assert "demo.kan1921" in web
    assert web == worker


def test_the_registry_names_no_handler_without_a_name() -> None:
    from app.due_handler_registry import DUE_HANDLERS

    names = [entry.name for entry in DUE_HANDLERS]
    assert len(names) == len(set(names))
    assert all(names)
