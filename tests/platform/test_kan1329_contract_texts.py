"""KAN-1329 slice B: the Kaufvertrag's four legal texts in the standard-text library (Anto,
2026-12-22, option A; PRD-Sales FR-S-15) — the neutral samples in four languages, equal to the
migration's literals, one default per place, places of the contract alone, and the list a seller
picks one text of a place from."""

import datetime as dt
import importlib.util
from collections import Counter
from pathlib import Path

import pytest

from app.core.i18n import SwissLanguage
from app.platform.documents.models.standard_text import (
    StandardText,
    StandardTextAppliesTo,
    StandardTextScope,
    StandardTextSlot,
    StandardTextSource,
)
from app.platform.documents.services.contract_text_seed import CONTRACT_SEED_TEXTS
from app.platform.documents.services.standard_text import SHIPPED_SEED_TEXTS
from app.platform.documents.services.standard_text_placeholders import (
    TARGETS,
    render_body,
    sample_values,
    target_for,
    validate_body,
)
from app.platform.identity.models.standard_text_delegation import StandardTextCategory
from app.platform.public import list_standard_text_choices, render_standard_text
from tests.platform.test_standard_texts import _dealership, _seed

_DE, _FR, _IT, _EN = SwissLanguage.DE, SwissLanguage.FR, SwissLanguage.IT, SwissLanguage.EN
_LEGAL_SLOTS = (
    StandardTextSlot.WARRANTY,
    StandardTextSlot.PAYMENT,
    StandardTextSlot.TITLE_RETENTION,
    StandardTextSlot.GENERAL_TERMS,
)
_NO_WARRANTY, _TWELVE_MONTHS = "contract.warranty.without_warranty", "contract.warranty.twelve_months"
_MANUFACTURER = "contract.warranty.manufacturer"
_MIGRATION_PATH = (
    Path(__file__).resolve().parents[2] / "alembic" / "versions" / "platform" / "e7b3a91d5c28_kan1329_contract_texts.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("kan1329_contract_texts", _MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _choices(db, dealership, *, slot=StandardTextSlot.WARRANTY, language=_DE, values=None):
    return list_standard_text_choices(
        db,
        dealership_id=dealership.id,
        category=StandardTextCategory.DOCUMENT,
        applies_to=StandardTextAppliesTo.CONTRACT,
        slot=slot,
        language=language,
        values=values or {},
    )


def _own_line(db, dealership, code, body, *, active=True, is_default=False, seed=None):
    """The Betrieb's own German warranty line, or its override of a sample."""

    db.add(
        StandardText(
            dealership_id=dealership.id, scope=StandardTextScope.DEALERSHIP, code=code,
            category=StandardTextCategory.DOCUMENT, applies_to=StandardTextAppliesTo.CONTRACT,
            slot=StandardTextSlot.WARRANTY, language=_DE, title="Eigene", body=body, source=StandardTextSource.DEALER,
            overridden_from_id=seed.id if seed else None, overridden_seed_version=seed.version if seed else None,
            is_default=is_default, active=active,
            sort_order=seed.sort_order if seed else 10, version=1,
        )
    )
    db.commit()


# --- the samples ------------------------------------------------------------------


def test_the_migrations_literal_rows_are_the_application_declaration():
    migration = _load_migration()
    declared = [
        (seed.code, seed.slot.value, seed.sort_order, seed.is_default, language.value, seed.titles[language], seed.bodies[language])
        for seed in CONTRACT_SEED_TEXTS
        for language in SwissLanguage
    ]
    assert list(migration.SEED_ROWS) == declared
    assert migration._SLOTS == tuple(member.value for member in StandardTextSlot)
    # The migration writes these two as literals for every row.
    assert {(s.category.value, s.applies_to.value) for s in CONTRACT_SEED_TEXTS} == {("document", "contract")}


def test_the_seller_has_a_short_list_for_warranty_and_payment_and_the_two_others_are_one_text():
    assert Counter(seed.slot for seed in CONTRACT_SEED_TEXTS) == {
        StandardTextSlot.WARRANTY: 3,
        StandardTextSlot.PAYMENT: 3,
        StandardTextSlot.TITLE_RETENTION: 1,
        StandardTextSlot.GENERAL_TERMS: 1,
    }
    defaults = [seed.code for seed in CONTRACT_SEED_TEXTS if seed.is_default]
    assert defaults == [
        _NO_WARRANTY,
        "contract.payment.at_handover",
        "contract.title_retention.standard",
        "contract.general_terms.standard",
    ]
    assert len({seed.code for seed in SHIPPED_SEED_TEXTS}) == len(SHIPPED_SEED_TEXTS)


@pytest.mark.parametrize("seed", CONTRACT_SEED_TEXTS, ids=lambda seed: seed.code)
def test_every_sample_renders_in_four_languages_in_swiss_spelling(seed):
    target = target_for(seed.category, seed.applies_to)
    assert target is not None and seed.slot in target.slots
    for language in SwissLanguage:
        title, body = seed.titles[language], seed.bodies[language]
        assert title.strip() and body.strip()
        assert "ß" not in title + body
        validate_body(body, target)
        values = {**sample_values(language, today=dt.date(2026, 12, 25)), "dealership.name": "Garage Muster AG"}
        rendered = render_body(body, target=target, values=values)
        assert "{" not in rendered and "}" not in rendered


def test_the_reservation_of_ownership_is_one_sentence_naming_the_betrieb():
    (seed,) = (s for s in CONTRACT_SEED_TEXTS if s.slot == StandardTextSlot.TITLE_RETENTION)
    for language in SwissLanguage:
        assert seed.bodies[language].count(".") == 2  # the token's own dot and the full stop
        assert "{{dealership.name}}" in seed.bodies[language]


def test_the_four_places_are_the_contracts_alone():
    for target in TARGETS:
        legal = {slot for slot in target.slots if slot in _LEGAL_SLOTS}
        is_contract = target.category == StandardTextCategory.DOCUMENT and target.applies_to == StandardTextAppliesTo.CONTRACT
        assert legal == (set(_LEGAL_SLOTS) if is_contract else set())


# --- the list a user picks from ------------------------------------------------------


def test_the_list_is_the_slots_texts_in_order_with_the_one_default(db_session, standard_text_seeds):
    choices = _choices(db_session, _dealership(db_session))
    assert [c.code for c in choices] == [_NO_WARRANTY, _TWELVE_MONTHS, _MANUFACTURER]
    assert [c.is_default for c in choices] == [True, False, False]
    assert all(c.is_sample for c in choices)
    assert choices[1].titles == {
        _DE: "12 Monate Garantie",
        _FR: "12 mois de garantie",
        _IT: "12 mesi di garanzia",
        _EN: "12 months' warranty",
    }
    assert choices[0].text == "Das Fahrzeug wird ab Platz und ohne Garantie verkauft."


def test_the_betriebs_own_wording_replaces_the_sample_and_a_switched_off_line_leaves_the_list(
    db_session, standard_text_seeds
):
    dealership = _dealership(db_session)
    _own_line(
        db_session, dealership, _TWELVE_MONTHS, "Ein Jahr bei {{dealership.name}}.", seed=_seed(db_session, _TWELVE_MONTHS, _DE),
    )
    _own_line(
        db_session, dealership, _MANUFACTURER, "x", active=False, seed=_seed(db_session, _MANUFACTURER, _DE),
    )
    choices = {c.code: c for c in _choices(db_session, dealership)}
    assert list(choices) == [_NO_WARRANTY, _TWELVE_MONTHS]
    assert choices[_TWELVE_MONTHS].text == f"Ein Jahr bei {dealership.legal_name}."
    assert not choices[_TWELVE_MONTHS].is_sample and choices[_NO_WARRANTY].is_sample
    # Another Betrieb still has the samples.
    assert len(_choices(db_session, _dealership(db_session))) == 3


@pytest.mark.parametrize("language", list(SwissLanguage))
def test_a_line_reads_as_the_resolver_prints_it_by_code(db_session, standard_text_seeds, language):
    dealership = _dealership(db_session)
    # A line the Betrieb wrote in German only: every other language falls back to it.
    _own_line(
        db_session, dealership, "contract.warranty.own", "Garantie nach Absprache.",
    )
    choices = _choices(db_session, dealership, language=language)
    assert len(choices) == 4
    for choice in choices:
        printed = render_standard_text(
            db_session,
            dealership_id=dealership.id,
            category=StandardTextCategory.DOCUMENT,
            applies_to=StandardTextAppliesTo.CONTRACT,
            slot=StandardTextSlot.WARRANTY,
            language=language,
            values={},
            code=choice.code,
        )
        assert printed is not None
        assert (choice.text, choice.language) == (printed.text, printed.language)


def test_a_line_whose_placeholder_has_no_value_stays_in_the_list_without_wording(db_session, standard_text_seeds):
    dealership = _dealership(db_session)
    _own_line(
        db_session, dealership, "contract.warranty.own", "Auf den {{vehicle.make_model}}.", is_default=True,
    )
    choices = {c.code: c for c in _choices(db_session, dealership)}
    assert choices["contract.warranty.own"].text is None and choices["contract.warranty.own"].is_default
    assert choices[_NO_WARRANTY].text is not None and not choices[_NO_WARRANTY].is_default
    named = {c.code: c for c in _choices(db_session, dealership, values={"vehicle.make_model": "VW Golf"})}
    assert named["contract.warranty.own"].text == "Auf den VW Golf."
