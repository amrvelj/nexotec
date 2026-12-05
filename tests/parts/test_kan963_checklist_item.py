"""KAN-963 (slice 2, section 5): «Article groups … No article can be created: on the setup
checklist.»

Parts owns the item; Platform derives it through the core port, registered by
`app/checklist_registry.py`. Pinned: a Betrieb holding Aftersales has the item, open until its
first article group exists and open again when the last one is deleted; a Betrieb without
Aftersales has none (the switch «Parts» alone adds none, ADR-258); another Betrieb's group
completes nothing; the item blocks the activation only and links to the tab that completes it;
the Betrieb activates once the group exists."""

import uuid

from app.core.permissions import ModuleCode
from app.core.setup_checklist import checklist_contributions
from app.parts.services import master_data as lists
from app.platform.administration.services import setup_checklist
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from tests import setup_checklist_support as s

ITEM = "parts_article_groups"


def _item(db, dealership_id: uuid.UUID):
    db.expire_all()
    dealership = db.get(Dealership, dealership_id)
    return {item.code: item for item in setup_checklist.derive(db, dealership).items}.get(ITEM)


def _group(db, dealership_id: uuid.UUID, name: str = "Bremsen"):
    row = lists.create_entry(db, lists.ARTICLE_GROUPS, dealership_id=dealership_id, actor_id=None, name=name)
    db.commit()
    return row


def _activate(client, dealership_id: uuid.UUID, headers: dict[str, str]):
    version = client.get(f"/v1/dealerships/{dealership_id}/setup-checklist", headers=headers).json()["version"]
    return client.post(
        f"/v1/dealerships/{dealership_id}/activation",
        headers={**headers, "If-Match": str(version), "Idempotency-Key": str(uuid.uuid4())},
    )


def test_the_item_is_registered_by_the_composition_root():
    import app.checklist_registry  # noqa: F401 — the root registers on import

    contribution = {item.code: item for item in checklist_contributions()}[ITEM]
    assert contribution.applies_to_modules == frozenset({ModuleCode.AFTERSALES.value})
    # It blocks the activation only: no action is refused after it.
    assert contribution.blocks is None
    assert contribution.link == "/administration/workshop/article-groups"


def test_a_betrieb_with_aftersales_has_the_item_open_until_its_first_group(client, db_session):
    dealership_id = s.pending_dealership(client, db_session, modules=(ModuleCode.AFTERSALES,))
    item = _item(db_session, dealership_id)
    assert item is not None and item.complete is False
    assert item.link == "/administration/workshop/article-groups"

    group = _group(db_session, dealership_id)
    assert _item(db_session, dealership_id).complete is True

    # The last group deleted: open again — derived, never ticked.
    lists.delete_entry(
        db_session, lists.ARTICLE_GROUPS, dealership_id=dealership_id, entry_id=group.id,
        expected_version=group.version, actor_id=None,
    )
    db_session.commit()
    assert _item(db_session, dealership_id).complete is False


def test_a_betrieb_without_aftersales_has_no_such_item(client, db_session):
    sales_only = s.pending_dealership(client, db_session)
    assert _item(db_session, sales_only) is None
    # ADR-258: the switch «Parts» is not the area.
    parts_switch_only = s.pending_dealership(client, db_session, modules=(ModuleCode.SALES, ModuleCode.PARTS))
    assert _item(db_session, parts_switch_only) is None


def test_another_betriebs_group_completes_nothing(client, db_session):
    mine = s.pending_dealership(client, db_session, modules=(ModuleCode.AFTERSALES,))
    theirs = s.pending_dealership(client, db_session, modules=(ModuleCode.AFTERSALES,))
    _group(db_session, theirs)
    assert _item(db_session, mine).complete is False
    assert _item(db_session, theirs).complete is True


def test_the_checklist_endpoint_names_the_item_and_activation_waits_for_it(client, db_session):
    dealership_id = s.pending_dealership(client, db_session, modules=(ModuleCode.AFTERSALES,))
    boss = s.manager(client, db_session, dealership_id)
    headers = s.headers_for(boss, dealership_id)
    s.complete_checklist(db_session, dealership_id, boss)

    # `complete_checklist` adds a group; without it the item alone holds the Betrieb back.
    group = lists.list_entries(db_session, lists.ARTICLE_GROUPS, dealership_id=dealership_id)[0]
    lists.delete_entry(
        db_session, lists.ARTICLE_GROUPS, dealership_id=dealership_id, entry_id=group.id,
        expected_version=group.version, actor_id=None,
    )
    db_session.commit()
    body = client.get(f"/v1/dealerships/{dealership_id}/setup-checklist", headers=headers).json()
    open_items = [item["code"] for item in body["items"] if not item["complete"]]
    assert open_items == [ITEM]
    named = next(item for item in body["items"] if item["code"] == ITEM)
    assert named["link"] == "/administration/workshop/article-groups"
    assert named["blocks"] is None

    # Everything else is done and both documents are accepted: the item alone refuses.
    s.accept_both(client, dealership_id, s.publish_both(db_session), headers)
    refused = _activate(client, dealership_id, headers)
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {"reason": "setup_checklist_incomplete", "missing": [ITEM]}
    db_session.expire_all()
    assert db_session.get(Dealership, dealership_id).status == DealershipStatus.PENDING_ONBOARDING

    # The manager adds a group on the tab's own route; the Betrieb activates.
    added = client.post(
        f"/v1/dealerships/{dealership_id}/parts/article-groups", json={"name": "Bremsen"}, headers=headers
    )
    assert added.status_code == 201, added.text
    activated = _activate(client, dealership_id, headers)
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"
