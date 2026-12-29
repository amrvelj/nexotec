"""KAN-1119: staging's start-up scripts, run one after another in one interpreter.

render.yaml's startCommand used to start a new Python for each of its scripts (four then), and each
one imported the whole application again before it did its own work (measured on the deploy of
d524df2, 2026-12-15: the four took about 36 s between `alembic upgrade heads` and uvicorn; locally,
four processes took 18-21 s and one 15-16 s). Here each script runs as it does from the command line — as
`__main__`, by its path, with its own arguments (`runpy.run_path`) — but the application is imported
once.

What each script guarantees is unchanged, and so is the order. As the `|| true` after each did, a
script that fails (a non-zero exit, `sys.exit(1)`, an exception) never stops the next one or the
start: its exit status and traceback are printed and the next script runs. This runner itself always
exits 0, so uvicorn starts as before.

What one process gives up (ADR-368): a script that kills the process itself — killed for memory, a
crash in a C extension, `os._exit` — now stops the scripts after it too, where each had its own
process before; uvicorn still starts, as the start command's `|| true` keeps. The later scripts also
run in a process that already holds what the earlier ones imported (the test Betrieb's seed imports
the app and its test client) on the starter plan's 512 MB.

    python scripts/staging_start.py
"""

from __future__ import annotations

import pathlib
import runpy
import sys
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass

_SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent


@dataclass(frozen=True)
class Step:
    script: str
    args: tuple[str, ...] = ()


# The order render.yaml's startCommand ran them in, which each script's docstring relies on: the
# demo seed before the shared login is retired, the stored-object check after every seed has written.
# KAN-1335's take-over of the old contract and stock counters comes first, before a seed or the
# reconciliation meets a range that stands behind its records; it does nothing once it has run, and
# goes when the old counters do.
# KAN-1327, KAN-1067: the open deals nobody edits get the one margin, once the seeds have written theirs.
# KAN-1588: the pending contracts from before it ask for their stock car.
# KAN-1339: staging runs no worker, so the cars each dealer group's list shows are filled here, once
# the seeds have written theirs.
STEPS: tuple[Step, ...] = (
    Step("continue_contract_and_stock_number_ranges.py", ("--commit",)),
    Step("seed_staging_demo.py"),
    Step("retire_staging_shared_demo_user.py", ("--commit",)),
    Step("seed_test_betrieb.py"),
    Step("backfill_open_deal_margins.py", ("--commit",)),
    Step("backfill_pending_contract_reservations.py", ("--commit",)),
    Step("backfill_group_vehicle.py", ("--commit",)),
    Step("check_stored_objects.py"),
)


def _exit_status(code: object) -> int:
    """What the shell would have seen for `sys.exit(code)`."""

    if code is None:
        return 0
    if isinstance(code, int):
        return code
    print(code, file=sys.stderr)  # sys.exit("message") prints it and exits 1
    return 1


def run_script(path: pathlib.Path, args: Sequence[str]) -> int:
    """Run one script as `python <path> <args>` would, in this process; return its exit status."""

    saved_argv, saved_path = sys.argv, list(sys.path)
    sys.argv = [str(path), *args]
    # `python <path>` puts the script's directory first on sys.path: seed_test_betrieb.py imports its
    # sibling modules by their bare names.
    sys.path.insert(0, str(path.parent))
    try:
        runpy.run_path(str(path), run_name="__main__")
    except SystemExit as exit_:
        return _exit_status(exit_.code)
    except BaseException:  # noqa: BLE001 - a crashing script is reported, as the shell's || true let it be
        traceback.print_exc()
        return 1
    finally:
        sys.argv = saved_argv
        sys.path[:] = saved_path
    return 0


def main(
    steps: Sequence[Step] = STEPS,
    scripts_dir: pathlib.Path = _SCRIPTS_DIR,
    run: Callable[[pathlib.Path, Sequence[str]], int] = run_script,
) -> int:
    for step in steps:
        started = time.monotonic()
        status = run(scripts_dir / step.script, step.args)
        sys.stdout.flush()
        sys.stderr.flush()
        print(
            f"staging start: {step.script} exited {status} after {time.monotonic() - started:.1f} s",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
