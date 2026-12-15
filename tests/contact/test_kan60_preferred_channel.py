"""KAN-60: `2b7e1d4a9c30` (D-21, "contact.preferred_channel vocabulary")
renamed the vocabulary with a lowercase `WHERE preferred_channel = 'mail'`
clause, but `Contact.preferred_channel` is `SAEnum(PreferredChannel,
native_enum=False)` with no `values_callable` override, so SQLAlchemy
stores the enum MEMBER NAME (uppercase: EMAIL, PHONE, POST, ...), not
`.value`. D-21's rename never matched a single row, on any environment —
confirmed live in production by the traceback this ticket is named for:
`LookupError: 'MAIL' is not among the defined enum values.`

Two things are exercised here:
1. `a3f8d2c91b64`'s `_rename` actually converts the real (uppercase)
   legacy values, both directions — the migration KAN-60 shipped to do
   what D-21 was supposed to.
2. `list_contacts` survives a row that still holds an undecodable value
   (whether from before this migration ran, or any future rename that
   makes the same mistake) — one corrupt contact must never take the
   whole list down for every other contact at the same dealer.
"""

import datetime as dt
import importlib.util
import pathlib
import uuid

import pytest
from sqlalchemy import text

from app.contact.models.contact import Contact, ContactType, Language
from app.contact.services import contact_search as contact_search_service
from app.core.list_query import ListQuery
from app.core.sorting import SortField
from tests.enum_test_support import drop_enum_checks
from tests.migration_support import migrated_test_engine
from tests.postgres_only import POSTGRES_SQL
from tests.pre_rename_names import pre_rename_names

_MIG_PATH = (
    pathlib.Path(__file__).resolve().parents[2] / "alembic/versions/customer/a3f8d2c91b64_fix_d21_case_mismatch.py"
)
_spec = importlib.util.spec_from_file_location("kan60_fix_migration", _MIG_PATH)
_mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mig)


@pytest.fixture()
def engine():
    """Each test drops the enum CHECKs (`drop_enum_checks`), and the migration tests show the
    contact tables under their old names as temporary views (`pre_rename_names`): DDL. On the
    shared schema, DDL has it rebuilt before the next test (tests/conftest.py); each test here
    takes a migrated database of its own instead, emptied as the shared one is (KAN-1122)."""

    with migrated_test_engine() as eng:
        yield eng


def _insert_raw_contact(db_session, *, contact_number: str, preferred_channel: str) -> uuid.UUID:
    """Inserts a contact row via raw SQL with an arbitrary string in
    preferred_channel — bypassing the ORM's own Enum coercion entirely, the
    same way a genuinely legacy row (written before PreferredChannel had
    its current members) would look today. `Contact(...)` + `db.add(...)`
    cannot produce this state: SQLAlchemy's Enum type validates on write
    too, so only a raw INSERT can reproduce what a stale migration leaves
    behind.
    """

    contact_id = uuid.uuid4()
    now = dt.datetime.now(dt.UTC)
    # A database from before KAN-175: ck_contact_preferred_channel_enum
    # would refuse a legacy string today (tests/enum_test_support.py).
    drop_enum_checks(db_session.connection())
    db_session.execute(
        text(
            "INSERT INTO contact "
            "(id, group_id, contact_number, contact_type, language, lifecycle_status, "
            "marketing_consent, credit_block, blocked, gender, newsletter, vat_registered, version, "
            "created_at, updated_at, preferred_channel) "
            "VALUES "
            "(:id, :group_id, :contact_number, :contact_type, :language, :lifecycle_status, "
            ":marketing_consent, :credit_block, :blocked, :gender, :newsletter, :vat_registered, :version, "
            ":created_at, :updated_at, :preferred_channel)"
        ),
        {
            "id": str(contact_id),
            "group_id": str(uuid.uuid4()),
            "contact_number": contact_number,
            "contact_type": "individual",
            "language": "de",
            "lifecycle_status": "prospect",
            "marketing_consent": False,
            "credit_block": False,
            "blocked": False,
            "gender": "unspecified",
            "newsletter": False,
            "vat_registered": False,
            "version": 1,
            "created_at": now,
            "updated_at": now,
            "preferred_channel": preferred_channel,
        },
    )
    db_session.commit()
    return contact_id


# --- the migration itself ----------------------------------------------------------


@POSTGRES_SQL
def test_upgrade_converts_the_real_uppercase_legacy_values(db_session):
    _insert_raw_contact(db_session, contact_number="K-MAIL", preferred_channel="MAIL")
    _insert_raw_contact(db_session, contact_number="K-CALL", preferred_channel="CALL")
    _insert_raw_contact(db_session, contact_number="K-LETTER", preferred_channel="LETTER")
    _insert_raw_contact(db_session, contact_number="K-MESSAGE", preferred_channel="MESSAGE")

    with pre_rename_names(db_session.connection()):  # the table as it was named before KAN-464 PR-3

        _mig._rename(db_session.connection(), _mig._RENAMES_UP)
    db_session.commit()

    rows = dict(
        db_session.execute(
            text("SELECT contact_number, preferred_channel FROM contact")
        ).all()
    )
    assert rows["K-MAIL"] == "EMAIL"
    assert rows["K-CALL"] == "PHONE"
    assert rows["K-LETTER"] == "POST"
    assert rows["K-MESSAGE"] == "MESSAGE"  # no clean target (KAN-54) — left untouched


@POSTGRES_SQL
def test_downgrade_reverses_it(db_session):
    _insert_raw_contact(db_session, contact_number="K-EMAIL", preferred_channel="EMAIL")

    with pre_rename_names(db_session.connection()):  # the table as it was named before KAN-464 PR-3

        _mig._rename(db_session.connection(), _mig._RENAMES_DOWN)
    db_session.commit()

    value = db_session.execute(
        text("SELECT preferred_channel FROM contact WHERE contact_number = 'K-EMAIL'")
    ).scalar_one()
    assert value == "MAIL"


@POSTGRES_SQL
def test_rename_is_idempotent_a_second_run_changes_nothing_further(db_session):
    _insert_raw_contact(db_session, contact_number="K-MAIL", preferred_channel="MAIL")

    with pre_rename_names(db_session.connection()):  # the table as it was named before KAN-464 PR-3

        _mig._rename(db_session.connection(), _mig._RENAMES_UP)
    db_session.commit()
    with pre_rename_names(db_session.connection()):  # the table as it was named before KAN-464 PR-3
        _mig._rename(db_session.connection(), _mig._RENAMES_UP)  # a re-run must not touch EMAIL rows
    db_session.commit()

    value = db_session.execute(
        text("SELECT preferred_channel FROM contact WHERE contact_number = 'K-MAIL'")
    ).scalar_one()
    assert value == "EMAIL"


# --- list_contacts survives a row it can't decode ---------------------------------


@POSTGRES_SQL
def test_list_contacts_omits_the_bad_row_but_returns_everyone_else_in_the_same_group(db_session):
    group_id = uuid.uuid4()
    good = Contact(
        group_id=group_id, contact_number="K-GOOD", contact_type=ContactType.INDIVIDUAL,
        language=Language.DE, first_name="Ada", last_name="Lovelace",
    )
    db_session.add(good)
    db_session.commit()

    # Since KAN-175 the CHECK refuses such a row; the guard stays for a
    # database from before it (tests/enum_test_support.py).
    drop_enum_checks(db_session.connection())
    bad_id = uuid.uuid4()
    now = dt.datetime.now(dt.UTC)
    db_session.execute(
        text(
            "INSERT INTO contact "
            "(id, group_id, contact_number, contact_type, language, lifecycle_status, "
            "marketing_consent, credit_block, blocked, gender, newsletter, vat_registered, version, "
            "created_at, updated_at, preferred_channel) "
            "VALUES "
            "(:id, :group_id, :contact_number, :contact_type, :language, :lifecycle_status, "
            ":marketing_consent, :credit_block, :blocked, :gender, :newsletter, :vat_registered, :version, "
            ":created_at, :updated_at, :preferred_channel)"
        ),
        {
            "id": str(bad_id), "group_id": str(group_id), "contact_number": "K-BAD",
            "contact_type": "individual", "language": "de", "lifecycle_status": "prospect",
            "marketing_consent": False, "credit_block": False, "blocked": False, "gender": "unspecified",
            "newsletter": False, "vat_registered": False, "version": 1,
            "created_at": now, "updated_at": now, "preferred_channel": "MAIL",
        },
    )
    db_session.commit()

    query = ListQuery(
        filters=[], limit=50, cursor=None,
        sort_fields=[SortField(api_name="contactNumber", column=Contact.contact_number, direction="asc", nullable=False)],
    )
    items, _next_cursor, _total, _total_is_estimate = contact_search_service.list_contacts(
        db_session, group_id=group_id, q=None, lifecycle_status=None, contact_type=None, language=None,
        canton=None, updated_since=None, query=query,
    )

    assert [c.contact_number for c in items] == ["K-GOOD"]
