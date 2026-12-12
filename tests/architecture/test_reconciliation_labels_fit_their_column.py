"""Architecture test (KAN-1131; CLAUDE.md rule 10): every reconciliation
check label fits `reconciliation_orphan.check_label`.

A finding stores its check's label. A label longer than the column raised
`StringDataRightTruncation` at the run's commit on Postgres, so the first
finding of that check lost the context's whole nightly run (SQLite does not
enforce the length, and tests that call `find_rows_in_state` directly never
store a row). This walks every context job `app.reconciliation_runner` runs,
the encrypted-column drift checks and the stored-objects check, and fails on
a label the column cannot hold. A label is shortened, not the column widened
(that is a migration and a decision).
"""

from app import reconciliation_runner
from app.core.reconciliation_model import ReconciliationOrphan
from app.platform.administration.services import stored_objects_check

_LIMIT = ReconciliationOrphan.__table__.c.check_label.type.length


def _labels() -> list[tuple[str, str]]:
    labels: list[tuple[str, str]] = []
    for job in reconciliation_runner._JOBS:
        name = job.__name__
        for check in job.CHECKS:
            labels.append((name, check.label))
        for column in getattr(job, "ENCRYPTED_COLUMNS", ()):
            labels.append((name, column.undecryptable_label))
            labels.append((name, column.mismatch_label))
    for key_column in stored_objects_check.KEY_COLUMNS:
        labels.append((stored_objects_check.__name__, key_column.label))
    return labels


def test_the_walk_sees_every_context_job():
    assert _LIMIT == 128
    assert {job.__name__.split(".")[1] for job in reconciliation_runner._JOBS} >= {"sales", "inventory", "platform"}
    assert len(_labels()) > 50


def test_every_check_label_fits_the_check_label_column():
    too_long = [(where, len(label), label) for where, label in _labels() if len(label) > _LIMIT]
    assert too_long == [], f"labels longer than reconciliation_orphan.check_label ({_LIMIT}): {too_long}"
