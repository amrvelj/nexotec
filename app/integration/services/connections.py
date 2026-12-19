"""IntegrationConnection CRUD, secret CRUD, enable/disable/delete (WP-6
PR-1). This is the ONE place that ties a connection's own row to its
secret refs — never bypassed by a caller reaching for
`secrets_backend` directly outside this module.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.pagination import SortPageParams, count_capped, paginate_query_sorted
from app.core.sorting import build_page_for_sort
from app.integration.adapters.messaging_base import MESSAGING_PROVIDER_CODES, META_WHATSAPP, new_verify_token
from app.integration.models.call_log import IntegrationCallLog
from app.integration.models.connection import (
    ConnectionEnvironment,
    ConnectionScope,
    ConnectionStatus,
    IntegrationConnection,
)
from app.integration.models.entitlement import (
    EntitlementSource,
    IntegrationEntitlement,
    IntegrationEntitlementProbe,
    ProbeOutcome,
)
from app.integration.models.google_business_profile import GBP_PROVIDER_CODE
from app.integration.models.mail import MailProviderCode
from app.integration.models.provider import IntegrationProvider
from app.integration.models.secret_ref import IntegrationSecretRef, SecretSlot
from app.integration.schemas.connection import ConnectionCreate, ConnectionUpdate
from app.integration.services import providers as provider_service
from app.integration.services import secrets_backend
from app.integration.services.secrets_backend import SecretsBackendNotConfigured

_ENTITY_TYPE = "integration_connection"

# Three vocabularies meet at `integration_entitlement.capability_code`, and
# they are different layers:
#
#   sheet line  One of the identAPI's licence options (ident_basis,
#               ausstattung, bewertung, vin, pneu, energielabel), seeded as the
#               provider's `capability_codes` by migration 6b98739fe743
#               (KAN-488; they replaced the eight account-sheet counters of
#               the retired SOAP service, 49be490e2077). Entitlement rows are keyed by these; each is
#               probed by its feature's own identAPI request on "Test
#               connection" (`entitlement_probes.py`: an answer = granted; a
#               refusal leaves the row, KAN-918); a line with no row reads as
#               "granted".
#   feature     A name a screen asks about through `tenant_has_capability`.
#               Derived on each ask: `packages` and `images` follow
#               `ausstattung` (FEATURE_SHEET_LINES), optimistically;
#               `vin_decode` follows `vin` (KAN-549, ADR-113) and `valuation`
#               follows `bewertung` (KAN-552) strictly (STRICT_FEATURE_OPTIONS):
#               granted only where a probe recorded the row as granted — no
#               row is NOT granted, the opposite of the optimistic default.
#   call label  What `call_capability(capability=...)` names a block by:
#               `vehicle_data` (catalogue_sync's and identification's umbrella
#               over the operations they call), `access_check` (the
#               access check of «Test connection»; `system_watermark` on rows
#               written before KAN-600 — the log is history, never rewritten),
#               `marketplace_publish`, and a probe's own sheet line. Never an
#               entitlement. Since KAN-486 the call log names each request
#               by the provider's own operation (`caption_code`, `FtpUpload`, …)
#               and keeps the label only for a block that metered none.
#
# tests/architecture/test_capability_codes_are_in_the_vocabulary.py fails when
# a consumer reads a code that is in none of the first two layers.

# A feature whose entitlement is exactly one licence option.
# KAN-488: the identAPI's licence options replace the sheet lines (migration
# 6b98739fe743): `ident_basis`, `ausstattung`, `bewertung`, `vin`, `pneu`,
# `energielabel`. The features screens ask about keep their names and follow
# the option that licenses them: option lists, packages and images are all
# the `ausstattung` option (there is no separate image or package licence).
FEATURE_SHEET_LINES: dict[str, str] = {"packages": "ausstattung", "images": "ausstattung"}

# Features read STRICTLY: granted only where «Test connection» probed the
# option and recorded it as granted — no row is NOT granted. `vin_decode`
# (KAN-549: the test licence has no `vin`, ADR-113, and the rung must not learn
# that from a refused provider call) and `valuation` (KAN-552: the ticket shows
# «Bewertung von auto-i-dat holen» only when the connection's `bewertung` row is
# granted). A connection tested before KAN-552 has no `bewertung` row until it
# is tested again.
STRICT_FEATURE_OPTIONS: dict[str, str] = {"vin_decode": "vin", "valuation": "bewertung"}

# KAN-549 (ADR-113): VIN identification is the identAPI's licence option
# `vin`; KAN-552: valuation is `bewertung`. Both probed on «Test connection»
# like every option and read strictly (STRICT_FEATURE_OPTIONS above).
VIN_LICENCE_OPTION = "vin"
VALUATION_LICENCE_OPTION = "bewertung"


def _validate_required_config(provider: IntegrationProvider, config: dict) -> None:
    missing = [key for key in provider.required_config_keys if not config.get(key)]
    if missing:
        raise UnprocessableEntityError(
            f"Connection config for '{provider.provider_code}' is missing required field(s): {', '.join(missing)}.",
            details={"reason": "missing_config_fields", "missingConfigKeys": missing},
        )


def _refuse_sandbox_without_one(provider: IntegrationProvider, environment: ConnectionEnvironment) -> None:
    """KAN-741: a provider that offers no test access (`supports_sandbox`
    false — AutoScout24, every AI provider) cannot hold a sandbox
    connection; it could never answer a call. Refused at creation, where the
    environment is chosen (a connection's environment never changes after),
    rather than learnt at the first call."""

    if environment == ConnectionEnvironment.SANDBOX and not provider.supports_sandbox:
        raise UnprocessableEntityError(
            f"{provider.display_name} offers no sandbox; connect it as production.",
            details={"reason": "provider_has_no_sandbox", "providerCode": provider.provider_code},
        )


def _connection_query(*, tenant_id: uuid.UUID | None, connection_id: uuid.UUID):
    stmt = select(IntegrationConnection).where(IntegrationConnection.id == connection_id)
    if tenant_id is not None:
        stmt = stmt.where(IntegrationConnection.tenant_id == tenant_id)
    return stmt


def get_connection_or_404(
    db: Session, *, tenant_id: uuid.UUID | None, connection_id: uuid.UUID
) -> IntegrationConnection:
    """`tenant_id=None` means "any tenant" — platform_admin's own reach.
    For a dealer-manager caller, `tenant_id` is always the caller's own
    tenant, which structurally also excludes every platform-scoped row
    (their own `tenant_id` is NULL, and NULL never equals a real UUID) —
    no separate scope check is needed on top of this filter.
    """

    connection = db.scalar(_connection_query(tenant_id=tenant_id, connection_id=connection_id))
    if connection is None:
        raise NotFoundError(f"Connection {connection_id} was not found.")
    return connection


def get_connection_for_update_or_404(
    db: Session, *, tenant_id: uuid.UUID | None, connection_id: uuid.UUID, deleting: bool = False
) -> IntegrationConnection:
    """KAN-429: `get_connection_or_404`, the row locked until the caller
    commits. Every route that checks If-Match against the connection loads
    it this way, so two writes sent with the same version run one after the
    other and the second is refused as stale. The connection is the first
    row those routes lock (a delete then removes its secret refs and
    entitlements), and the secret routes take it the same way before they
    touch a secret ref, so the two never lock in opposite orders. FOR NO KEY
    UPDATE: it serialises the writers. A delete (`deleting`) takes FOR
    UPDATE, the lock its DELETE ends up holding anyway. Until KAN-470 that
    also made a provider call's call-log insert wait for the delete (the
    log's foreign key); the call log has no foreign key now and outlives
    the connection, so no lock here blocks it. A function of its own so the
    read above stays a read
    (tests/architecture/test_adr_047_no_shared_transaction.py)."""

    connection = db.scalar(
        _connection_query(tenant_id=tenant_id, connection_id=connection_id).with_for_update(key_share=not deleting)
    )
    if connection is None:
        raise NotFoundError(f"Connection {connection_id} was not found.")
    return connection


def get_enabled_connection(
    db: Session, *, tenant_id: uuid.UUID, provider_code: str
) -> IntegrationConnection | None:
    """The lookup `app.vehicle` (PR-4) uses, via `app.integration.public`,
    to find the connection its own catalogue-sync job should call through
    — never a direct query against `IntegrationConnection`/
    `IntegrationProvider`, which the import-linter blocks from outside
    this context anyway. Returns `None` for a tenant with no such
    connection at all, or one that exists but is disabled — a dealer with
    no provider contract keeps a fully usable module (PR-5); this
    function is exactly the seam that "no connection" fact flows through.
    """

    return db.scalar(
        select(IntegrationConnection)
        .join(IntegrationProvider, IntegrationProvider.id == IntegrationConnection.provider_id)
        .where(
            IntegrationConnection.tenant_id == tenant_id,
            IntegrationProvider.provider_code == provider_code,
            IntegrationConnection.enabled.is_(True),
        )
    )


def list_connections(
    db: Session,
    *,
    tenant_id: uuid.UUID | None,
    provider_code: str | None,
    category: str | None,
    status: ConnectionStatus | None,
    params: SortPageParams,
) -> tuple[list[IntegrationConnection], str | None, int, bool]:
    stmt = select(IntegrationConnection)
    if tenant_id is not None:
        stmt = stmt.where(IntegrationConnection.tenant_id == tenant_id)
    if provider_code is not None or category is not None:
        stmt = stmt.join(IntegrationProvider, IntegrationProvider.id == IntegrationConnection.provider_id)
        if provider_code is not None:
            stmt = stmt.where(IntegrationProvider.provider_code == provider_code)
        if category is not None:
            stmt = stmt.where(IntegrationProvider.category == category)
    if status is not None:
        stmt = stmt.where(IntegrationConnection.status == status)

    total, total_is_estimate = count_capped(db, stmt, threshold=get_settings().count_exact_threshold)
    stmt = paginate_query_sorted(stmt, model=IntegrationConnection, params=params)
    rows = list(db.scalars(stmt).all())
    items, next_cursor = build_page_for_sort(rows, params)
    return items, next_cursor, total, total_is_estimate


_UNIQUE_CONNECTION_CONSTRAINT = "uq_integration_connection_tenant_provider_env"


def _duplicate_connection(
    data: ConnectionCreate, provider_code: str, tenant_id: uuid.UUID | None
) -> ConflictError:
    scope = "platform-scoped" if tenant_id is None else "tenant-scoped"
    return ConflictError(
        f"A {scope} {data.environment.value} connection to '{provider_code}' already exists.",
        details={
            "reason": "duplicate_connection",
            "scope": data.scope.value,
            "tenantId": str(tenant_id) if tenant_id is not None else None,
            "providerCode": provider_code,
            "environment": data.environment.value,
        },
    )


def create_connection(
    db: Session, *, tenant_id: uuid.UUID | None, data: ConnectionCreate, actor_id: uuid.UUID | None
) -> IntegrationConnection:
    """`tenant_id` is the caller's own tenant (None only for a
    platform_admin caller creating a platform-scoped connection) — never
    trusted from `data.scope` alone; the API layer is what decides whether
    `data.scope` is honoured (platform_admin) or overridden to `tenant`
    (everyone else), per rule 7's "never a flag someone can flip".
    """

    provider = provider_service.get_provider_or_404(db, data.provider_id)
    _refuse_sandbox_without_one(provider, data.environment)
    _validate_required_config(provider, data.config)

    # KAN-215: a mailbox provider's connection is Nexotec's own app
    # registration, held once by the platform. A Betrieb connects its mailbox
    # through the mail link flow (Administration › Mail), never with a
    # connection of its own.
    if is_platform_only(provider) and data.scope != ConnectionScope.PLATFORM:
        if provider.provider_code == GBP_PROVIDER_CODE:
            # KAN-226: Nexotec's own OAuth client at Google; a Betrieb binds
            # its locations through the Business Profile link instead.
            raise UnprocessableEntityError(
                "This provider is connected by Nexotec once; connect each location through its Business Profile link.",
                details={"reason": "business_profile_platform_only", "providerCode": provider.provider_code},
            )
        raise UnprocessableEntityError(
            "This provider is connected by Nexotec once; connect your mailbox under Administration › Mail.",
            details={"reason": "mail_provider_platform_only", "providerCode": provider.provider_code},
        )

    # KAN-217 PR-3 (D-A-41, Q2 B): SMS and WhatsApp are the Betrieb's own
    # accounts; Nexotec holds none, so a platform-wide one is refused.
    if is_tenant_only(provider) and data.scope == ConnectionScope.PLATFORM:
        raise UnprocessableEntityError(
            "Each business connects its own SMS and WhatsApp account; Nexotec holds none.",
            details={"reason": "messaging_provider_tenant_only", "providerCode": provider.provider_code},
        )

    if data.scope == ConnectionScope.PLATFORM:
        resolved_tenant_id = None
    else:
        if tenant_id is None:
            raise ConflictError("A tenant-scoped connection requires a tenant.")
        resolved_tenant_id = tenant_id

    # KAN-274: a duplicate is a 409 the client can explain, never the 500
    # an unmapped IntegrityError becomes. Checked explicitly for both
    # scopes — the platform scope has to be, since the unique constraint
    # cannot see two NULL tenant_ids as equal — and the constraint stays
    # the backstop for two tenant-scoped creates racing past this check.
    existing = db.scalar(
        select(IntegrationConnection.id).where(
            IntegrationConnection.scope == data.scope,
            IntegrationConnection.tenant_id.is_(None)
            if resolved_tenant_id is None
            else IntegrationConnection.tenant_id == resolved_tenant_id,
            IntegrationConnection.provider_id == provider.id,
            IntegrationConnection.environment == data.environment,
        )
    )
    if existing is not None:
        raise _duplicate_connection(data, provider.provider_code, resolved_tenant_id)

    # KAN-1239: rule 2's copy of the Betrieb's name (`dealership_labels.py`), imported here
    # for the reason `_bind_location` gives: platform's door must not load with the adapters.
    from app.integration.services.dealership_labels import tenant_label_columns

    connection = IntegrationConnection(
        provider_id=provider.id,
        scope=data.scope,
        tenant_id=resolved_tenant_id,
        **tenant_label_columns(db, resolved_tenant_id),
        display_name=data.display_name,
        environment=data.environment,
        config=data.config,
        # KAN-217 PR-8 (Q2 option 1): the token the manager copies into the
        # Meta app beside the webhook URL; generated here, never chosen.
        webhook_verify_token=new_verify_token() if provider.provider_code == META_WHATSAPP else None,
        created_by=actor_id,
        updated_by=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(connection)
            db.flush()
    except IntegrityError as exc:
        # Only the duplicate is a 409; any other integrity failure stays loud.
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != _UNIQUE_CONNECTION_CONSTRAINT:
            raise
        raise _duplicate_connection(data, provider.provider_code, resolved_tenant_id) from exc
    record_audit_event(
        db,
        entity_type=_ENTITY_TYPE,
        entity_id=connection.id,
        tenant_id=resolved_tenant_id,
        action="create",
        actor_id=actor_id,
        after={"providerCode": provider.provider_code, "environment": data.environment.value},
    )
    db.commit()
    db.refresh(connection)
    return connection


# KAN-215: the two mailbox providers' connection is Nexotec's own app
# registration, held once by the platform. Keyed on the provider codes, not on
# their `calendar_mail` category (KAN-762): a calendar provider a site holds
# an account with of its own is a Betrieb's connection like any other.
# KAN-226: Google Business Profile's connection is Nexotec's own OAuth client
# too; a Betrieb's location bindings are rows of their own
# (`models/google_business_profile.py`), never a connection per location.
PLATFORM_ONLY_PROVIDER_CODES = frozenset({*(code.value for code in MailProviderCode), GBP_PROVIDER_CODE})

# KAN-222 (FR-A-21): the categories whose accounts are per site — an
# AutoScout24 branch number, a location's own calendar or mailbox account
# (`calendar_mail`, when such a provider ships). A vehicle-data account serves
# the whole Betrieb. A platform-only provider is never bindable, whatever its
# category: its one connection belongs to no Betrieb (`is_location_bindable`).
LOCATION_BINDABLE_CATEGORIES = frozenset({"marketplace", "calendar_mail"})


# KAN-217 PR-3: the messaging providers are the Betrieb's own accounts (BYO,
# D-A-41) — the mirror of the platform-only rule above, keyed on the codes too.
TENANT_ONLY_PROVIDER_CODES = frozenset(MESSAGING_PROVIDER_CODES)


def is_tenant_only(provider: IntegrationProvider) -> bool:
    return provider.provider_code in TENANT_ONLY_PROVIDER_CODES


def is_platform_only(provider: IntegrationProvider) -> bool:
    return provider.provider_code in PLATFORM_ONLY_PROVIDER_CODES


def is_location_bindable(provider: IntegrationProvider) -> bool:
    """Whether a Betrieb's connection to this provider may be bound to one of its locations."""

    return provider.category in LOCATION_BINDABLE_CATEGORIES and not is_platform_only(provider)


def _bind_location(
    db: Session, *, connection: IntegrationConnection, provider: IntegrationProvider, location_id: uuid.UUID | None
) -> tuple[str | None, str | None] | None:
    """Bind (or, with None, unbind) the connection to one of its own Betrieb's
    locations, copying the location's name beside its id (rule 2). The
    location is read through `platform.public`; another Betrieb's location, or
    one that does not exist, is the same 422 `unknown_location` — a reference
    in a request body, refused without confirming that it exists (the
    locations screen's rule for a bank account, KAN-204). Returns the audit
    (before, after) pair, or None when nothing changed."""

    if location_id == connection.location_id:
        return None
    label: str | None = None
    if location_id is not None:
        if connection.tenant_id is None:
            raise UnprocessableEntityError(
                "A platform-wide connection serves no location.",
                details={"reason": "location_binding_needs_tenant"},
            )
        if not is_location_bindable(provider):
            raise UnprocessableEntityError(
                f"A {provider.display_name} connection serves the whole business and is not bound to a location.",
                details={"reason": "location_binding_not_supported", "category": provider.category},
            )
        # Imported here, not at module scope: this module loads with the
        # adapters whenever `app.integration` is imported (its `__init__`
        # registers them), and platform's public door must not load with it
        # (tests/architecture/test_no_cross_context_orm_query.py; the identAPI
        # adapter's `_acting_user` does the same).
        from app.platform.public import get_location_or_404

        try:
            location = get_location_or_404(db, dealership_id=connection.tenant_id, location_id=location_id)
        except NotFoundError:
            raise UnprocessableEntityError(
                "The location is not one of this business's.",
                details={"reason": "unknown_location", "locationId": str(location_id)},
            ) from None
        label = location.name
    before = str(connection.location_id) if connection.location_id is not None else None
    connection.location_id = location_id
    connection.location_label = label
    connection.location_label_refreshed_at = utcnow() if location_id is not None else None
    return before, str(location_id) if location_id is not None else None


def update_connection(
    db: Session, *, connection: IntegrationConnection, data: ConnectionUpdate, actor_id: uuid.UUID | None
) -> IntegrationConnection:
    provider = provider_service.get_provider_or_404(db, connection.provider_id)
    if data.config is not None:
        _validate_required_config(provider, data.config)
    changes = data.model_dump(exclude_unset=True)
    binding = None
    if "location_id" in changes:
        binding = _bind_location(db, connection=connection, provider=provider, location_id=changes.pop("location_id"))
    for field, value in changes.items():
        setattr(connection, field, value)
    if binding is not None:
        record_audit_event(
            db, entity_type=_ENTITY_TYPE, entity_id=connection.id, tenant_id=connection.tenant_id,
            action="bind_location", actor_id=actor_id,
            before={"locationId": binding[0]}, after={"locationId": binding[1]},
        )
    connection.updated_by = actor_id
    connection.version += 1
    db.commit()
    db.refresh(connection)
    return connection


def disable_connection(db: Session, *, connection: IntegrationConnection, actor_id: uuid.UUID | None) -> IntegrationConnection:
    """Instant, reversible (rule 10) — a plain status flip, no cascading
    side effects and no confirmation required, unlike delete below.
    """

    connection.enabled = False
    connection.status = ConnectionStatus.DISABLED
    connection.updated_by = actor_id
    connection.version += 1
    db.flush()
    record_audit_event(
        db, entity_type=_ENTITY_TYPE, entity_id=connection.id, tenant_id=connection.tenant_id,
        action="disable", actor_id=actor_id,
    )
    db.commit()
    db.refresh(connection)
    return connection


# KAN-218: the call label Stock's marketplace feed goes through
# (`inventory/services/marketplace_transmission.py`). A provider declaring it
# is a connection Stock publishes listings through.
MARKETPLACE_PUBLISH_CAPABILITY = "marketplace_publish"


def disable_offboarded_dealership_connections(
    db: Session, *, tenant_id: uuid.UUID, secrets_backend_module=secrets_backend
) -> int:
    """KAN-218 (Anto, 2026-11-14, Q3 A): offboarding disables every
    connection of the Betrieb and revokes its credentials — on
    `platform.dealership.offboarded` every connection but the ones Stock
    publishes listings through (`MARKETPLACE_PUBLISH_CAPABILITY`). Those stay
    enabled until Stock has withdrawn the Betrieb's feed through them, and go
    on its fact (`disable_withdrawn_marketplace_connections`): delivery is per
    consumer and unordered, so disabling them here would leave a feed live at
    the marketplace whenever Stock's first delivery failed.

    Per connection, what `disable_connection` does (status `disabled`, audited
    `disable`) and, for each secret slot, what `remove_secret` does (deleted
    in the secrets manager, the reference row dropped, `rotated_at` moved so
    no cached token is used again, audited `delete_secret` naming the slot
    only). The rows stay — the archive keeps them (FR-A-45);
    `delete_connection` stays the dealer's confirmed action.

    Never commits: the caller is a consumer (`app/integration/consumers.py`),
    whose harness commits this with its processed-event row. A connection
    already disabled with no secret left is skipped, so a redelivery or a
    rerun changes nothing; the secrets manager's delete is idempotent (a 404
    is "already deleted"), so a commit that fails after it is retried safely.
    Returns the connections changed. Never returns or logs a secret value:
    none is read."""

    return _disable_and_revoke(db, tenant_id=tenant_id, marketplace=False, secrets_backend_module=secrets_backend_module)


def disable_withdrawn_marketplace_connections(
    db: Session, *, tenant_id: uuid.UUID, secrets_backend_module=secrets_backend
) -> int:
    """KAN-218: the offboarded Betrieb's connections Stock publishes through,
    disabled and revoked once Stock has withdrawn its listings
    (`inventory.dealership_listings.withdrawn`) — as
    `disable_offboarded_dealership_connections` does the others."""

    return _disable_and_revoke(db, tenant_id=tenant_id, marketplace=True, secrets_backend_module=secrets_backend_module)


def _disable_and_revoke(db: Session, *, tenant_id: uuid.UUID, marketplace: bool, secrets_backend_module) -> int:
    rows = db.execute(
        select(IntegrationConnection, IntegrationProvider.capability_codes)
        .join(IntegrationProvider, IntegrationProvider.id == IntegrationConnection.provider_id)
        .where(IntegrationConnection.tenant_id == tenant_id)
        .order_by(IntegrationConnection.id)
        .with_for_update(of=IntegrationConnection)
    ).all()
    connections = [
        connection for connection, codes in rows if (MARKETPLACE_PUBLISH_CAPABILITY in (codes or [])) == marketplace
    ]
    changed = 0
    for connection in connections:
        refs = list(
            db.scalars(
                select(IntegrationSecretRef)
                .where(IntegrationSecretRef.connection_id == connection.id)
                .order_by(IntegrationSecretRef.slot)
            )
        )
        if not connection.enabled and connection.status == ConnectionStatus.DISABLED and not refs:
            continue
        if connection.enabled or connection.status != ConnectionStatus.DISABLED:
            connection.enabled = False
            connection.status = ConnectionStatus.DISABLED
            connection.updated_by = None
            connection.version += 1
            record_audit_event(
                db, entity_type=_ENTITY_TYPE, entity_id=connection.id, tenant_id=connection.tenant_id,
                action="disable", actor_id=None, reason="dealership_offboarded",
            )
        for ref in refs:
            try:
                secrets_backend_module.delete_secret(connection_id=connection.id, slot=ref.slot.value)
            except SecretsBackendNotConfigured:
                pass  # no live secrets manager configured (tests, most local dev): nothing was stored there
            record_audit_event(
                db, entity_type="integration_secret_ref", entity_id=ref.id, tenant_id=connection.tenant_id,
                action="delete_secret", actor_id=None, reason=f"slot={ref.slot.value}; dealership_offboarded",
            )
            db.delete(ref)
        if refs:
            connection.rotated_at = utcnow()
        changed += 1
    db.flush()
    return changed


def enable_connection(db: Session, *, connection: IntegrationConnection, actor_id: uuid.UUID | None) -> IntegrationConnection:
    connection.enabled = True
    # Reverts to not_configured, not connected — the next successful
    # /test (PR-2) is what earns "connected" back; re-enabling alone
    # proves nothing about whether the credentials still work.
    connection.status = ConnectionStatus.NOT_CONFIGURED
    connection.updated_by = actor_id
    connection.version += 1
    db.flush()
    record_audit_event(
        db, entity_type=_ENTITY_TYPE, entity_id=connection.id, tenant_id=connection.tenant_id,
        action="enable", actor_id=actor_id,
    )
    db.commit()
    db.refresh(connection)
    return connection


def delete_connection(
    db: Session,
    *,
    connection: IntegrationConnection,
    confirm: bool,
    actor_id: uuid.UUID | None,
    secrets_backend_module=secrets_backend,
) -> None:
    """Requires confirmation and is audit-logged (rule 10) — unlike
    disable, this is destructive: every secret slot is deleted from
    Infisical too, not just this row.

    The call log is left alone (KAN-470, Anto 2026-10-26, option A): it is
    ADR-024 retention data, kept until `retention.purge_call_log_metadata`
    removes it, and names the connection by id and by the label it
    recorded at the time of each call.
    """

    if not confirm:
        raise ConflictError("Deleting a connection requires confirmation.")

    secret_refs = list(
        db.scalars(select(IntegrationSecretRef).where(IntegrationSecretRef.connection_id == connection.id))
    )
    for ref in secret_refs:
        try:
            secrets_backend_module.delete_secret(connection_id=connection.id, slot=ref.slot.value)
        except SecretsBackendNotConfigured:
            pass  # no live Infisical project configured (every test run, most local dev)
        db.delete(ref)
    # KAN-604: the connection's own folder goes with its last secret — no
    # empty `/integrations/<id>` is left behind. A folder that never existed
    # is no error (secrets_backend.delete_connection_folder).
    try:
        secrets_backend_module.delete_connection_folder(connection_id=connection.id)
    except SecretsBackendNotConfigured:
        pass
    db.execute(delete(IntegrationEntitlement).where(IntegrationEntitlement.connection_id == connection.id))
    db.execute(delete(IntegrationEntitlementProbe).where(IntegrationEntitlementProbe.connection_id == connection.id))

    record_audit_event(
        db, entity_type=_ENTITY_TYPE, entity_id=connection.id, tenant_id=connection.tenant_id,
        action="delete", actor_id=actor_id,
    )
    db.delete(connection)
    db.commit()


def set_secret(
    db: Session,
    *,
    connection: IntegrationConnection,
    slot: SecretSlot,
    value: str,
    actor_id: uuid.UUID | None,
    secrets_backend_module=secrets_backend,
) -> IntegrationSecretRef:
    """Upsert = create-or-rotate. Never returns or logs `value` itself —
    only the resulting pointer.

    KAN-602 (Anto, 2026-11-10, option A): a connection holds only the slots
    its provider declares in `required_secret_slots` (or, KAN-217 PR-8, in
    `optional_secret_slots`). Any other slot is
    refused before anything reaches the secrets manager — a credential no
    adapter ever resolves only widens the stored-credential surface.
    `remove_secret` still clears any slot, so a stray reference stored
    before this rule can be removed.
    """

    provider = provider_service.get_provider_or_404(db, connection.provider_id)
    allowed = [*(provider.required_secret_slots or []), *(provider.optional_secret_slots or [])]
    if slot.value not in allowed:
        raise UnprocessableEntityError(
            f"This connection's provider does not use the '{slot.value}' credential.",
            details={"reason": "secret_slot_not_used_by_provider", "slot": slot.value, "allowedSlots": allowed},
        )

    existing = db.scalar(
        select(IntegrationSecretRef).where(
            IntegrationSecretRef.connection_id == connection.id, IntegrationSecretRef.slot == slot
        )
    )
    if existing is not None:
        secret_ref = secrets_backend_module.update_secret(connection_id=connection.id, slot=slot.value, value=value)
        existing.secret_ref = secret_ref
        existing.rotated_at = utcnow()
        row = existing
        action = "rotate_secret"
    else:
        secret_ref = secrets_backend_module.create_secret(connection_id=connection.id, slot=slot.value, value=value)
        row = IntegrationSecretRef(connection_id=connection.id, slot=slot, secret_ref=secret_ref)
        db.add(row)
        action = "create_secret"

    connection.rotated_at = utcnow()
    db.flush()
    record_audit_event(
        db, entity_type="integration_secret_ref", entity_id=row.id, tenant_id=connection.tenant_id,
        action=action, actor_id=actor_id, reason=f"slot={slot.value}",
    )
    db.commit()
    db.refresh(row)
    return row


def remove_secret(
    db: Session,
    *,
    connection: IntegrationConnection,
    slot: SecretSlot,
    actor_id: uuid.UUID | None,
    secrets_backend_module=secrets_backend,
) -> None:
    existing = db.scalar(
        select(IntegrationSecretRef).where(
            IntegrationSecretRef.connection_id == connection.id, IntegrationSecretRef.slot == slot
        )
    )
    if existing is None:
        raise NotFoundError(f"Connection {connection.id} has no '{slot.value}' secret.")
    secrets_backend_module.delete_secret(connection_id=connection.id, slot=slot.value)
    record_audit_event(
        db, entity_type="integration_secret_ref", entity_id=existing.id, tenant_id=connection.tenant_id,
        action="delete_secret", actor_id=actor_id, reason=f"slot={slot.value}",
    )
    # KAN-488: a removed credential is a credential change like a rotation —
    # `rotated_at` is what the identAPI adapter keys its cached tokens by, so a
    # token obtained with the removed secret stops being used at once.
    connection.rotated_at = utcnow()
    db.delete(existing)
    db.commit()


def list_secret_slots(db: Session, *, connection_id: uuid.UUID) -> list[IntegrationSecretRef]:
    return list(
        db.scalars(
            select(IntegrationSecretRef).where(IntegrationSecretRef.connection_id == connection_id)
        ).all()
    )


def list_entitlements(db: Session, *, connection_id: uuid.UUID) -> list[IntegrationEntitlement]:
    return list(
        db.scalars(
            select(IntegrationEntitlement).where(IntegrationEntitlement.connection_id == connection_id)
        ).all()
    )


def get_entitlement(
    db: Session, *, connection_id: uuid.UUID, capability_code: str
) -> IntegrationEntitlement | None:
    """The single-capability lookup PR-5's degradation logic uses via
    `app.integration.public` — `None` means "never probed or declared",
    a state the caller (app.vehicle.services.catalogue_entitlements)
    interprets, never this module: whether "unknown" defaults to granted
    or not is a policy decision for whoever is degrading, not for the
    registry that just stores what it's been told.
    """

    return db.scalar(
        select(IntegrationEntitlement).where(
            IntegrationEntitlement.connection_id == connection_id,
            IntegrationEntitlement.capability_code == capability_code,
        )
    )


def record_probed_entitlement(
    db: Session, *, connection_id: uuid.UUID, capability_code: str, granted: bool
) -> IntegrationEntitlement:
    """Upsert the one `(connection, capability)` row as `source=probed`.
    Used by `services/entitlement_probes.py`'s probes via
    `gateway.test_connection` (KAN-38 PR 2b) — what establishes an
    entitlement by observation rather than by declaration.
    """

    existing = get_entitlement(db, connection_id=connection_id, capability_code=capability_code)
    now = utcnow()
    if existing is not None:
        existing.granted = granted
        existing.source = EntitlementSource.PROBED
        existing.checked_at = now
        row = existing
    else:
        row = IntegrationEntitlement(
            connection_id=connection_id, capability_code=capability_code, granted=granted,
            source=EntitlementSource.PROBED, checked_at=now,
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    return row


def record_probe_outcome(
    db: Session,
    *,
    connection_id: uuid.UUID,
    capability_code: str,
    outcome: ProbeOutcome,
    http_status: int | None = None,
    provider_error: str | None = None,
) -> IntegrationEntitlementProbe:
    """Upsert the last probe of one licence option (KAN-918) — what «Test
    connection» shows; the entitlement itself is `record_probed_entitlement`'s,
    written only for a granted probe. `provider_error` is bounded like the call
    log's (an identifier only)."""

    row = db.scalar(
        select(IntegrationEntitlementProbe).where(
            IntegrationEntitlementProbe.connection_id == connection_id,
            IntegrationEntitlementProbe.capability_code == capability_code,
        )
    )
    if row is None:
        row = IntegrationEntitlementProbe(connection_id=connection_id, capability_code=capability_code)
        db.add(row)
    row.outcome = outcome
    row.http_status = http_status
    row.provider_error = provider_error[:120] if provider_error else None
    row.probed_at = utcnow()
    db.commit()
    db.refresh(row)
    return row


def list_probe_outcomes(db: Session, *, connection_id: uuid.UUID) -> list[IntegrationEntitlementProbe]:
    return list(
        db.scalars(
            select(IntegrationEntitlementProbe)
            .where(IntegrationEntitlementProbe.connection_id == connection_id)
            .order_by(IntegrationEntitlementProbe.capability_code)
        )
    )


def licence_option_granted(db: Session, *, connection_id: uuid.UUID, option: str) -> bool:
    """A licence option read strictly: the connection's probed row, and
    nothing else. No row is not granted. Writes nothing, so another context's
    request can ask it inside its own transaction (ADR-047)."""

    entitlement = get_entitlement(db, connection_id=connection_id, capability_code=option)
    return entitlement is not None and entitlement.granted


def vin_decode_granted(db: Session, *, connection_id: uuid.UUID) -> bool:
    """KAN-549: may this connection send a VIN query — its `vin` row."""

    return licence_option_granted(db, connection_id=connection_id, option=VIN_LICENCE_OPTION)


def valuation_granted(db: Session, *, connection_id: uuid.UUID) -> bool:
    """KAN-552: may this connection ask for a valuation — its `bewertung` row."""

    return licence_option_granted(db, connection_id=connection_id, option=VALUATION_LICENCE_OPTION)


def tenant_has_capability(db: Session, *, tenant_id: uuid.UUID, capability_code: str) -> bool:
    """The generic degradation check any screen can ask — "can THIS
    tenant currently do X" — without needing to know which provider or
    which connection backs it. Optimistic-default across every enabled
    connection the tenant holds: granted unless a connection's own
    entitlement row explicitly says otherwise, never granted at all with
    no enabled connection. This duplicates `app.vehicle.services.
    catalogue_entitlements`'s own policy deliberately (per this module's
    `get_entitlement` docstring: the registry stays neutral, each
    consuming context — here, PR-7's Sales/Valuation screens via this
    dedicated capability endpoint — owns its own degradation policy over
    the same neutral data).

    `vin_decode` (KAN-549) and `valuation` (KAN-552) are deliberate
    exceptions, handled before the generic scan (`STRICT_FEATURE_OPTIONS`):
    each follows its licence option strictly — granted only where an enabled
    connection's probed row says so; "no row" means "not granted", the
    opposite of this function's optimistic bias for every other capability.

    A feature named in `FEATURE_SHEET_LINES` is answered from its sheet
    line: `packages` and `images` read `ausstattung` rows.
    """

    strict_option = STRICT_FEATURE_OPTIONS.get(capability_code)
    if strict_option is not None:
        enabled = db.scalars(
            select(IntegrationConnection.id).where(
                IntegrationConnection.tenant_id == tenant_id, IntegrationConnection.enabled.is_(True)
            )
        ).all()
        return any(
            licence_option_granted(db, connection_id=connection_id, option=strict_option) for connection_id in enabled
        )

    capability_code = FEATURE_SHEET_LINES.get(capability_code, capability_code)

    connections = db.scalars(
        select(IntegrationConnection).where(
            IntegrationConnection.tenant_id == tenant_id, IntegrationConnection.enabled.is_(True)
        )
    ).all()
    if not connections:
        return False
    for connection in connections:
        entitlement = get_entitlement(db, connection_id=connection.id, capability_code=capability_code)
        if entitlement is not None and not entitlement.granted:
            return False
    return True


# KAN-222 (FR-A-23): the default period of «Nutzung anzeigen» and the longest
# one a request may ask for.
USAGE_DEFAULT_PERIOD_DAYS = 30
USAGE_MAX_PERIOD_DAYS = 366


@dataclass(frozen=True)
class UsageCounter:
    counter: str
    count: int


@dataclass(frozen=True)
class ConnectionUsage:
    period_from: dt.date
    period_to: dt.date
    counters: list[UsageCounter]
    # KAN-227: the tokens an AI provider reported over the period, in and
    # out; None when no request in it reported any (every non-AI provider).
    tokens_in: int | None = None
    tokens_out: int | None = None

    @property
    def total(self) -> int:
        return sum(c.count for c in self.counters)


def usage_period(period_from: dt.date | None, period_to: dt.date | None) -> tuple[dt.date, dt.date]:
    """The period asked for, calendar days in Swiss time (both inclusive):
    the trailing 30 days ending today when neither is given. A period that
    ends before it starts, or is longer than a year, is a 422."""

    today = dt.datetime.now(ZoneInfo(get_settings().session_timezone)).date()
    end = period_to or today
    start = period_from or (end - dt.timedelta(days=USAGE_DEFAULT_PERIOD_DAYS - 1))
    if start > end:
        raise UnprocessableEntityError(
            "The period ends before it starts.", details={"reason": "usage_period_reversed"}
        )
    if (end - start).days + 1 > USAGE_MAX_PERIOD_DAYS:
        raise UnprocessableEntityError(
            f"A usage period is at most {USAGE_MAX_PERIOD_DAYS} days.",
            details={"reason": "usage_period_too_long", "maxDays": USAGE_MAX_PERIOD_DAYS},
        )
    return start, end


def _usage_window(connection_id: uuid.UUID, since: dt.datetime, until: dt.datetime) -> tuple:
    """One connection's call-log rows in `[since, until)`: a range on
    `ix_integration_call_log_connection_id_created_at` (KAN-777, KAN-781)."""
    return (
        IntegrationCallLog.connection_id == connection_id,
        IntegrationCallLog.created_at >= since,
        IntegrationCallLog.created_at < until,
    )


def _usage_counts_query(connection_id: uuid.UUID, since: dt.datetime, until: dt.datetime):
    """Requests only (KAN-918): a row `metering.provider_request` wrote carries
    `cost_units` (1, or 0 for a login); a `call_capability` block that sent no
    request keeps its own row for diagnosis, without one, and is not counted."""

    return (
        select(IntegrationCallLog.capability, func.count())
        .where(*_usage_window(connection_id, since, until), IntegrationCallLog.cost_units.is_not(None))
        .group_by(IntegrationCallLog.capability)
    )


def _usage_tokens_query(connection_id: uuid.UUID, since: dt.datetime, until: dt.datetime):
    return select(func.sum(IntegrationCallLog.tokens_in), func.sum(IntegrationCallLog.tokens_out)).where(
        *_usage_window(connection_id, since, until)
    )


def get_usage(
    db: Session, *, connection: IntegrationConnection, period_from: dt.date, period_to: dt.date
) -> ConnectionUsage:
    """KAN-222 (FR-A-23, Anto 2026-11-14 Q1 A: counts only, never CHF): the
    connection's requests in the period, per counter, from
    `integration_call_log` directly. The counter is the name the log records
    — since KAN-486 one row per provider request under the provider's own
    operation name (`caption_code`, `FtpUpload`, `oauth_token`, …), written by
    each adapter through `metering.provider_request`; a block that sent no
    request keeps a row under its call label (`access_check`) that is not
    counted — it is no request (KAN-918). Shown verbatim, never
    translated, and indicative only (I-2/I-3): the provider's own count is
    the one that bills."""

    zone = ZoneInfo(get_settings().session_timezone)
    since = dt.datetime.combine(period_from, dt.time.min, tzinfo=zone)
    until = dt.datetime.combine(period_to + dt.timedelta(days=1), dt.time.min, tzinfo=zone)
    rows = db.execute(_usage_counts_query(connection.id, since, until)).all()
    counters = sorted((UsageCounter(counter=name, count=int(n)) for name, n in rows), key=lambda c: (-c.count, c.counter))
    tokens_in, tokens_out = db.execute(_usage_tokens_query(connection.id, since, until)).one()
    return ConnectionUsage(
        period_from=period_from,
        period_to=period_to,
        counters=counters,
        tokens_in=int(tokens_in) if tokens_in is not None else None,
        tokens_out=int(tokens_out) if tokens_out is not None else None,
    )
