"""KAN-1874 (ADR-522 (4), rule 11): planning judges, shows and proposes from its own copy of worktime's facts. Its
one read through `worktime.public` is the nightly reconciliation's, which no other module of planning uses, so no
request of the planner can reach worktime. A consumer takes the facts' names and nothing else."""

import ast
from pathlib import Path

PLANNING = Path(__file__).resolve().parents[2] / "app" / "planning"
RECONCILIATION = "reconciliation.py"


def _reached(source: str) -> set[str]:
    """What the module takes from worktime, by full name, and whether it uses the reconciliation; imports inside a
    function too."""

    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found |= {f"{'.' * node.level}{node.module or ''}.{alias.name}" for alias in node.names}
    return {name for name in found if "worktime" in name or name.startswith("app.planning.reconciliation") or "." == name[0]}


def _offences(relative: str, source: str) -> list[str]:
    if relative == RECONCILIATION:
        return []
    return sorted(
        name for name in _reached(source)
        if not (relative == "consumers.py" and name.startswith("app.worktime.public.") and name.endswith("_EVENT"))
    )


def test_only_the_nightly_reconciliation_reads_worktime():
    files = {path.relative_to(PLANNING).as_posix(): path.read_text() for path in PLANNING.rglob("*.py")}
    assert len(files) > 40
    assert {name: found for name, source in files.items() if (found := _offences(name, source))} == {}
    assert {"app.worktime.public.availability_of", "app.worktime.public.pattern_states"} <= _reached(files[RECONCILIATION])


def test_a_read_is_found_however_it_is_imported():
    read = "from app.worktime.public import availability_of\n"
    for source in (
        read,
        f"def f():\n    {read}",
        "from app.worktime import public\n",
        "import app.worktime.public as w\n",
        "from app.planning.reconciliation import _days_unlike_the_owners\n",
        "from app.planning import reconciliation\n",
        "from ..reconciliation import run\n",
    ):
        assert _offences("services/planner_day.py", source), source
    assert _offences("consumers.py", read)
    assert _offences("consumers.py", "from app.worktime.public import BREAK_CHANGED_EVENT\n") == []
    assert _offences("services/x.py", "from app.worktime.public import BREAK_CHANGED_EVENT\n")
