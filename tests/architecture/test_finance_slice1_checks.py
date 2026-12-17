"""Check 312 of Finance build slice 1 (ADR-336 (24); FIN1-01, KAN-1183): the index of checks
holds.

`tests/finance_slice1_checks.py` names for each check from 1 to 339 the tickets that own it
(section 8's column «Checks», verbatim) and, once built, the tests or screenshots that prove
each ticket's share. This test fails on:

- a check of the range without an owner that is not withdrawn, a withdrawn check with an owner,
  a proof or a screenshot, an owner outside the range;
- a proof or screenshot for a check its ticket does not own, a proof that names no test (a file
  that is not there, a function the file does not define), a proof named twice;
- a ticket marked built that leaves a check it owns without a proof or a screenshot, unless the
  check waits for another ticket (section 8).

What it cannot see: whether a test proves the check it is named for — the reviewer's, with the
check's sentence on the slice page beside the test.
"""

import ast
from pathlib import Path

from tests import finance_slice1_checks as index

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _defines(path: Path, name: str) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name for node in tree.body
    )


def test_every_check_has_owners_or_is_withdrawn():
    owners = index.owners()
    in_range = set(range(index.FIRST_CHECK, index.LAST_CHECK + 1))

    assert set(owners) - in_range == set(), "an owner names a check outside 1…339"
    assert in_range - set(owners) - set(index.WITHDRAWN) == set(), "a check without an owner"
    assert set(owners) & set(index.WITHDRAWN) == set(), "a withdrawn check is owned"
    assert all(reason.strip() for reason in index.WITHDRAWN.values())
    assert set(index.WAITING) <= set(owners)


def test_every_proof_names_a_test_that_exists():
    for (ticket, check), proofs in index.PROOFS.items():
        assert check not in index.WITHDRAWN, f"withdrawn check {check} still has a test"
        assert check in index.checks_of(ticket), f"{ticket} proves check {check}, which it does not own"
        assert proofs, f"{ticket} check {check}: an empty proof"
        for proof in proofs:
            path, _, name = proof.partition("::")
            assert (_REPO_ROOT / path).is_file(), f"{proof}: no such file"
            assert _defines(_REPO_ROOT / path, name), f"{proof}: the file defines no such test"
        assert len(set(proofs)) == len(proofs), f"{ticket} check {check}: a proof named twice"
    for (ticket, check), where in index.SCREENSHOTS.items():
        assert check not in index.WITHDRAWN, f"withdrawn check {check} still has a screenshot"
        assert check in index.checks_of(ticket), f"{ticket} shows check {check}, which it does not own"
        assert where.strip()


def test_a_built_ticket_proves_every_check_it_owns():
    assert index.BUILT <= set(index.CHECKS_BY_TICKET)
    for ticket in index.BUILT:
        unproven = sorted(
            check
            for check in index.checks_of(ticket)
            if (ticket, check) not in index.PROOFS
            and (ticket, check) not in index.SCREENSHOTS
            and check not in index.WAITING
        )
        assert unproven == [], f"{ticket} is built but leaves {unproven} without a test or a screenshot"


def test_the_index_holds_section_8_as_the_page_counts_it():
    """The page's own figures: ticket 11 proves 57 checks, 36 of them alone; twenty tickets."""

    owners = index.owners()
    assert len(index.CHECKS_BY_TICKET) == 20
    assert len(index.checks_of("KAN-1194")) == 57
    assert sum(1 for tickets in owners.values() if tickets == ("KAN-1194",)) == 36
