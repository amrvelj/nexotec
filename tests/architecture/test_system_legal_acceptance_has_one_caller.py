"""KAN-962 D4 (Anto, 2026-12-10): the system accepts the legal texts for Nexotec's own test
Betrieb only, never for another Betrieb. The service refuses production; this test keeps its one
caller the test Betrieb's seed, so no other path can accept in a Betrieb's name without a person."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
CALL = re.compile(r"\baccept_as_system\s*\(")
DEFINITION = pathlib.Path("app/platform/identity/services/legal_documents.py")
THE_ONE_CALLER = pathlib.Path("scripts/seed_test_betrieb.py")


def test_only_the_test_betriebs_seed_calls_the_system_acceptance():
    callers = set()
    for folder in ("app", "scripts", "alembic"):
        for path in (ROOT / folder).rglob("*.py"):
            relative = path.relative_to(ROOT)
            text = path.read_text(encoding="utf-8")
            if relative == DEFINITION:
                text = text.replace("def accept_as_system(", "")
            if CALL.search(text):
                callers.add(relative)
    assert callers == {THE_ONE_CALLER}
