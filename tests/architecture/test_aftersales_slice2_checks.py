"""KAN-963 (finding U5; ruling 214): the index of slice 2's checks holds.

`tests/aftersales_slice2_checks.py` names for each check from 101 to 223 the tickets that own it and, once
built, the tests that prove it. This test fails on:

- a check of the range without a row, a row outside the range, a row without an owner, an owner
  that is no ticket of the slice;
- a proof for a check its ticket does not own, a proof that names no test (a file that is not
  there, a function the file does not define), a proof named twice;
- a ticket marked built that leaves a check it owns without a proof — unless the check is one
  of «every ticket with a screen or a quantity field» and the index says in a sentence why the
  ticket has none.

What it cannot see: whether a test proves the check it is named for. That is the reviewer's,
with the check's sentence on the slice page beside the test.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tests import aftersales_slice2_checks as index

_REPO_ROOT = Path(__file__).resolve().parents[2]
# The title of a frontend test: `it('…')` or `test('…')` — not `x.test(…)` (a regex) and not
# `it.skip(…)`. Comments are taken out first.
_FRONTEND_TITLE = re.compile(r"""(?<![.\w$])(?:it|test)\(\s*(['"`])(.+?)\1""")
_FRONTEND_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)


def _never_runs(mark: ast.expr) -> bool:
    """`pytest.mark.skip` without a condition, or `pytest.mark.xfail(run=False)`: a test so
    marked never runs and proves nothing. `skipif` and a plain `xfail` run where they may."""

    target = mark.func if isinstance(mark, ast.Call) else mark
    if not isinstance(target, ast.Attribute):
        return False
    if target.attr == "skip":
        return True
    return (
        target.attr == "xfail"
        and isinstance(mark, ast.Call)
        and any(
            keyword.arg == "run" and isinstance(keyword.value, ast.Constant) and keyword.value.value is False
            for keyword in mark.keywords
        )
    )


def _assigned(body: list[ast.stmt], name: str) -> list[ast.expr]:
    """What a module's or class's body assigns to `name` (plain or annotated assignment)."""

    found: list[ast.expr] = []
    for statement in body:
        if isinstance(statement, ast.Assign):
            targets, value = statement.targets, statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets, value = [statement.target], statement.value
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            found.append(value)
    return found


def _marked_never_to_run(body: list[ast.stmt]) -> bool:
    """A `pytestmark` (one mark or a list) that never runs, or `__test__ = False`, in a
    module's or a class's body."""

    for value in _assigned(body, "pytestmark"):
        marks = value.elts if isinstance(value, ast.List | ast.Tuple) else [value]
        if any(_never_runs(mark) for mark in marks):
            return True
    return any(isinstance(value, ast.Constant) and value.value is False for value in _assigned(body, "__test__"))


def _python_tests(tree: ast.Module) -> frozenset[str]:
    """The `test_` functions pytest collects and runs: at module level and in a `Test…` class,
    with no mark that never runs on the function, its class or its module."""

    if _marked_never_to_run(tree.body):
        return frozenset()
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if (
                not node.name.startswith("Test")
                or any(_never_runs(mark) for mark in node.decorator_list)
                or _marked_never_to_run(node.body)
            ):
                continue
            bodies: list[ast.stmt] = node.body
        else:
            bodies = [node]
        for item in bodies:
            if (
                isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
                and item.name.startswith("test_")
                and not any(_never_runs(mark) for mark in item.decorator_list)
            ):
                found.add(item.name)
    return frozenset(found)


def problems(
    *,
    owners: dict[int, tuple[str, ...]],
    proofs: dict[tuple[str, int], tuple[str, ...]],
    excused: dict[tuple[str, int], str],
    built: frozenset[str],
    tickets: dict[str, str],
    shared: tuple[str, ...],
    tests_of: dict[str, frozenset[str]],
    first: int = index.FIRST_CHECK,
    last: int = index.LAST_CHECK,
) -> list[str]:
    """Everything wrong with an index. `tests_of` maps a test file's path to the test functions
    it defines."""

    found: list[str] = []
    for check in range(first, last + 1):
        if check not in owners:
            found.append(f"check {check} has no row")
        elif not owners[check]:
            found.append(f"check {check} has no owner")
    for check, named in sorted(owners.items()):
        if not first <= check <= last:
            found.append(f"row {check} is no check of the slice ({first} to {last})")
        for ticket in named:
            if ticket not in tickets:
                found.append(f"check {check} is owned by {ticket}, which is no ticket of the slice")
        if len(set(named)) != len(named):
            found.append(f"check {check} names an owner twice")

    seen: dict[str, tuple[str, int]] = {}
    for (ticket, check), tests in sorted(proofs.items()):
        if ticket not in owners.get(check, ()):
            found.append(f"{ticket} proves check {check}, which it does not own")
        if not tests:
            found.append(f"{ticket} names no test for check {check}")
        for test in tests:
            path, _, function = test.partition("::")
            if path not in tests_of:
                found.append(f"check {check} ({ticket}): {path} is no test file")
            elif function not in tests_of[path]:
                found.append(f"check {check} ({ticket}): {path} defines no test {function!r}")
            if test in seen and seen[test] == (ticket, check):
                found.append(f"check {check} ({ticket}) names {test} twice")
            seen[test] = (ticket, check)

    for (ticket, check), why in sorted(excused.items()):
        if ticket not in owners.get(check, ()):
            found.append(f"{ticket} is excused from check {check}, which it does not own")
        if owners.get(check) != shared:
            found.append(f"check {check} cannot be excused for {ticket}: only a check of every ticket with a screen can")
        if (ticket, check) in proofs:
            found.append(f"check {check} is both proven and excused for {ticket}")
        if len(why.split()) < 4:
            found.append(f"check {check} is excused for {ticket} without a sentence")

    for ticket in sorted(built):
        if ticket not in tickets:
            found.append(f"{ticket} is marked built and is no ticket of the slice")
        for check, named in sorted(owners.items()):
            if ticket in named and (ticket, check) not in proofs and (ticket, check) not in excused:
                found.append(f"{ticket} is built and check {check} has no proof by it")
    return found


def _tests_of_the_repository(
    proofs: dict[tuple[str, int], tuple[str, ...]], *, root: Path = _REPO_ROOT
) -> dict[str, frozenset[str]]:
    """The tests of every file a proof names: a Python file's `test_` functions at module level
    and in a `Test…` class, without an unconditional `skip`; a frontend file's `it(…)` and
    `test(…)` titles outside comments. A file that is not there is left out, and the rules say
    so. Not seen (each makes a test that never runs count as one): an `it` inside a
    `describe.skip`; a skip written in the test's body, set by a fixture or at module level
    (`pytest.skip(allow_module_level=True)`, `pytest.importorskip`); a skip mark bound to a name
    first (`later = pytest.mark.skip`); a `Test…` class with an `__init__`; a `parametrize` over
    nothing. The other way round, a mark named `skip` that is no pytest skip, or
    `xfail(False, run=False)`, drops a test that runs — the proof then fails loudly. A `//` or
    `/*` inside a frontend test's title cuts it — loudly too."""

    found: dict[str, frozenset[str]] = {}
    for tests in proofs.values():
        for test in tests:
            path = test.partition("::")[0]
            file = root / path
            if path in found or not file.is_file():
                continue
            if file.suffix != ".py":
                # A frontend test: the titles of its `it(...)` and `test(...)`.
                text = _FRONTEND_COMMENT.sub("", file.read_text(encoding="utf-8"))
                found[path] = frozenset(match.group(2) for match in _FRONTEND_TITLE.finditer(text))
                continue
            if not path.startswith("tests/"):
                continue
            found[path] = _python_tests(ast.parse(file.read_text(encoding="utf-8"), filename=path))
    return found


def test_the_index_of_slice_2_holds():
    found = problems(
        owners=index.OWNERS,
        proofs=index.PROOFS,
        excused=index.NOT_THIS_TICKET,
        built=index.BUILT,
        tickets=index.TICKETS,
        shared=index.EVERY_SCREEN,
        tests_of=_tests_of_the_repository(index.PROOFS),
    )

    assert not found, "The index of checks of slice 2 (tests/aftersales_slice2_checks.py):\n" + "\n".join(found)


def test_the_index_has_one_row_per_check_and_the_owners_of_section_7():
    assert sorted(index.OWNERS) == list(range(101, 224))
    # The table «Who owns which check», read the other way round: what each ticket owns.
    owned = {ticket: sorted(check for check, named in index.OWNERS.items() if ticket in named) for ticket in index.TICKETS}
    shared = [152, 153, 198]
    assert owned["KAN-963"] == sorted({101, 102, 106, 107, 196, 197, 198, 201, 209, *shared})
    assert owned["KAN-969"] == sorted({*range(188, 194), 195, 199, 205, *shared})
    assert owned["KAN-1010"] == []
    assert all(index.OWNERS[check] == index.EVERY_SCREEN for check in (152, 153))


# --- the rules on the shapes they must judge ---------------------------------------

_TICKETS = {"KAN-1": "A", "KAN-2": "B"}
_SHARED = ("KAN-1", "KAN-2")
_FILES = {"tests/parts/test_a.py": frozenset({"test_one", "test_two"})}


def _problems(**given):
    base = {
        "owners": {1: ("KAN-1",), 2: ("KAN-1", "KAN-2"), 3: _SHARED},
        "proofs": {},
        "excused": {},
        "built": frozenset(),
        "tickets": _TICKETS,
        "shared": _SHARED,
        "tests_of": _FILES,
        "first": 1,
        "last": 3,
    }
    return problems(**{**base, **given})


def test_an_index_without_proofs_and_without_a_built_ticket_holds():
    assert _problems() == []


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"owners": {1: ("KAN-1",), 3: _SHARED}}, ["check 2 has no row"]),
        ({"owners": {1: (), 2: ("KAN-1",), 3: _SHARED}}, ["check 1 has no owner"]),
        (
            {"owners": {1: ("KAN-9",), 2: ("KAN-1",), 3: _SHARED}},
            ["check 1 is owned by KAN-9, which is no ticket of the slice"],
        ),
        (
            {"owners": {1: ("KAN-1",), 2: ("KAN-1",), 3: _SHARED, 4: ("KAN-1",)}},
            ["row 4 is no check of the slice (1 to 3)"],
        ),
        ({"proofs": {("KAN-2", 1): ("tests/parts/test_a.py::test_one",)}}, ["KAN-2 proves check 1, which it does not own"]),
        (
            {"proofs": {("KAN-1", 1): ("tests/parts/test_b.py::test_one",)}},
            ["check 1 (KAN-1): tests/parts/test_b.py is no test file"],
        ),
        (
            {"proofs": {("KAN-1", 1): ("tests/parts/test_a.py::test_three",)}},
            ["check 1 (KAN-1): tests/parts/test_a.py defines no test 'test_three'"],
        ),
        ({"proofs": {("KAN-1", 1): ()}}, ["KAN-1 names no test for check 1"]),
        (
            {"built": frozenset({"KAN-2"})},
            ["KAN-2 is built and check 2 has no proof by it", "KAN-2 is built and check 3 has no proof by it"],
        ),
        (
            {"excused": {("KAN-1", 1): "This ticket adds no screen at all."}},
            ["check 1 cannot be excused for KAN-1: only a check of every ticket with a screen can"],
        ),
        ({"excused": {("KAN-1", 3): "no screen"}}, ["check 3 is excused for KAN-1 without a sentence"]),
        (
            {"excused": {("KAN-9", 3): "This ticket adds no screen at all."}},
            ["KAN-9 is excused from check 3, which it does not own"],
        ),
    ],
)
def test_the_rules_refuse(given, said):
    assert _problems(**given) == said


def test_a_built_ticket_holds_with_a_proof_of_each_share_and_a_sentence_for_a_screen_it_has_not():
    assert (
        _problems(
            built=frozenset({"KAN-2"}),
            proofs={("KAN-2", 2): ("tests/parts/test_a.py::test_two",)},
            excused={("KAN-2", 3): "This ticket adds no screen and no quantity field."},
        )
        == []
    )


def test_the_reader_finds_python_tests_and_frontend_titles_and_leaves_out_what_is_not_there(tmp_path):
    (tmp_path / "tests" / "parts").mkdir(parents=True)
    (tmp_path / "tests" / "parts" / "test_a.py").write_text(
        "import pytest\n\n\ndef helper():\n    def test_nested():\n        pass\n\n\ndef test_one():\n    pass\n\n\n"
        "@pytest.mark.skip(reason='later')\ndef test_skipped():\n    pass\n\n\n"
        "class TestB:\n    def test_two(self):\n        pass\n\n\nclass Helpers:\n    def test_not_collected(self):\n        pass\n",
        encoding="utf-8",
    )
    screen = tmp_path / "frontend" / "apps" / "dms" / "src" / "Parts.render.test.tsx"
    screen.parent.mkdir(parents=True)
    screen.write_text(
        "describe('T2', () => {\n  it('shows no price to the technician', () => {})\n"
        "  test(\"shows the price to the desk\", () => {})\n"
        "  // it('a commented-out test', () => {})\n"
        "  /* test('a test in a block comment', () => {}) */\n"
        "  it.skip('a skipped test', () => {})\n"
        "  expect(/x/.test('a regex probe')).toBe(false)\n})\n",
        encoding="utf-8",
    )

    found = _tests_of_the_repository(
        {
            ("KAN-1", 1): ("tests/parts/test_a.py::test_one", "tests/parts/test_gone.py::test_x"),
            ("KAN-1", 2): ("frontend/apps/dms/src/Parts.render.test.tsx::shows no price to the technician",),
        },
        root=tmp_path,
    )

    assert found == {
        "tests/parts/test_a.py": frozenset({"test_one", "test_two"}),
        "frontend/apps/dms/src/Parts.render.test.tsx": frozenset(
            {"shows no price to the technician", "shows the price to the desk"}
        ),
    }


def test_a_test_that_never_runs_is_no_proof(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_skipped_module.py").write_text(
        "import pytest\n\npytestmark = [pytest.mark.slow, pytest.mark.skip(reason='later')]\n\n\ndef test_one():\n    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_marks.py").write_text(
        "import pytest\n\n\n@pytest.mark.skip\nclass TestSkipped:\n    def test_a(self):\n        pass\n\n\n"
        "class TestMarked:\n    pytestmark = pytest.mark.xfail(run=False)\n\n    def test_b(self):\n        pass\n\n\n"
        "@pytest.mark.xfail(run=False)\ndef test_c():\n    pass\n\n\n"
        "@pytest.mark.xfail(reason='known')\ndef test_d():\n    pass\n\n\n"
        "@pytest.mark.skipif(True, reason='on SQLite')\ndef test_e():\n    pass\n\n\n"
        "class TestOff:\n    __test__ = False\n\n    def test_f(self):\n        pass\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_annotated.py").write_text(
        "import pytest\n\npytestmark: list = [pytest.mark.skip]\n\n\ndef test_g():\n    pass\n", encoding="utf-8"
    )

    found = _tests_of_the_repository(
        {
            ("KAN-1", 1): (
                "tests/test_skipped_module.py::test_one",
                "tests/test_marks.py::test_d",
                "tests/test_annotated.py::test_g",
            )
        },
        root=tmp_path,
    )

    assert found == {
        "tests/test_skipped_module.py": frozenset(),
        "tests/test_marks.py": frozenset({"test_d", "test_e"}),
        "tests/test_annotated.py": frozenset(),
    }
