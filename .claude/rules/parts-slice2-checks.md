---
paths:
  - "app/parts/**"
  - "tests/parts/**"
  - "tests/parts_support.py"
  - "tests/aftersales_slice2_checks.py"
  - "tests/architecture/test_aftersales_slice2_checks.py"
  - "alembic/versions/parts/**"
  - "tests/architecture/test_parts_*.py"
  - "tests/architecture/test_every_purchase_is_a_purchase_order.py"
  - "tests/architecture/test_the_limit_is_one_function.py"
---
<!-- Maintainer note. Split from parts.md by KAN-1245 (2026-12-20); the slice 2 page's section 7. Last verified against main@e3ef324 (2026-12-21). -->

# Parts: the index of slice 2's checks

Split out of `parts.md` (KAN-1245) to keep that file within its budget; it loads on the same paths.
Behind it: the slice page «Build slice 2 - parts, and the limit», section 7
(https://app.notion.com/p/42b3e79334dd81feb743de0899e0f593), and the index's own docstring.

- **Slice 2's checks are 101 to 223 (section 7), each with an owner in the index**
  `tests/aftersales_slice2_checks.py` (ruling 214): the tickets that own a check and, once built,
  the tests that prove each ticket's share. `test_aftersales_slice2_checks.py` fails on a check
  without an owner, an uncollected proof (KAN-1057), and a ticket marked built that leaves a check
  it owns unproven. `DRIVES` (KAN-1010) names per check the recorded test drives that show it on
  staging; the test also fails on a named drive that is not there and on a check with a drive but
  no proof in `PROOFS` — a drive adds to a check's proofs, never stands in for them.
  **A pull request that builds a rule adds its proof there**; checks 152, 153 and
  198 belong to every ticket with a screen or a quantity field.
