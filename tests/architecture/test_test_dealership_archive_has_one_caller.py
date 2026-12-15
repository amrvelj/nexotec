"""KAN-962 PR-7 (Anto's D1 = A, 2026-12-05; ADR-310 as amended): a reset archives Nexotec's own test
Betrieb - its users deactivated, renamed «(archiviert, Datum)», nothing deleted - and the seed makes a
new one. The archive is a system write (KAN-345) that offboards a Betrieb without the export and the
staff step an offboarding needs, so it has one caller: the test Betrieb's seed
(`scripts/seed_test_betrieb.py::_archive`), which acts only on the Betrieb it created, and only when
its Geschäftsführer asked for the reset. The service refuses production, an unmarked Betrieb and a
Betrieb with no open request (`app/platform/administration/services/dealership_reset.py`); this test
keeps every other module from calling it. Read with `ast`, so an alias import cannot hide a call.
"""

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SERVICE = "archive_test_dealership"
THE_ONE_CALLER = "scripts/seed_test_betrieb.py"
THE_SERVICE = "app/platform/administration/services/dealership_reset.py"


def _offences(source: str) -> list[str]:
    """Each call of the service, each import of it under another name, and each reference to it that
    is not a call (functools.partial, a variable): a caller the test cannot judge."""
    found: list[str] = []
    tree = ast.parse(source)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom | ast.Import):
            for alias in node.names:
                if alias.name == SERVICE and alias.asname not in (None, SERVICE):
                    found.append(f"{node.lineno}: imports {SERVICE} as {alias.asname}")
        name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
        if name == SERVICE:
            found.append(f"{node.lineno}: calls {SERVICE}" if id(node) in called else f"{node.lineno}: {SERVICE} referenced")
    return found


def test_only_the_test_betriebs_seed_archives_the_test_betrieb():
    found: dict[str, list[str]] = {}
    for folder in ("app", "scripts", "alembic"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            relative = str(path.relative_to(ROOT))
            if relative == THE_SERVICE:
                continue  # its definition; a call inside it would be the service calling itself
            offences = _offences(path.read_text(encoding="utf-8"))
            if offences:
                found[relative] = offences
    assert set(found) == {THE_ONE_CALLER}, found
    assert len(found[THE_ONE_CALLER]) == 1 and "calls" in found[THE_ONE_CALLER][0], found


def test_the_service_never_calls_itself():
    source = (ROOT / THE_SERVICE).read_text(encoding="utf-8")
    assert _offences(source) == []


def test_matches_the_shapes_it_exists_to_stop():
    assert _offences("dealership_reset.archive_test_dealership(db, dealership=d, system_reason='x')") == [
        "1: calls archive_test_dealership"
    ]
    assert _offences("from m import archive_test_dealership as archive") == [
        "1: imports archive_test_dealership as archive"
    ]
    assert _offences("f = functools.partial(svc.archive_test_dealership, system_reason='x')") == [
        "1: archive_test_dealership referenced"
    ]
    assert _offences("archive = getattr(svc, 'archive')") == []
