"""KAN-1226 (ADR-387): freeze the heap a process builds at start-up.

Importing the application leaves about 840'000 long-lived objects (the models, the
routers, the OpenAPI schema, the i18n catalogues). Every full collection of the
cyclic garbage collector walks all of them — about 460 ms — and a request that
allocates a few thousand objects now and then triggers one, so a list read that
takes 120 ms paid a half-second stall at its p95 (measured on the Stock grid
sorted by the Kontrollschild, KAN-1129 PR-4b).

`gc.freeze()` moves every object alive at that moment into the permanent
generation, which the collector never walks again; `gc.collect()` first, so no
garbage built at start-up is kept for the life of the process. Freezing is the
standard library's own tuning for long-running processes (Python's `gc` docs:
«gc.freeze() … as late as possible» after start-up). It changes no object and no
threshold: what a request allocates afterwards is collected as before.

Called once per process, at the end of its start-up: the web's `lifespan`
(`app/main.py`) and the worker's `run` (`app/worker.py`). Production runs one
uvicorn process without forking, so no copy-on-write question arises.

Cross-cutting: imports no bounded context.
"""

import gc
import logging

logger = logging.getLogger(__name__)


def freeze_start_up_heap() -> int:
    """Collect what start-up left behind, then freeze every object still alive.
    Returns how many objects are frozen (logged once, for the start's record)."""

    gc.collect()
    gc.freeze()
    frozen = gc.get_freeze_count()
    logger.info("start-up heap frozen", extra={"frozen_objects": frozen})
    return frozen
