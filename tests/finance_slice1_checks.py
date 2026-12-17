"""The index of checks of Finance build slice 1 (check 312; ADR-336 (24); FIN1-01, KAN-1183).

Slice page «Build slice 1 - the books and the workshop invoice (stages 0 and 1)», version 0.3,
section 7 (the checks, 1 to 339) and section 8 (who proves which):
https://app.notion.com/p/4313e79334dd818a829df0fd99c63d85

«The index of checks names for each check of this section its ticket and its test, or its
screenshot. An architecture test fails on a check that has neither, and on a withdrawn check
that still has a test.» (check 312)

- `CHECKS_BY_TICKET`: section 8's column «Checks», copied verbatim per ticket; `owners()`
  expands it. A check under several tickets is proven by each for its own share.
- `WITHDRAWN`: the checks section 7 marks «Withdrawn», with the page's reason; no ticket owns
  one and none may have a proof.
- `WAITING`: checks section 8 says wait for another ticket; their ticket is finished without
  them.
- `PROOFS`: per (ticket, check) the tests that prove that ticket's share (`path::test_function`),
  added by the pull request that builds the rule. `SCREENSHOTS`: per (ticket, check) where on the
  ticket's page the screenshot that proves a matter of the screen is.
- `BUILT`: the tickets whose work is merged. Every check a built ticket owns has a proof, a
  screenshot, or waits.

`tests/architecture/test_finance_slice1_checks.py` holds the index to that. What it cannot judge:
whether a test proves the check it is named for — the reviewer's, with the check's sentence on
the slice page beside the test.
"""

import re

FIRST_CHECK, LAST_CHECK = 1, 339

# Ticket → (slice number, section 8's «Checks» column verbatim).
CHECKS_BY_TICKET: dict[str, tuple[str, str]] = {
    "KAN-1183": ("FIN1-01", "62, 73, 76, 79, 82, 193, 195, 198 to 201, 244 to 246, 312, 313"),
    "KAN-1185": ("FIN1-02", "75"),
    "KAN-1186": ("FIN1-03", "17, 19, 20"),
    "KAN-1187": ("FIN1-04", "7 to 10, 24, 38, 40 to 48, 51, 52, 80, 81, 172, 180, 194, 195, 212, 228 to 230, 233, 248, 314, 315"),
    "KAN-1188": ("FIN1-05", "14, 53 to 61, 237, 238, 240, 317, 318"),
    "KAN-1189": ("FIN1-06", "9, 23, 26 to 36, 38, 49, 50, 63 to 66, 68, 197, 222, 231, 232, 234, 279"),
    "KAN-1190": ("FIN1-07", "1 to 6, 11 to 16, 124, 172, 197, 201 to 211, 214 to 218, 233, 246, 250, 316, 321 to 326, 328"),
    "KAN-1191": ("FIN1-08", "28, 70 to 72, 80, 189, 191, 241, 242, 329, 333"),
    "KAN-1192": ("FIN1-09", "18, 21 to 23, 219 to 221, 224, 319"),
    "KAN-1193": ("FIN1-10", "22, 95 to 99, 172"),
    "KAN-1194": ("FIN1-11", "21, 22, 29, 39, 60, 71, 73, 74, 77, 83 to 94, 96, 102, 103, 108, 128, 140, 172, 196, 197, 223 to 226, 228, 233, 236, 246, 247, 251 to 261, 314, 319, 330, 335 to 338"),
    "KAN-1195": ("FIN1-12", "70, 73, 109 to 116, 119, 140, 214, 226, 233, 240, 241, 246, 247, 250, 264 to 273, 279, 320, 327, 331"),
    "KAN-1196": ("FIN1-13", "70, 73, 74, 78, 104, 105, 107, 120 to 122, 128, 130 to 138, 140, 197, 233, 243, 246, 249, 262, 263, 270, 276, 277, 279 to 283"),
    "KAN-1197": ("FIN1-14", "54, 60, 70, 72, 106, 117, 123 to 127, 129, 141, 214, 227, 233, 239, 248, 274 to 276, 278, 279, 282"),
    "KAN-1198": ("FIN1-15", "60, 70, 72, 73, 82, 129, 139, 142, 143, 145 to 151, 172, 218, 233, 246, 249, 279, 284 to 286, 288 to 290"),
    "KAN-1199": ("FIN1-16", "60, 66, 69, 70, 72, 106, 157 to 169, 171, 172, 213, 215, 233, 239, 246, 248, 274, 279, 285, 287, 298 to 304"),
    "KAN-1200": ("FIN1-17", "70, 144, 152 to 156, 172, 233, 248, 291 to 297"),
    "KAN-1201": ("FIN1-18", "43, 50, 81, 155, 172 to 183, 197, 235, 241, 242, 246, 248, 273, 279, 282, 305 to 309, 332, 334"),
    "KAN-1202": ("FIN1-19", "27, 39, 100, 115, 172, 184 to 188, 233, 310, 311, 319, 339"),
    "KAN-1203": ("FIN1-20", "190 to 192"),
}

WITHDRAWN: dict[int, str] = {
    25: "Version 0.2: settling VAT at payment moved to stage 4 (option 10 of section 9).",
    37: "Version 0.2: «Neu buchen» is dropped (option 9 of section 9).",
    67: "Version 0.2: no case of this slice is booked by hand from the work list (3.11).",
    101: "Version 0.2: settling VAT at payment moved to stage 4 (option 10 of section 9).",
    118: "Version 0.2: settling VAT at payment moved to stage 4 (option 10 of section 9).",
    170: "Version 0.2: settling VAT at payment moved to stage 4 (option 10 of section 9).",
}

# «Checks 18 and 48 wait for KAN-1011. Their tickets are built without them.» (section 8)
WAITING: dict[int, str] = {18: "KAN-1011", 48: "KAN-1011"}

PROOFS: dict[tuple[str, int], tuple[str, ...]] = {
    # FIN1-01 PR 1: the four layers and their contract, the chain, the clock, this index.
    ("KAN-1183", 193): (
        "tests/architecture/test_finance_ground.py::test_finance_has_a_door_contract_and_four_inner_layers",
        "tests/architecture/test_context_dependency_direction.py::test_no_upward_import_outside_the_debt_list",
    ),
    ("KAN-1183", 195): (
        "tests/architecture/test_finance_ground.py::test_no_finance_table_has_a_foreign_key_into_another_context",
    ),
    ("KAN-1183", 312): (
        "tests/architecture/test_finance_slice1_checks.py::test_every_check_has_owners_or_is_withdrawn",
        "tests/architecture/test_finance_slice1_checks.py::test_every_proof_names_a_test_that_exists",
        "tests/architecture/test_finance_slice1_checks.py::test_a_built_ticket_proves_every_check_it_owns",
    ),
    ("KAN-1183", 313): (
        "tests/architecture/test_finance_clock.py::test_no_finance_file_reads_the_system_clock",
        "tests/finance/test_clock.py::test_today_is_the_swiss_day",
        "tests/finance/test_clock.py::test_a_test_sets_the_clock_and_gets_the_old_one_back",
    ),
}

SCREENSHOTS: dict[tuple[str, int], str] = {}

BUILT: frozenset[str] = frozenset()

_RANGE = re.compile(r"(\d+) to (\d+)")


def checks_of(ticket: str) -> frozenset[int]:
    numbers: set[int] = set()
    for part in CHECKS_BY_TICKET[ticket][1].split(","):
        part = part.strip()
        bounds = _RANGE.fullmatch(part)
        numbers.update(range(int(bounds[1]), int(bounds[2]) + 1) if bounds else [int(part)])
    return frozenset(numbers)


def owners() -> dict[int, tuple[str, ...]]:
    found: dict[int, list[str]] = {}
    for ticket in CHECKS_BY_TICKET:
        for number in checks_of(ticket):
            found.setdefault(number, []).append(ticket)
    return {number: tuple(tickets) for number, tickets in sorted(found.items())}
