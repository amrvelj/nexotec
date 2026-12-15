"""KAN-828 PR-2 (ADR-365): rotating the key behind every `EncryptedString` column.

While a rotation runs the replaced key is `tax_id_encryption_key_previous`: values still read,
the UID search still finds its contact and the nightly drift check stays quiet. The rotation
(`app/core/key_rotation.py`, run by `scripts/rotate_encryption_key.py` through each owning
context's `public`) moves every value and search key to the current key without touching a
business field; once it reports nothing left, the previous key is unset and a value it missed
is a drift finding again."""

import uuid

import pytest
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Text, select, type_coerce, update
from sqlalchemy.orm import sessionmaker

from app.contact import reconciliation as contact_reconciliation
from app.contact.models.contact import Contact, ContactType, Language
from app.contact.public import rotate_encryption_key as rotate_contact
from app.core import blind_index, key_rotation, types
from app.core.blind_index import uid_search_key, uid_search_keys
from app.core.config import get_settings
from app.core.reconciliation import ReconciliationAlarm
from app.integration import reconciliation as integration_reconciliation
from app.platform import reconciliation as platform_reconciliation
from scripts import rotate_encryption_key as script

UID = "CHE-116.281.710"
KEY_A = Fernet.generate_key().decode()
KEY_B = Fernet.generate_key().decode()


def _clear_key_caches() -> None:
    """Only the key-derived caches. Never `get_settings.cache_clear()`: modules that read
    `get_settings()` at import keep the old object, so a later test on the same worker would patch
    a settings object they never read (KAN-1166, KAN-1165)."""
    types._fernet.cache_clear()
    blind_index._search_key_secrets.cache_clear()


@pytest.fixture
def keys(monkeypatch):
    """`keys(current, previous)` sets the configured keys as a deploy would, on the one cached
    settings object every module reads; monkeypatch puts the deployed values back afterwards."""
    settings = get_settings()

    def use(current: str, previous: str | None = None) -> None:
        monkeypatch.setattr(settings, "tax_id_encryption_key", current)
        monkeypatch.setattr(settings, "tax_id_encryption_key_previous", previous)
        _clear_key_caches()

    yield use
    _clear_key_caches()  # runs before monkeypatch restores the keys; the caches re-read them lazily


def _contact(db_session, number: str, tax_id: str | None = UID) -> Contact:
    contact = Contact(
        group_id=uuid.uuid4(), contact_number=number, contact_type=ContactType.BUSINESS, language=Language.DE,
        company_name=f"Garage {number} AG", tax_id=tax_id,
    )
    db_session.add(contact)
    db_session.commit()
    return contact


def _stored(db_session, contact_id: uuid.UUID):
    db_session.expire_all()
    return db_session.execute(
        select(
            type_coerce(Contact.tax_id, Text()), Contact.tax_id_search_key, Contact.version, Contact.updated_at
        ).where(Contact.id == contact_id)
    ).one()


def _opens_under(key: str, ciphertext: str) -> str:
    return Fernet(key.encode()).decrypt(ciphertext.encode()).decode()


def _search_key_under(key: str, keys) -> str | None:
    keys(key)
    return uid_search_key(UID)


def _mid_rotation(db_session, keys, number: str = "K-1") -> Contact:
    """A contact written under key A, read after the deploy that made B current and A previous."""

    keys(KEY_A)
    contact = _contact(db_session, number)
    keys(KEY_B, KEY_A)
    return contact


def test_a_value_under_the_previous_key_still_reads_and_new_writes_use_the_current(db_session, keys):
    contact = _mid_rotation(db_session, keys)
    db_session.expire_all()

    assert db_session.get(Contact, contact.id).tax_id == UID
    fresh = _contact(db_session, "K-2")
    ciphertext, search_key, _version, _updated = _stored(db_session, fresh.id)
    assert _opens_under(KEY_B, ciphertext) == UID
    assert search_key == uid_search_keys(UID)[0]


def test_without_the_previous_key_a_value_under_it_does_not_read(db_session, keys):
    keys(KEY_A)
    contact = _contact(db_session, "K-1")
    keys(KEY_B)
    db_session.expire_all()

    with pytest.raises(InvalidToken):
        db_session.get(Contact, contact.id).tax_id  # noqa: B018 — the load is the assertion


def test_the_uid_search_keys_are_the_current_then_the_previous(keys):
    under_a = _search_key_under(KEY_A, keys)
    under_b = _search_key_under(KEY_B, keys)

    keys(KEY_B, KEY_A)
    assert uid_search_keys(UID) == (under_b, under_a)
    assert uid_search_key(UID) == under_b
    assert uid_search_keys("kein UID") == ()
    keys(KEY_B)
    assert uid_search_keys(UID) == (under_b,)


def test_the_search_finds_a_contact_the_rotation_has_not_reached(client, db_session, keys):
    from tests.contact.test_kan819_contact_search_by_uid import _business, _dealer, _search

    dealer_id = _dealer(client)
    keys(KEY_A)
    _business(client, dealer_id, company="Garage Alt AG", tax_id=UID)
    keys(KEY_B, KEY_A)

    assert _search(client, dealer_id, "CHE116281710") == ["Garage Alt AG"]

    keys(KEY_B)  # the previous key unset before the rotation ran: the search can no longer find it
    assert _search(client, dealer_id, "CHE116281710") == []


def test_the_drift_check_is_quiet_mid_rotation_and_names_what_the_rotation_missed(db_session, keys):
    contact = _mid_rotation(db_session, keys)

    run = contact_reconciliation.run_encryption_drift(db_session)
    assert run.orphans_found == 0, "a value and search key under the previous key are accepted while it is set"

    keys(KEY_B)
    with pytest.raises(ReconciliationAlarm) as raised:
        contact_reconciliation.run_encryption_drift(db_session)
    assert {orphan.source_row_id for orphan in raised.value.orphans} == {contact.id}


def test_the_rotation_moves_value_and_search_key_and_touches_no_business_field(db_session, keys):
    contact = _mid_rotation(db_session, keys)
    untouched = _contact(db_session, "K-2", tax_id=None)
    before = _stored(db_session, contact.id)

    [report] = rotate_contact(db_session, batch_size=1)

    assert (report.label, report.rotated, report.already_current, report.undecryptable) == ("contact.tax_id", 1, 0, 0)
    ciphertext, search_key, version, updated_at = _stored(db_session, contact.id)
    assert ciphertext != before[0]
    assert _opens_under(KEY_B, ciphertext) == UID
    assert search_key == uid_search_keys(UID)[0] != before[1]
    assert (version, updated_at) == (before[2], before[3]), "no version bump, no updated_at move"
    assert _stored(db_session, untouched.id)[0] is None

    keys(KEY_B)  # the previous key unset: everything still reads and the check is clean
    db_session.expire_all()
    assert db_session.get(Contact, contact.id).tax_id == UID
    assert contact_reconciliation.run_encryption_drift(db_session).orphans_found == 0


def test_a_second_run_finds_nothing_to_do(db_session, keys):
    contact = _mid_rotation(db_session, keys)
    rotate_contact(db_session)
    after_first = _stored(db_session, contact.id)

    [report] = rotate_contact(db_session)

    assert (report.rotated, report.search_keys_rewritten, report.already_current) == (0, 0, 1)
    assert _stored(db_session, contact.id) == after_first


def test_a_dry_run_counts_and_writes_nothing(db_session, keys):
    contact = _mid_rotation(db_session, keys)
    before = _stored(db_session, contact.id)

    [report] = rotate_contact(db_session, dry_run=True)

    assert report.rotated == 1
    assert _stored(db_session, contact.id) == before


def test_a_value_already_current_with_the_previous_search_key_gets_its_search_key_alone(db_session, keys):
    previous_search_key = _search_key_under(KEY_A, keys)
    keys(KEY_B, KEY_A)
    contact = _contact(db_session, "K-1")
    db_session.execute(update(Contact).where(Contact.id == contact.id).values(tax_id_search_key=previous_search_key))
    db_session.commit()
    ciphertext, _key, version, updated_at = _stored(db_session, contact.id)

    [report] = rotate_contact(db_session)

    assert (report.rotated, report.search_keys_rewritten) == (0, 1)
    assert _stored(db_session, contact.id) == (ciphertext, uid_search_keys(UID)[0], version, updated_at)


def test_a_value_no_key_opens_is_counted_and_left(db_session, keys):
    contact = _mid_rotation(db_session, keys)
    foreign = Fernet(Fernet.generate_key()).encrypt(UID.encode()).decode()
    db_session.execute(update(Contact).where(Contact.id == contact.id).values(tax_id=type_coerce(foreign, Text())))
    db_session.commit()

    [report] = rotate_contact(db_session)

    assert (report.rotated, report.undecryptable) == (0, 1)
    assert _stored(db_session, contact.id)[0] == foreign


def test_a_row_a_user_changed_meanwhile_is_skipped_not_overwritten(db_session, engine, keys, monkeypatch):
    contact = _mid_rotation(db_session, keys)
    real_decrypt = key_rotation._decrypt

    def user_edits_first(ciphertext: str) -> str | None:
        plain = real_decrypt(ciphertext)
        with sessionmaker(bind=engine)() as other:
            other.get(Contact, contact.id).tax_id = "CHE-109.322.551"
            other.commit()
        return plain

    monkeypatch.setattr(key_rotation, "_decrypt", user_edits_first)
    [report] = rotate_contact(db_session)

    assert (report.rotated, report.changed_meanwhile) == (0, 1)
    db_session.expire_all()
    assert db_session.get(Contact, contact.id).tax_id == "CHE-109.322.551", "the user's write stands"


def test_the_batches_cover_every_row(db_session, keys):
    contacts = [_mid_rotation(db_session, keys, f"K-{i}") for i in range(5)]

    [report] = rotate_contact(db_session, batch_size=2)

    assert report.rotated == 5
    assert all(_opens_under(KEY_B, _stored(db_session, c.id)[0]) == UID for c in contacts)


def test_the_script_runs_every_context_and_exits_by_what_is_left(db_session, engine, keys, capsys):
    _mid_rotation(db_session, keys)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    dry = script.rotate(commit=False, session_factory=factory)
    assert script.outstanding(dry, committed=False)
    labels = {r.label for r in dry}
    expected = {
        f"{column.table}.{column.value.key}"
        for module in (contact_reconciliation, platform_reconciliation, integration_reconciliation)
        for column in module.ENCRYPTED_COLUMNS
    }
    assert labels == expected, "the script moves exactly the columns the drift check samples"

    done = script.rotate(commit=True, session_factory=factory)
    assert not script.outstanding(done, committed=True)
    again = script.rotate(commit=False, session_factory=factory)
    assert not script.outstanding(again, committed=False)
    report = script.render(again, committed=False, previous_set=True)
    assert "contact.tax_id: to rotate 0" in report
    assert UID not in report and KEY_A not in report and KEY_B not in report


def test_an_empty_current_key_fails_and_never_falls_back_to_the_previous(db_session, keys):
    """Writes must never quietly go to the replaced key: the current key is always the first."""

    keys("", KEY_A)

    with pytest.raises(ValueError):
        types._fernet()
    with pytest.raises(ValueError):
        uid_search_key(UID)
