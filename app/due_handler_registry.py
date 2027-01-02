"""The due handlers of every context, named in one place (KAN-1921, ADR-427) — a composition root, as
`app/daily_job_registry.py` names the daily jobs: it hands each context's handler to
`app.core.due_work`'s registry.

Both processes that run due rows call it at start-up: the worker (`app/worker.py::register_process_registries`,
whose `run` loops over them) and the web app (`app/main.py`), because staging's drain on demand
(`app/outbox_drain.py`, `POST /v1/platform/outbox/drain`) runs one due pass in the web process. A handler
registered in only one of them would leave its rows to fail with `LookupError` in the other and be
dead-lettered after three drains.

No context registers a due handler yet: the first one's ticket adds it to `DUE_HANDLERS`.
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.due_work import DEFAULT_HANDLER_BUDGET, DueHandler, register_due_handler


@dataclass(frozen=True)
class DueHandlerEntry:
    name: str
    handler: DueHandler
    budget: dt.timedelta = DEFAULT_HANDLER_BUDGET


# Every context's due handler, by the name its rows carry (`schedule_due(handler=…)`).
DUE_HANDLERS: Sequence[DueHandlerEntry] = ()


def register_due_handlers() -> None:
    for entry in DUE_HANDLERS:
        register_due_handler(entry.name, entry.handler, budget=entry.budget)
