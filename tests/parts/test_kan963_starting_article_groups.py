"""KAN-963 (rulings 213 and 219, check 209): a Betrieb that first holds Aftersales gets
Nexotec's seven article groups — names only — once ever, with «Ersatzteile» as the default a
new article proposes.

Each test starts from Platform's real fact (`set_entitlements`) and delivers it through the
worker's own registration. Pinned: the seven names in Anto's order, in four languages, no
markup and no tick; the default; a redelivery, a re-grant and a restatement copy nothing, so
a group the Betrieb renamed or deleted never comes back; a Betrieb that got its units before
the groups existed gets the groups from the restated fact; the Betrieb's own default is never
overridden; a group of the Betrieb's own named «Ersatzteile» becomes the default; the default
moves, and is deleted only after it moved — or as the last group. The engine both sets share
is pinned for the units in `test_kan963_starting_units.py`."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError
from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.core.text_fold import fold_name
from app.parts.models.master_data import NAME_LENGTH, ArticleGroup
from app.parts.models.starting_set import StartingSet
from app.parts.services import master_data as lists
from app.parts.services import starting_article_groups as groups
from app.platform.organisation.services.entitlement_facts import restate_module_granted
from tests.parts.test_kan963_starting_units import _aftersales, _betrieb, _grant, _transport, _units

# Ruling 219, in Anto's order.
ANTO_GROUPS = [
    "Ersatzteile",
    "Verschleissteile",
    "Reifen und Räder",
    "Öle und Flüssigkeiten",
    "Batterien und Elektrik",
    "Zubehör",
    "Kleinmaterial",
]


def _groups(db, dealership_id) -> list[ArticleGroup]:
    db.expire_all()
    return list(
        db.scalars(
            select(ArticleGroup).where(ArticleGroup.tenant_id == dealership_id).order_by(ArticleGroup.sort_order)
        )
    )


def _markers(db, dealership_id) -> list[str]:
    return sorted(db.scalars(select(StartingSet.set_code).where(StartingSet.tenant_id == dealership_id)))


def _default(db, dealership_id) -> str | None:
    db.expire_all()
    group = lists.default_article_group(db, dealership_id=dealership_id)
    return group.name if group is not None else None


def _restated(db, dealership_id) -> OutboxMessage:
    """Platform's restatement of the grant (the script's write); returns this Betrieb's fact."""

    before = set(db.scalars(select(OutboxMessage.id)))
    restate_module_granted(db, module=ModuleCode.AFTERSALES)
    db.commit()
    [restated] = [
        message
        for message in db.scalars(select(OutboxMessage).where(OutboxMessage.tenant_id == dealership_id))
        if message.id not in before
    ]
    return restated


def _copied(client, db_session, engine, *, language: SwissLanguage = SwissLanguage.DE):
    dealership = _betrieb(client, db_session, language=language)
    message = _aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES}))
    _transport(engine).deliver(message)
    return dealership, message


# --- the content -------------------------------------------------------------------------------


def test_the_set_is_antos_seven_groups_in_four_languages_with_stable_codes():
    assert [seed.names[SwissLanguage.DE] for seed in groups.GROUPS_OF_THE_SET] == ANTO_GROUPS
    codes = [seed.code for seed in groups.GROUPS_OF_THE_SET]
    assert len(set(codes)) == len(codes) and all(code.startswith("article_group.") for code in codes)
    assert groups.GROUPS_OF_THE_SET[0].code == groups.DEFAULT_CODE
    for seed in groups.GROUPS_OF_THE_SET:
        assert set(seed.names) == set(SwissLanguage)
        assert all(name == " ".join(name.split()) and 0 < len(name) <= NAME_LENGTH for name in seed.names.values())
    for language in SwissLanguage:
        names = [fold_name(seed.names[language]) for seed in groups.GROUPS_OF_THE_SET]
        assert len(set(names)) == len(names), f"two groups share a name in {language.value}"


def test_ruling_219_nexotec_ships_the_names_only():
    for seed in groups.GROUPS_OF_THE_SET:
        assert dict(seed.fields) == {}


# --- the copy (check 209) ------------------------------------------------------------------------


@pytest.mark.parametrize("language", [SwissLanguage.DE, SwissLanguage.FR])
def test_check_209_the_copy_brings_seven_groups_and_ersatzteile_is_the_default(client, db_session, engine, language):
    dealership, message = _copied(client, db_session, engine, language=language)

    rows = _groups(db_session, dealership.id)
    assert [(row.seed_code, row.name) for row in rows] == [
        (seed.code, seed.names[language]) for seed in groups.GROUPS_OF_THE_SET
    ]
    for row, seed in zip(rows, groups.GROUPS_OF_THE_SET, strict=True):
        assert row.name_translations == {lang.value: name for lang, name in seed.names.items() if lang != language}
        # Names only: no markup, no tick.
        assert (row.markup_percent, row.may_add_without_asking, row.pairwise) == (None, False, False)
        assert row.version == 1 and row.created_by is None and row.is_sample is True
    assert [row.seed_code for row in rows if row.is_default] == [groups.DEFAULT_CODE]
    assert _markers(db_session, dealership.id) == ["article_groups", "units"]
    marker = db_session.scalars(
        select(StartingSet).where(StartingSet.tenant_id == dealership.id, StartingSet.set_code == "article_groups")
    ).one()
    assert (marker.edition, marker.source_event_id) == (groups.EDITION, message.id)


def test_the_copy_is_audited_once_as_the_systems_and_names_the_default(client, db_session, engine):
    dealership, message = _copied(client, db_session, engine)

    rows = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.tenant_id == dealership.id,
            AuditEvent.entity_type == "parts_starting_set",
            AuditEvent.action == "starting_set_copied",
        )
    ).all()
    [row] = [row for row in rows if row.after["set"] == "article_groups"]
    assert row.actor_id is None
    assert (row.after["edition"], row.after["language"]) == (groups.EDITION, "de")
    assert row.after["sourceEventId"] == str(message.id)
    assert [entry["seedCode"] for entry in row.after["articleGroups"]] == [s.code for s in groups.GROUPS_OF_THE_SET]
    assert row.after["skipped"] == []
    [default] = [g for g in _groups(db_session, dealership.id) if g.is_default]
    assert row.after["defaultArticleGroupId"] == str(default.id)


def test_check_209_a_group_renamed_or_deleted_does_not_come_back(client, db_session, engine):
    """The Betrieb renames «Zubehör» and deletes «Kleinmaterial»; a redelivery, a re-grant and
    a restatement of the fact bring neither back."""

    dealership, message = _copied(client, db_session, engine)
    by_name = {group.name: group for group in _groups(db_session, dealership.id)}
    lists.change_entry(
        db_session,
        lists.ARTICLE_GROUPS,
        dealership_id=dealership.id,
        entry_id=by_name["Zubehör"].id,
        expected_version=1,
        actor_id=uuid.uuid4(),
        changes={"name": "Zubehör und Tuning"},
    )
    lists.delete_entry(
        db_session,
        lists.ARTICLE_GROUPS,
        dealership_id=dealership.id,
        entry_id=by_name["Kleinmaterial"].id,
        expected_version=1,
        actor_id=uuid.uuid4(),
    )
    db_session.commit()
    transport = _transport(engine)

    transport.deliver(message)
    _grant(db_session, dealership, set())
    for again in _grant(db_session, dealership, {ModuleCode.AFTERSALES}):
        transport.deliver(again)
    restated = _restated(db_session, dealership.id)
    transport.deliver(restated)

    names = [group.name for group in _groups(db_session, dealership.id)]
    assert names == [*ANTO_GROUPS[:5], "Zubehör und Tuning"]
    assert _markers(db_session, dealership.id) == ["article_groups", "units"]


def test_a_betrieb_that_got_its_units_before_the_groups_existed_gets_the_groups_from_the_restated_fact(
    client, db_session, engine
):
    """«A Betrieb that already holds Aftersales gets the set the same way as the units»: its
    units' marker stands, the groups' does not."""

    dealership, _message = _copied(client, db_session, engine)
    # As it was before this set existed: units copied, no group, no groups' marker.
    db_session.query(ArticleGroup).filter(ArticleGroup.tenant_id == dealership.id).delete()
    db_session.query(StartingSet).filter(
        StartingSet.tenant_id == dealership.id, StartingSet.set_code == "article_groups"
    ).delete()
    db_session.commit()
    units_before = [unit.name for unit in _units(db_session, dealership.id)]

    restated = _restated(db_session, dealership.id)
    _transport(engine).deliver(restated)

    assert [group.name for group in _groups(db_session, dealership.id)] == ANTO_GROUPS
    assert _default(db_session, dealership.id) == "Ersatzteile"
    assert [unit.name for unit in _units(db_session, dealership.id)] == units_before


def test_the_switch_parts_alone_copies_no_group(client, db_session, engine):
    dealership = _betrieb(client, db_session)
    transport = _transport(engine)
    for message in _grant(db_session, dealership, {ModuleCode.PARTS}):
        transport.deliver(message)

    assert _groups(db_session, dealership.id) == [] and _markers(db_session, dealership.id) == []


# --- the Betrieb's own groups and the default ----------------------------------------------------


def _own_group(db, dealership_id, name: str, **fields) -> ArticleGroup:
    group = lists.create_entry(
        db, lists.ARTICLE_GROUPS, dealership_id=dealership_id, actor_id=uuid.uuid4(), name=name, **fields
    )
    db.commit()
    return group


def test_a_default_that_only_happened_gives_way_to_ersatzteile(client, db_session, engine):
    """Check 209: switching Aftersales on brings «Ersatzteile» as the default. A group the
    manager created before the copy ran (between the grant and the worker) became the default
    only because it was the first; that is no choice, and it gives way."""

    dealership = _betrieb(client, db_session)
    own = _own_group(db_session, dealership.id, "Bremsen")
    assert (own.is_default, own.default_chosen) == (True, False)  # the first group of a Betrieb

    _transport(engine).deliver(_aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES})))

    assert [group.name for group in _groups(db_session, dealership.id)] == ["Bremsen", *ANTO_GROUPS]
    assert _default(db_session, dealership.id) == "Ersatzteile"
    db_session.refresh(own)
    assert (own.is_default, own.version) == (False, 2)
    moved_away = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == own.id, AuditEvent.action == "default_moved_away")
    ).one()
    assert moved_away.actor_id is None


def test_the_default_the_manager_chose_is_never_overridden_by_the_copy(client, db_session, engine):
    dealership = _betrieb(client, db_session)
    _own_group(db_session, dealership.id, "Bremsen")
    chosen = _own_group(db_session, dealership.id, "Öl")
    lists.make_default(
        db_session, dealership_id=dealership.id, entry_id=chosen.id, expected_version=1, actor_id=uuid.uuid4()
    )
    db_session.commit()

    _transport(engine).deliver(_aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES})))

    assert _default(db_session, dealership.id) == "Öl"


def test_a_group_of_the_betriebs_own_named_ersatzteile_is_left_alone_and_becomes_the_default(
    client, db_session, engine
):
    """A name the Betrieb already uses is skipped — its own group, markup and all, is never
    given a seed code. Without a default of the Betrieb's own, that group is the default."""

    dealership = _betrieb(client, db_session)
    first = _own_group(db_session, dealership.id, "Bremsen")
    own = _own_group(db_session, dealership.id, "ERSATZTEILE", markup_percent="35")
    assert (first.is_default, first.default_chosen) == (True, False)  # the first, not chosen

    _transport(engine).deliver(_aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES})))

    rows = _groups(db_session, dealership.id)
    assert [group.name for group in rows] == ["Bremsen", "ERSATZTEILE", *ANTO_GROUPS[1:]]
    db_session.refresh(own)
    assert (own.seed_code, own.is_sample, str(own.markup_percent), own.is_default) == (None, False, "35.00", True)
    assert own.version == 2
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == own.id, AuditEvent.action == "make_default")
    ).one()
    assert audit.actor_id is None and (audit.before["isDefault"], audit.after["isDefault"]) == (False, True)
    assert audit.after["defaultChosen"] is False
    db_session.refresh(first)
    assert first.is_default is False


def test_the_first_group_of_a_betrieb_without_groups_is_its_default(client, db_session, engine):
    """«A default article group always exists while there are groups» (section 10) — also for
    a Betrieb that deleted every group and starts again."""

    dealership, _message = _copied(client, db_session, engine)
    for group in sorted(_groups(db_session, dealership.id), key=lambda g: g.is_default):
        # The default goes last: it is deleted only after another one is the default, or alone.
        lists.delete_entry(
            db_session,
            lists.ARTICLE_GROUPS,
            dealership_id=dealership.id,
            entry_id=group.id,
            expected_version=group.version,
            actor_id=uuid.uuid4(),
        )
    db_session.commit()
    assert _groups(db_session, dealership.id) == []

    first = _own_group(db_session, dealership.id, "Teile")
    second = _own_group(db_session, dealership.id, "Öl")

    assert (first.is_default, second.is_default) == (True, False)


def test_the_default_moves_and_both_groups_get_a_new_version(client, db_session, engine):
    dealership, _message = _copied(client, db_session, engine)
    by_name = {group.name: group for group in _groups(db_session, dealership.id)}
    actor = uuid.uuid4()

    moved = lists.make_default(
        db_session,
        dealership_id=dealership.id,
        entry_id=by_name["Reifen und Räder"].id,
        expected_version=1,
        actor_id=actor,
    )
    db_session.commit()

    assert (moved.is_default, moved.default_chosen, moved.version) == (True, True, 2)
    was = db_session.get(ArticleGroup, by_name["Ersatzteile"].id)
    db_session.refresh(was)
    assert (was.is_default, was.version) == (False, 2)
    # The default is the list's, not the entry's: both are still Nexotec's samples.
    assert (moved.is_sample, was.is_sample) == (True, True)
    actions = {
        row.entity_id: (row.action, row.actor_id)
        for row in db_session.scalars(
            select(AuditEvent).where(AuditEvent.action.in_(["make_default", "default_moved_away"]))
        )
    }
    assert actions == {moved.id: ("make_default", actor), was.id: ("default_moved_away", actor)}

    # Making the default the default changes nothing.
    again = lists.make_default(
        db_session, dealership_id=dealership.id, entry_id=moved.id, expected_version=2, actor_id=actor
    )
    assert again.version == 2


def test_the_default_is_deleted_only_after_another_group_was_made_the_default(client, db_session, engine):
    dealership, _message = _copied(client, db_session, engine)
    by_name = {group.name: group for group in _groups(db_session, dealership.id)}
    default = by_name["Ersatzteile"]

    with pytest.raises(ConflictError) as refused:
        lists.delete_entry(
            db_session,
            lists.ARTICLE_GROUPS,
            dealership_id=dealership.id,
            entry_id=default.id,
            expected_version=1,
            actor_id=uuid.uuid4(),
        )
    assert refused.value.details == {"reason": "parts_article_group_is_default"}
    db_session.rollback()

    lists.make_default(
        db_session, dealership_id=dealership.id, entry_id=by_name["Zubehör"].id, expected_version=1, actor_id=None
    )
    lists.delete_entry(
        db_session,
        lists.ARTICLE_GROUPS,
        dealership_id=dealership.id,
        entry_id=default.id,
        expected_version=2,
        actor_id=uuid.uuid4(),
    )
    db_session.commit()

    assert _default(db_session, dealership.id) == "Zubehör"
    assert "Ersatzteile" not in [group.name for group in _groups(db_session, dealership.id)]


def test_the_database_allows_one_default_per_betrieb(client, db_session, engine):
    """For a writer that bypasses the service's lock."""

    dealership, _message = _copied(client, db_session, engine)
    second = _groups(db_session, dealership.id)[1]
    second.is_default = True
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


# --- a sample has names only -------------------------------------------------------------------


def test_setting_a_markup_ends_the_sample_and_the_database_refuses_a_sample_with_a_figure(client, db_session, engine):
    dealership, _message = _copied(client, db_session, engine)
    group = _groups(db_session, dealership.id)[0]

    changed = lists.change_entry(
        db_session,
        lists.ARTICLE_GROUPS,
        dealership_id=dealership.id,
        entry_id=group.id,
        expected_version=1,
        actor_id=uuid.uuid4(),
        changes={"markup_percent": "40"},
    )
    db_session.commit()
    assert (changed.is_sample, str(changed.markup_percent), changed.is_default) == (False, "40.00", True)

    other = _groups(db_session, dealership.id)[1]
    other.pairwise = True  # still a sample: a writer that bypassed the service
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_a_group_still_a_sample_follows_the_betriebs_language(client, db_session, engine):
    dealership, _message = _copied(client, db_session, engine)
    rows = _groups(db_session, dealership.id)
    lists.confirm_entry(
        db_session,
        lists.ARTICLE_GROUPS,
        dealership_id=dealership.id,
        entry_id=rows[1].id,
        expected_version=1,
        actor_id=uuid.uuid4(),
    )
    dealership.default_correspondence_language = SwissLanguage.IT
    db_session.commit()

    assert groups.rename_samples(db_session, dealership_id=dealership.id, source_event_id=None) is True
    db_session.commit()

    renamed = _groups(db_session, dealership.id)
    # The confirmed one is the Betrieb's own and keeps its name; the default stays the default.
    assert [group.name for group in renamed] == [
        seed.names[SwissLanguage.DE if index == 1 else SwissLanguage.IT]
        for index, seed in enumerate(groups.GROUPS_OF_THE_SET)
    ]
    assert [group.name for group in renamed if group.is_default] == ["Ricambi"]
