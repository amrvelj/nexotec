---
paths:
  - "app/contact/services/contact_channels.py"
  - "app/contact/services/addresses.py"
  - "app/contact/services/projections.py"
  - "app/contact/services/message_recipient.py"
  - "app/contact/services/invoice_address.py"
  - "app/contact/services/contact.py"
  - "app/contact/models/contact.py"
  - "app/contact/schemas/contact.py"
  - "app/contact/api/contacts.py"
  - "app/contact/public.py"
  - "alembic/versions/customer/**"
  - "tests/contact/test_contact_channels.py"
  - "tests/contact/test_consent_scope.py"
  - "tests/contact/test_kan1582_primary_of_type.py"
  - "tests/contact/test_kan1098_invoice_address_group.py"
  - "tests/contact/test_kan779_address_patch_judges_postal_code.py"
  - "tests/contact/test_kan789_channel_patch_refuses_null_on_required_fields.py"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactPointsEditor.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactChannelsSummary.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/contactPointRowLabels.ts"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/contactChannels*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/contactPoints*"
  - "app/contact/services/contact_common.py"
  - "app/contact/services/contact_merge.py"
  - "app/contact/services/contact_grid.py"
  - "app/contact/services/contact_search.py"
  - "tests/contact/test_contact.py"
  - "frontend/apps/dms/src/modules/contact/components/ContactCreateFlow.tsx"
  - "frontend/apps/dms/src/modules/contact/contactOptions.ts"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactDetailContent.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/OverviewTab.tsx"
---
<!-- Maintainer note. Split out of contact.md by KAN-1908 (2027-01-02), which was nearly full (11,905 of
12,000 bytes); the rulings are unchanged. ADR-067. -->

# Contacts: phones, e-mails and addresses

## Contact channels (ADR-067) — child records, not columns
- `contact_phone`, `contact_email`, `contact_address`: one row per value, with a type, a label,
  `isPrimary` with **exactly one primary per type-group** (kept transactionally on every create,
  update and delete — re-elect when a primary goes), `validFrom`/`validTo`, `doNotUse` with a
  reason, and **consent per channel** with source and timestamp. One helper for all three,
  `_prepare_primary_change` (`services/contact_channels.py`).
- **Changing a row's type settles both type-groups** (Anto): the group it leaves re-elects; in the
  group it joins, `isPrimary: true` in the same PATCH makes it primary, otherwise the existing
  primary stays — a type change never silently demotes another row; a group with none elects it. A
  row the same PATCH closes or flags `doNotUse` never takes the flag.
- A create elects its row when the group has no **usable** primary; an existing usable primary is
  never demoted by a create that does not ask. **Reopening** a row (`validTo: null`, `doNotUse:
  false`) settles its group the same way — the existing usable primary keeps the flag unless the
  PATCH says `isPrimary: true` (Anto, KAN-349). Usability is judged after the PATCH:
  `isPrimary: true` on a closed or `doNotUse` row never unsets the group's usable primary.
- **A contact keeps at least one usable phone or email** (FR-03): closing, flagging or deleting
  the last usable one is refused; a row already unusable is never refused.
- The six contact projections (`phoneMobile`, `phoneLandline`, `phoneWork`, `email`,
  `emailSecondary`, `address`) are **read-model projections, never stored**: the flagged primary
  among usable rows, else the oldest usable, else null; `email` personal else work;
  `emailSecondary` work when distinct. **Never add a flat column.** One copy of the per-type rule,
  `projections.primary_of_type` (in SQL `_FIRST_OF_TYPE`, `models/contact.py`), for the projections, the recipient, the invoice address and
  `contact.public.contact_phone_to_call`. That read checks no group: its caller hands in a contact
  it already holds under its own tenant scope (the order's), never an id from a path or body.
- `consentScope` (marketing / invoicing / service; required on a new grant, NULL on a legacy row
  reads as marketing) and `consentSource` (form / counter / web / phone) — FR-23.
