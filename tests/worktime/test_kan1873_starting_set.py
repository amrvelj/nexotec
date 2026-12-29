"""KAN-1873 (FR-Z-15): the ten absence categories a Betrieb starts with: what they are, that they are
copied once ever, also under two first reads at once, and that untouched ones follow the Betrieb's
correspondence language."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.core.text_fold import fold_name
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.services.dealership_facts import DEALERSHIP_UPDATED_EVENT
from app.worktime.consumers import handle_dealership_updated_message
from app.worktime.models.category import WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.services.categories import list_categories
from app.worktime.services.locks import lock_settings
from app.worktime.services.starting_set import EDITION, SAMPLES, ensure_starting_set
from tests.postgres_only import ROW_LOCKS
from tests.worktime_support import PIKETT, Betrieb, headers_of

LIST = "absence-categories"


@pytest.fixture()
def betrieb(client, db_session):
    return Betrieb(client, db_session)


def _switches(row):
    return tuple(row[key] for key in ("countsAsWorkingTime", "takesHolidayDays", "needsApproval", "visibleToAll"))


def _set_language(betrieb, language: str) -> OutboxMessage:
    """As the manager does it; the fact it leaves."""

    betrieb.db.expire_all()
    version = betrieb.db.get(Dealership, betrieb.id).version
    answer = betrieb.client.patch(
        f"/v1/dealerships/{betrieb.id}", json={"defaultCorrespondenceLanguage": language},
        headers=headers_of(betrieb.id, manager=True, version=version, user_id=betrieb.boss_id),
    )
    assert answer.status_code == 200, answer.text
    return betrieb.db.scalars(
        select(OutboxMessage)
        .where(OutboxMessage.event_type == DEALERSHIP_UPDATED_EVENT, OutboxMessage.aggregate_id == betrieb.id)
        .order_by(OutboxMessage.id.desc())
    ).first()


def _consume(betrieb, fact) -> None:
    betrieb.db.expire_all()
    handle_dealership_updated_message(betrieb.db, fact)
    betrieb.db.commit()


def _names(betrieb) -> dict[str, str]:
    betrieb.db.expire_all()
    rows = list_categories(betrieb.db, dealership_id=betrieb.id, include_inactive=True)
    return {row.seed_code: row.name for row in rows if row.seed_code}


# --- the copy ------------------------------------------------------------------------------------


def test_the_first_read_shows_the_ten_kinds_with_their_switches(betrieb):
    items = betrieb.call("GET", LIST)["items"]
    yes, no = True, False
    assert [(row["name"], row["colour"], _switches(row)) for row in items] == [
        ("Ferien", "green", (yes, yes, yes, yes)),
        ("Krankheit", "red", (yes, no, no, no)),
        ("Unfall", "red", (yes, no, no, no)),
        ("Berufsschule", "blue", (yes, no, no, yes)),
        ("Kurs / Weiterbildung", "cyan", (yes, no, yes, yes)),
        ("Militär / Zivilschutz", "grey", (yes, no, no, yes)),
        ("Kompensation (Überzeit)", "yellow", (no, no, yes, yes)),
        ("Unbezahlter Urlaub", "grey", (no, no, yes, yes)),
        ("Mutterschaft / Vaterschaft", "grey", (yes, no, no, yes)),
        ("Arzt / Behörde", "grey", (yes, no, no, no)),
    ]
    assert {(row["isSample"], row["isActive"], row["inUse"], row["version"]) for row in items} == {(yes, yes, no, 1)}
    assert items[0]["nameTranslations"] == {"en": "Holidays", "fr": "Vacances", "it": "Vacanze"}
    assert [row["sortOrder"] for row in items] == list(range(1, 11))
    # Kept, not made up on each read.
    assert betrieb.call("GET", LIST)["items"] == items

    marker = betrieb.db.scalars(select(WorktimeStartingSet)).one()
    assert (marker.tenant_id, marker.edition) == (betrieb.id, EDITION)
    [copied] = betrieb.audits("worktime_starting_set")
    assert (copied.action, copied.entity_id, copied.actor_id) == ("starting_set_copied", marker.id, None)
    assert (copied.after["language"], len(copied.after["absenceCategories"])) == ("de", 10)


def test_the_names_are_in_the_betriebs_language(betrieb):
    _set_language(betrieb, "it")
    first = betrieb.call("GET", LIST)["items"][0]
    assert (first["name"], first["nameTranslations"]) == (
        "Vacanze", {"de": "Ferien", "en": "Holidays", "fr": "Vacances"}
    )


def test_a_deleted_sample_never_returns_and_an_emptied_list_stays_empty(betrieb):
    for row in betrieb.call("GET", LIST)["items"]:
        betrieb.call("DELETE", f"{LIST}/{row['id']}", version=1, status=204)
    assert betrieb.call("GET", LIST)["items"] == []
    assert not ensure_starting_set(betrieb.db, dealership_id=betrieb.id)


def test_a_first_write_brings_the_set_before_its_own_entry(client, db_session, betrieb):
    betrieb.refused("POST", LIST, {**PIKETT, "name": "ferien"}, 409, "worktime_category_name_taken")
    betrieb.call("POST", LIST, PIKETT, status=201)
    assert [row["name"] for row in betrieb.call("GET", LIST)["items"]][::10] == ["Ferien", PIKETT["name"]]
    # Each Betrieb its own.
    assert len(Betrieb(client, db_session).call("GET", LIST)["items"]) == 10


def test_no_name_stands_for_two_samples_in_any_language():
    """Else a change of language would run into the unique name while it renames one after the other."""

    bearers: dict[str, set[str]] = {}
    for sample in SAMPLES:
        assert set(sample.names) == set(SwissLanguage)
        for name in sample.names.values():
            bearers.setdefault(fold_name(name), set()).add(sample.code)
    assert {name: codes for name, codes in bearers.items() if len(codes) > 1} == {}


@ROW_LOCKS
def test_two_first_reads_copy_once(client, db_session, engine, betrieb):
    """Both found no marker; the second waits for the first and then finds it."""

    new_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def second() -> tuple[bool, int]:
        with new_session() as db:
            copied = ensure_starting_set(db, dealership_id=betrieb.id)
            db.commit()
            return copied, len(list_categories(db, dealership_id=betrieb.id, include_inactive=True))

    with ThreadPoolExecutor(max_workers=1) as pool:
        with new_session() as db:
            lock_settings(db, betrieb.id)
            waiting = pool.submit(second)
            with pytest.raises(TimeoutError):  # past the unlocked look, held by the lock
                waiting.result(timeout=1)
            assert ensure_starting_set(db, dealership_id=betrieb.id)
            db.commit()
        assert waiting.result(timeout=20) == (False, 10)
    for model in (WorktimeStartingSet, WorktimeAbsenceCategory):
        assert db_session.scalar(select(func.count()).select_from(model)) == (1 if model is WorktimeStartingSet else 10)


@ROW_LOCKS
def test_the_copy_takes_the_language_as_it_stands_not_as_the_request_first_read_it(engine, betrieb):
    """The language's fact may be consumed before the copy and then renames nothing."""

    new_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with new_session() as db:
        early = db.get(Dealership, betrieb.id)
        assert early.default_correspondence_language == SwissLanguage.DE
        _consume(betrieb, _set_language(betrieb, "fr"))
        assert ensure_starting_set(db, dealership_id=betrieb.id)
        db.commit()
    assert _names(betrieb)["holidays"] == "Vacances"


# --- the language changes ------------------------------------------------------------------------


def test_untouched_samples_follow_the_language_and_the_betriebs_own_do_not(betrieb):
    items = {row["name"]: row for row in betrieb.call("GET", LIST)["items"]}
    betrieb.call("POST", f"{LIST}/{items['Ferien']['id']}/confirmation", version=1)
    own = betrieb.call("POST", LIST, PIKETT, status=201)

    fact = _set_language(betrieb, "fr")
    _consume(betrieb, fact)

    assert _names(betrieb) == {
        sample.code: "Ferien" if sample.code == "holidays" else sample.names[SwissLanguage.FR] for sample in SAMPLES
    }
    after = {row["id"]: row for row in betrieb.call("GET", LIST)["items"]}
    sickness = after[items["Krankheit"]["id"]]
    assert (sickness["name"], sickness["version"], sickness["isSample"]) == ("Maladie", 2, True)
    assert sickness["nameTranslations"] == {"de": "Krankheit", "en": "Sickness", "it": "Malattia"}
    assert after[own["id"]] == own
    renamed = betrieb.audits("worktime_starting_set")[-1]
    assert (renamed.action, renamed.actor_id, renamed.after["sourceEventId"]) == ("starting_set_renamed", None, str(fact.id))
    assert (renamed.after["language"], len(renamed.after["absenceCategories"]), renamed.after["skipped"]) == ("fr", 9, [])

    # Again: nothing left to rename.
    _consume(betrieb, fact)
    assert len(betrieb.audits("worktime_starting_set")) == 2
    # And back.
    _consume(betrieb, _set_language(betrieb, "de"))
    assert _names(betrieb)["sickness"] == "Krankheit"


def test_a_sample_whose_new_name_the_betrieb_uses_keeps_its_own(betrieb):
    betrieb.call("POST", LIST, {**PIKETT, "name": "MALADIE"}, status=201)
    _consume(betrieb, _set_language(betrieb, "fr"))
    names = _names(betrieb)
    assert (names["sickness"], names["accident"]) == ("Krankheit", "Accident")
    assert betrieb.audits("worktime_starting_set")[-1].after["skipped"] == ["sickness"]


def test_a_change_of_language_that_renames_nothing_says_so(betrieb):
    for row in betrieb.call("GET", LIST)["items"]:
        if row["name"] != "Krankheit":
            betrieb.call("POST", f"{LIST}/{row['id']}/confirmation", version=1)
    betrieb.call("POST", LIST, {**PIKETT, "name": "Maladie"}, status=201)
    _consume(betrieb, _set_language(betrieb, "fr"))
    assert _names(betrieb)["sickness"] == "Krankheit"
    said = betrieb.audits("worktime_starting_set")[-1]
    assert (said.action, said.after["absenceCategories"], said.after["skipped"]) == ("starting_set_renamed", [], ["sickness"])


def test_another_change_and_a_betrieb_without_the_set_rename_nothing(betrieb):
    before_the_set = _set_language(betrieb, "fr")
    _consume(betrieb, before_the_set)
    assert betrieb.audits("worktime_starting_set") == []
    betrieb.call("GET", LIST)
    _set_language(betrieb, "it")
    website = OutboxMessage(
        id=uuid.uuid4(), event_type=DEALERSHIP_UPDATED_EVENT, tenant_id=betrieb.id, payload={"changedFields": ["website"]}
    )
    handle_dealership_updated_message(betrieb.db, website)
    assert _names(betrieb)["holidays"] == "Vacances"
