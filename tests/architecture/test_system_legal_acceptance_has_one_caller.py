"""KAN-962 D4 (Anto, 2026-12-10): the system accepts the legal texts for Nexotec's own test
Betrieb only, never for another Betrieb. `accept_legal_document` refuses the system path in
production, KAN-345's test keeps it out of `app/`, and this test keeps its one caller the test
Betrieb's seed (which acts only on the Betrieb it created): no other script may accept in a
Betrieb's name without a person. Read with `ast`, so an alias import cannot hide a call.
"""

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SERVICE = "accept_legal_document"
THE_ONE_CALLER = "scripts/seed_test_betrieb.py"


def _system_calls_and_aliases(source: str) -> list[str]:
    found: list[str] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom | ast.Import):
            for alias in node.names:
                if alias.name == SERVICE and alias.asname not in (None, SERVICE):
                    found.append(f"{node.lineno}: imports {SERVICE} as {alias.asname}")
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
            if name != SERVICE:
                continue
            keywords = {kw.arg for kw in node.keywords}
            if "system_reason" in keywords or None in keywords:
                found.append(f"{node.lineno}: {SERVICE}(system_reason=…)")
    return found


def _bare_references(source: str) -> list[str]:
    """A reference to the service that is not a call (functools.partial, a variable): cannot be judged."""
    tree = ast.parse(source)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    found = []
    for node in ast.walk(tree):
        name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
        if name == SERVICE and id(node) not in called:
            found.append(f"{node.lineno}: {SERVICE} referenced without a call")
    return found


def _offences(source: str) -> list[str]:
    return _system_calls_and_aliases(source) + _bare_references(source)


def test_only_the_test_betriebs_seed_takes_the_system_path_into_the_legal_acceptance():
    found: dict[str, list[str]] = {}
    for folder in ("app", "scripts", "alembic"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            relative = str(path.relative_to(ROOT))
            offences = _offences(path.read_text(encoding="utf-8"))
            if offences:
                found[relative] = offences
    assert set(found) == {THE_ONE_CALLER}, found
    assert found[THE_ONE_CALLER] == [found[THE_ONE_CALLER][0]] and "system_reason" in found[THE_ONE_CALLER][0]


def test_matches_the_shapes_it_exists_to_stop():
    assert _offences("svc.accept_legal_document(db, actor_id=None, system_reason='x')") == [
        "1: accept_legal_document(system_reason=…)"
    ]
    assert _offences("accept_legal_document(db, actor_id=principal.user_id)") == []
    assert _offences("accept_legal_document(db, **kwargs)") == ["1: accept_legal_document(system_reason=…)"]
    assert _offences("from m import accept_legal_document as accept") == ["1: imports accept_legal_document as accept"]
    assert _offences("f = functools.partial(svc.accept_legal_document, system_reason='x')") == [
        "1: accept_legal_document referenced without a call"
    ]
