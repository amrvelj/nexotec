"""The only surface other contexts may import from contact. Import-linter's
contract allows `app.<other-context>` to import `app.contact.public`, never
`app.contact.models` / `app.contact.services` / `app.contact.api` directly.

It hands out values, never a mapped class (KAN-123 step 5, ADR-162): a
contact is a `ContactRef`, a vehicle party a `VehiclePartyRef`; what another
context's reconciliation checks against `contact` is built here too
(`services/reconciliation_targets.py`).

`message_recipient` / `preselected_message_channel` (KAN-217) are the send
dialog's read of a contact: where a message on e-mail, SMS or WhatsApp goes
and Contacts' consent verdict for a transactional, service or marketing send (a
`MessageRecipient`, plain values, the refusal as a stable code), and the
channel the dialog opens on. SELECTs only. A service message to a contact
marked «Keine Werbung» needs his yes: the caller hands in when it was given
(`yes_given_at`, KAN-1546); `MessageRecipient.no_advertising_at` and
`ContactRef.no_advertising_at` say since when he is marked (KAN-1683).

`supplier_contact` (KAN-465) is Stock's purchase booking's read of the contact
it names as the supplier: its label, whether it holds the supplier role, and
the VAT-registration prefill. SELECTs only. Parts reads it too, and
`list_supplier_businesses` (KAN-963, ADR-267): the group's business contacts
holding the supplier role — Parts' suppliers list.

`contact_grid_schema` (KAN-461 PR-2) is the Contacts grid's served schema, for
the type generator (scripts/generate_openapi_schema.py).

`invoice_address` (KAN-964, D2 = A) is the address an invoice to a contact goes to: the
billing address if usable, else the domicile, else none. SELECTs only. It takes the caller's
group and 404s a contact of another (KAN-1098); `invoice_recipient` returns the contact's
`ContactRef` beside it, on one read of the contact (KAN-1099). `domicile_address` (KAN-1329) is the
buyer's address on an offer and a Kaufvertrag: the domicile alone (D-20), the same group check.
"""

from app.contact.models.contact import ContactLifecycleStatus
from app.contact.models.vehicle_party import VehiclePartyRole
from app.contact.ownership import ContactOwnershipProvider
from app.contact.schemas.contact import ContactVehiclePage
from app.contact.services.advisor_label import oldest_advisor_label_age_seconds, refresh_advisor_labels
from app.contact.services.contact import has_usable_domicile_address
from app.contact.services.contact_channels import channel_authorises_marketing
from app.contact.services.contact_grid import contact_grid_schema
from app.contact.services.contact_refs import (
    ContactRef,
    VehiclePartyRef,
    allocate_vehicle_party,
    contact_display_name,
    get_contact_or_404,
    list_vehicle_party_holders,
)
from app.contact.services.data_export import ContactExporter
from app.contact.services.invoice_address import (
    InvoiceAddress,
    InvoiceRecipient,
    domicile_address,
    invoice_address,
    invoice_recipient,
)
from app.contact.services.key_rotation import rotate_encryption_key
from app.contact.services.legal_basis import has_any_basis_for_group
from app.contact.services.message_recipient import (
    MessageRecipient,
    message_recipient,
    preselected_message_channel,
)
from app.contact.services.projections import contact_phone_to_call
from app.contact.services.reconciliation_targets import (
    contact_exists,
    contact_reference_check,
    vehicle_party_vehicle_check,
)
from app.contact.services.supplier_contact import (
    SupplierBusiness,
    SupplierBusinessPage,
    SupplierContact,
    list_supplier_businesses,
    supplier_contact,
)
from app.contact.services.vehicle_page import StockItemsFor, contact_vehicle_page
from app.contact.services.vehicle_party import resolve_live_contact_id
from app.contact.services.vehicle_party_labels import (
    oldest_vehicle_party_label_age_seconds,
    refresh_vehicle_party_labels,
)
from app.contact.services.vehicle_party_reads import (
    ContactSalesLabel,
    contact_in_group,
    contact_is_merged,
    get_contact_sales_labels,
    vehicles_named_by_vehicle_parties,
)

__all__ = [
    "ContactExporter",
    "ContactLifecycleStatus",
    "ContactOwnershipProvider",
    "ContactRef",
    "ContactSalesLabel",
    "ContactVehiclePage",
    "InvoiceAddress",
    "InvoiceRecipient",
    "MessageRecipient",
    "StockItemsFor",
    "SupplierBusiness",
    "SupplierBusinessPage",
    "SupplierContact",
    "VehiclePartyRef",
    "VehiclePartyRole",
    "allocate_vehicle_party",
    "channel_authorises_marketing",
    "contact_display_name",
    "contact_exists",
    "contact_grid_schema",
    "contact_in_group",
    "contact_is_merged",
    "contact_phone_to_call",
    "contact_reference_check",
    "contact_vehicle_page",
    "domicile_address",
    "get_contact_or_404",
    "get_contact_sales_labels",
    "has_any_basis_for_group",
    "has_usable_domicile_address",
    "invoice_address",
    "invoice_recipient",
    "list_supplier_businesses",
    "list_vehicle_party_holders",
    "message_recipient",
    "oldest_advisor_label_age_seconds",
    "oldest_vehicle_party_label_age_seconds",
    "preselected_message_channel",
    "refresh_advisor_labels",
    "refresh_vehicle_party_labels",
    "resolve_live_contact_id",
    "rotate_encryption_key",
    "supplier_contact",
    "vehicle_party_vehicle_check",
    "vehicles_named_by_vehicle_parties",
]
