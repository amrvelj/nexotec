"""KAN-1263 (2/3) — a whole VIN names its cars for another context's search
(`identifier_targets`, behind `vehicle.public.search_targets` / `vin_targets`): the vehicle-mdm
record carrying it with its merge survivor (vehicle identity is global), and the CALLER'S
Betrieb's configurations carrying it — never another Betrieb's, in the same group or not. Ids
only. On Postgres."""

import uuid

from app.core.auth import create_access_token
from app.vehicle import public as vehicle_public
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.services.search import NO_TARGETS, identifier_targets
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.configuration_test_support import stock_configuration_id

VIN = "KNAFX411BH5126390"
GROUP = uuid.uuid4()


def _configuration(db_session, tenant_id: uuid.UUID, vin: str | None) -> uuid.UUID:
    token = create_access_token(user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=GROUP, roles=frozenset())
    config = db_session.get(VehicleConfiguration, uuid.UUID(stock_configuration_id(db_session, token)))
    config.vin = vin
    db_session.commit()
    return config.id


def test_a_whole_vin_names_only_the_callers_configurations(db_session):
    mine, sister, stranger = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    my_configuration = _configuration(db_session, mine, VIN)
    _configuration(db_session, mine, "KNAFX411BH5126391")
    sisters_configuration = _configuration(db_session, sister, VIN)

    # The same group for both Betriebe: the group opens no configuration.
    assert identifier_targets(db_session, VIN, tenant_id=mine, group_id=GROUP).configuration_ids == {my_configuration}
    assert identifier_targets(db_session, VIN, tenant_id=sister, group_id=GROUP).configuration_ids == {
        sisters_configuration
    }
    assert identifier_targets(db_session, VIN, tenant_id=stranger, group_id=uuid.uuid4()) == NO_TARGETS


def test_a_whole_vin_names_its_record_and_the_merge_survivor_in_any_spelling(db_session):
    survivor = create_vehicle_mdm(db_session, vin="KNAFX411BH5126392", catalogue_variant_id=None)
    duplicate = create_vehicle_mdm(db_session, vin=VIN, catalogue_variant_id=None)
    duplicate.merged_into_vehicle_id = survivor.id
    db_session.commit()

    found = identifier_targets(db_session, " knafx411b h5126390 ", tenant_id=uuid.uuid4(), group_id=GROUP)

    assert found.vehicle_ids == {duplicate.id, survivor.id} and found.configuration_ids == frozenset()


def test_part_of_a_vin_and_a_chassis_number_name_nothing(db_session):
    tenant_id = uuid.uuid4()
    create_vehicle_mdm(db_session, vin=VIN, catalogue_variant_id=None)
    _configuration(db_session, tenant_id, "AB12345")

    for typed in (VIN[:16], VIN[1:], "AB12345"):
        assert identifier_targets(db_session, typed, tenant_id=tenant_id, group_id=GROUP) == NO_TARGETS, typed
    assert vehicle_public.vin_targets(db_session, "AB12345", tenant_id=tenant_id).configuration_ids == frozenset()


def test_the_public_doors_answer_the_same_ids(db_session):
    tenant_id = uuid.uuid4()
    record = create_vehicle_mdm(db_session, vin=VIN, catalogue_variant_id=None)
    configuration_id = _configuration(db_session, tenant_id, VIN)

    by_search = vehicle_public.search_targets(db_session, VIN.lower(), tenant_id=tenant_id, group_id=GROUP)
    by_vin = vehicle_public.vin_targets(db_session, VIN, tenant_id=tenant_id)

    assert by_search == by_vin
    assert (by_vin.vehicle_ids, by_vin.configuration_ids) == ({record.id}, {configuration_id})
