"""KAN-985: a planner list's names, and a workplace's name at its location,
are unique ignoring case on every database. The check compared the
database's `lower(name)` with Python's `name.lower()`: two foldings that
disagree — on a database whose ctype is `C` for every letter beyond ASCII,
and on every database for the same letter written composed («Ü») or
decomposed («U» + U+0308), which look alike on screen. The application now
folds both sides itself (`app.core.text_fold.fold_name`: whitespace
collapsed, NFC, case folded), as Parts' lists do (ADR-262 (1))."""

import unicodedata

import pytest

from app.core.text_fold import fold_name
from app.planning.services import lists
from tests.planning.test_kan808_resources_api import (  # noqa: F401 — the fixture
    _base,
    _post,
    _reason,
    _seat,
    _workplace,
    betrieb,
)

DECOMPOSED_UPPER = unicodedata.normalize("NFD", "BÜHNE")  # «BU» + U+0308 + «HNE»: reads «BÜHNE»


def test_the_fold_is_composed_and_case_folded():
    assert DECOMPOSED_UPPER != "BÜHNE", "the test needs the decomposed spelling"
    assert fold_name(DECOMPOSED_UPPER) == fold_name("Bühne") == fold_name("  bühne ") == "bühne"
    assert fold_name("Öl") != fold_name("Ol"), "an accent still tells two names apart"
    assert fold_name("STRASSE") == fold_name("Straße"), "case folding, not lower(): ß is ss"


@pytest.mark.parametrize("path", ["workplace-types", "technician-types", "qualifications"])
def test_a_list_name_is_taken_whatever_the_spelling_of_its_letters(client, db_session, betrieb, path):  # noqa: F811
    dealership_id, boss = betrieb
    base = _base(dealership_id)
    _post(client, f"{base}/{path}", {"name": "Bühne"}, boss)

    taken = client.post(f"{base}/{path}", json={"name": DECOMPOSED_UPPER}, headers=boss)

    assert _reason(taken) == (409, "planning_list_entry_name_taken")
    assert len(client.get(f"{base}/{path}", headers=boss).json()["items"]) == 1


def test_a_rename_to_another_entrys_name_is_refused_and_its_own_name_in_another_case_is_not(
    client, db_session, betrieb  # noqa: F811
):
    dealership_id, boss = betrieb
    base = _base(dealership_id)
    _post(client, f"{base}/workplace-types", {"name": "Bühne"}, boss)
    other = _post(client, f"{base}/workplace-types", {"name": "Waschplatz"}, boss)

    taken = client.patch(
        f"{base}/workplace-types/{other['id']}", json={"name": DECOMPOSED_UPPER}, headers={**boss, "If-Match": "1"}
    )
    assert _reason(taken) == (409, "planning_list_entry_name_taken")
    own = client.patch(
        f"{base}/workplace-types/{other['id']}", json={"name": "WASCHPLATZ"}, headers={**boss, "If-Match": "1"}
    )
    assert own.status_code == 200, own.text


def test_a_workplace_name_is_taken_at_its_location_whatever_the_spelling(client, db_session, betrieb):  # noqa: F811
    dealership_id, boss = betrieb
    _workplace(client, db_session, dealership_id, boss, name="Bühne 1")

    taken = client.post(
        f"{_base(dealership_id)}/resources",
        json={"kind": "workplace", "name": unicodedata.normalize("NFD", "BÜHNE 1"), "locationId": str(_seat(db_session, dealership_id))},
        headers=boss,
    )

    assert _reason(taken) == (409, "planning_workplace_name_taken")


def test_name_taken_is_the_one_check_the_starting_sets_use(db_session, betrieb):  # noqa: F811
    dealership_id, _ = betrieb
    db_session.add(lists.WORKPLACE_TYPES.model(tenant_id=dealership_id, name="Bühne", sort_order=0))
    db_session.flush()

    assert lists.name_taken(db_session, lists.WORKPLACE_TYPES, dealership_id, DECOMPOSED_UPPER)
    assert not lists.name_taken(db_session, lists.WORKPLACE_TYPES, dealership_id, "Buhne")
