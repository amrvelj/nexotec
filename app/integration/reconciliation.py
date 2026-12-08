"""Integration's outbound cross-context references (WP-6 PR-1). Everything
here is read-only — see app.core.reconciliation for the mechanism.
Registered in app/reconciliation_runner.py's own `_JOBS` list. That
composition root itself has no scheduling trigger anywhere in this repo
today (a pre-existing, orthogonal gap predating this package — flagged,
not fixed here) — being registered means it runs whenever `run_all()` is
next actually invoked, same as every other context's own job.
"""

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.core.audit_model import AuditEvent
from app.core.encrypted_drift import EncryptedColumn, run_encryption_drift_check
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, run_reconciliation
from app.integration.models.ai_prompt import IntegrationAiPrompt
from app.integration.models.call_log import IntegrationCallLog
from app.integration.models.call_payload import IntegrationCallPayload
from app.integration.models.caption import IntegrationProviderCaption, IntegrationProviderCaptionFetch
from app.integration.models.connection import IntegrationConnection
from app.integration.models.entitlement import IntegrationEntitlement, IntegrationEntitlementProbe
from app.integration.models.google_business_profile import (
    GbpDriftCheck,
    GbpLinkState,
    GbpLocationBinding,
    GbpPhotoJob,
    GbpPhotoUpload,
    GbpPushState,
)
from app.integration.models.mail import MailLinkState, MessageDelivery, SendingIdentity
from app.integration.models.notification import IntegrationNotification
from app.integration.models.provider import IntegrationProvider
from app.integration.models.secret_ref import IntegrationSecretRef
from app.platform.public import (
    actor_reference_checks,
    dealership_reference_check,
    document_link_reference_check,
    location_reference_check,
    user_reference_check,
)

CONTEXT = "integration"

# Every Integration table with created_by / updated_by: each must name a
# platform user, or be null — the gateway and the daily jobs write null
# (KAN-243; see app.platform.public.actor_reference_checks).
ACTOR_TABLES = (
    IntegrationProvider,
    IntegrationConnection,
    IntegrationSecretRef,
    IntegrationEntitlement,
    IntegrationEntitlementProbe,  # KAN-918: written by Test connection's probes — null actors
    IntegrationCallLog,
    IntegrationCallPayload,
    IntegrationNotification,
    IntegrationProviderCaption,  # KAN-547: written by Test connection, never by a user — null actors
    IntegrationProviderCaptionFetch,  # KAN-588: written with the captions — null actors; the audit row names who
    IntegrationAiPrompt,  # KAN-227: the manager who adapted a prompt, platform staff who edited a seed
    SendingIdentity,  # KAN-215: the user who connected or disconnected a mailbox
    MessageDelivery,  # KAN-215: the author of the send
    MailLinkState,  # KAN-215: none written (no actor columns are set)
    GbpLocationBinding,  # KAN-226: the manager who linked, picked or disconnected
    GbpLinkState,  # KAN-226: none written (no actor columns are set)
    GbpPushState,  # KAN-226 PR-3: written by the push consumer only — null actors
    GbpDriftCheck,  # KAN-226 PR-4: written by the drift job only — null actors
    GbpPhotoJob,  # KAN-784: written by the photo consumers and runner only — null actors
    GbpPhotoUpload,  # KAN-784: written by the photo runner only — null actors
)


def _not_a_deleted_connection() -> ColumnElement[bool]:
    """A notification outlives its connection (KAN-494, Anto 2026-10-29,
    option A — the call log's rule, KAN-470): an id whose delete is on the
    audit trail (`connections.delete_connection` records it) is expected,
    not drift. An id that vanished without a recorded delete still is.
    """

    deleted = select(AuditEvent.entity_id).where(
        AuditEvent.entity_type == "integration_connection", AuditEvent.action == "delete"
    )
    return IntegrationNotification.connection_id.not_in(deleted)


CHECKS = [
    dealership_reference_check(
        label="integration_connection.tenant_id -> dealership.id",
        source_model=IntegrationConnection,
        source_row_id_column=IntegrationConnection.id,
        source_fk_column=IntegrationConnection.tenant_id,
        nullable=True,  # platform-scoped connections have no tenant
    ),
    # KAN-222: a bound connection names one of platform's locations (rule 2;
    # the nightly `integration.location_labels` refresh leaves an id naming
    # nothing alone, so this check is where it shows).
    location_reference_check(
        label="integration_connection.location_id -> location.id",
        source_model=IntegrationConnection,
        source_row_id_column=IntegrationConnection.id,
        source_fk_column=IntegrationConnection.location_id,
        nullable=True,  # an unbound connection serves the whole Betrieb
    ),
    ReferenceCheck(
        label="integration_secret_ref.connection_id -> integration_connection.id",
        source_model=IntegrationSecretRef,
        source_row_id_column=IntegrationSecretRef.id,
        source_fk_column=IntegrationSecretRef.connection_id,
        target_model=IntegrationConnection,
        target_id_column=IntegrationConnection.id,
    ),
    ReferenceCheck(
        label="integration_entitlement.connection_id -> integration_connection.id",
        source_model=IntegrationEntitlement,
        source_row_id_column=IntegrationEntitlement.id,
        source_fk_column=IntegrationEntitlement.connection_id,
        target_model=IntegrationConnection,
        target_id_column=IntegrationConnection.id,
    ),
    ReferenceCheck(
        label="integration_entitlement_probe.connection_id -> integration_connection.id",
        source_model=IntegrationEntitlementProbe,
        source_row_id_column=IntegrationEntitlementProbe.id,
        source_fk_column=IntegrationEntitlementProbe.connection_id,
        target_model=IntegrationConnection,
        target_id_column=IntegrationConnection.id,
    ),
    # integration_call_log.connection_id is deliberately not checked: the
    # call log outlives a deleted connection until ADR-024 retention purges
    # it (KAN-470), so a row naming no connection is expected, not drift.
    # --- WP-6 PR-6 additions ---
    ReferenceCheck(
        label="integration_call_payload.call_log_id -> integration_call_log.id",
        source_model=IntegrationCallPayload,
        source_row_id_column=IntegrationCallPayload.id,
        source_fk_column=IntegrationCallPayload.call_log_id,
        target_model=IntegrationCallLog,
        target_id_column=IntegrationCallLog.id,
    ),
    ReferenceCheck(
        label="integration_notification.connection_id -> integration_connection.id",
        source_model=IntegrationNotification,
        source_row_id_column=IntegrationNotification.id,
        source_fk_column=IntegrationNotification.connection_id,
        target_model=IntegrationConnection,
        target_id_column=IntegrationConnection.id,
        nullable=True,  # the daily support digest has no single connection
        source_where=_not_a_deleted_connection,
    ),
    # KAN-215: a mailbox and a delivery name their Betrieb and their users.
    dealership_reference_check(
        label="integration_sending_identity.tenant_id -> dealership.id",
        source_model=SendingIdentity,
        source_row_id_column=SendingIdentity.id,
        source_fk_column=SendingIdentity.tenant_id,
    ),
    user_reference_check(
        label="integration_sending_identity.owner_user_id -> user.id",
        source_model=SendingIdentity,
        source_row_id_column=SendingIdentity.id,
        source_fk_column=SendingIdentity.owner_user_id,
        nullable=True,  # the Betrieb's shared mailbox has no owner
    ),
    dealership_reference_check(
        label="integration_message_delivery.tenant_id -> dealership.id",
        source_model=MessageDelivery,
        source_row_id_column=MessageDelivery.id,
        source_fk_column=MessageDelivery.tenant_id,
    ),
    user_reference_check(
        label="integration_message_delivery.author_user_id -> user.id",
        source_model=MessageDelivery,
        source_row_id_column=MessageDelivery.id,
        source_fk_column=MessageDelivery.author_user_id,
    ),
    # KAN-795: the secure link an SMS or WhatsApp message carried names
    # platform's row (nothing purges a link). The delivery's `contact_id` is
    # Contacts' to check — it sits above integration (ADR-131), so the check
    # is in app/contact/reconciliation.py, built by
    # `services/reconciliation_sources.py`. Its `document_id` stays unchecked:
    # its owner is whichever module registered the message type.
    document_link_reference_check(
        label="integration_message_delivery.document_link_id -> document_link.id",
        source_model=MessageDelivery,
        source_row_id_column=MessageDelivery.id,
        source_fk_column=MessageDelivery.document_link_id,
        nullable=True,  # an e-mail carries the document as an attachment, no link
    ),
    # KAN-226: a Business Profile binding names its Betrieb and its location.
    dealership_reference_check(
        label="integration_gbp_location_binding.tenant_id -> dealership.id",
        source_model=GbpLocationBinding,
        source_row_id_column=GbpLocationBinding.id,
        source_fk_column=GbpLocationBinding.tenant_id,
    ),
    location_reference_check(
        label="integration_gbp_location_binding.location_id -> location.id",
        source_model=GbpLocationBinding,
        source_row_id_column=GbpLocationBinding.id,
        source_fk_column=GbpLocationBinding.location_id,
    ),
    # KAN-226 PR-3: what the push consumer records names its Betrieb.
    dealership_reference_check(
        label="integration_gbp_push_state.tenant_id -> dealership.id",
        source_model=GbpPushState,
        source_row_id_column=GbpPushState.id,
        source_fk_column=GbpPushState.tenant_id,
    ),
    # KAN-226 PR-4: what the drift job records names its Betrieb.
    dealership_reference_check(
        label="integration_gbp_drift_check.tenant_id -> dealership.id",
        source_model=GbpDriftCheck,
        source_row_id_column=GbpDriftCheck.id,
        source_fk_column=GbpDriftCheck.tenant_id,
    ),
    # KAN-784: the photo queue and the upload record name their Betrieb.
    # `integration_gbp_photo_upload.asset_id` is deliberately not checked:
    # an image removed in Nexotec stays at Google (Anto, 2026-11-21), and
    # its upload row with it, so an id naming no image is expected (ADR-209).
    dealership_reference_check(
        label="integration_gbp_photo_job.tenant_id -> dealership.id",
        source_model=GbpPhotoJob,
        source_row_id_column=GbpPhotoJob.id,
        source_fk_column=GbpPhotoJob.tenant_id,
    ),
    dealership_reference_check(
        label="integration_gbp_photo_upload.tenant_id -> dealership.id",
        source_model=GbpPhotoUpload,
        source_row_id_column=GbpPhotoUpload.id,
        source_fk_column=GbpPhotoUpload.tenant_id,
    ),
    *actor_reference_checks(*ACTOR_TABLES),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)


# KAN-828 PR-1: a provider call's stored payload (the call log) — a value that
# no longer decrypts is a finding (`app.core.encrypted_drift`).
ENCRYPTED_COLUMNS = (EncryptedColumn("integration_call_payload", IntegrationCallPayload.id, IntegrationCallPayload.payload),)


def run_encryption_drift(db: Session) -> ReconciliationRun:
    return run_encryption_drift_check(db, context=CONTEXT, columns=ENCRYPTED_COLUMNS)
