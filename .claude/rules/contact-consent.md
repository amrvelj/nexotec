---
paths:
  - "app/contact/services/message_recipient.py"
  - "app/contact/services/no_advertising.py"
  - "app/contact/services/contact_channels.py"
  - "app/contact/services/contact_merge.py"
  - "app/contact/services/contact_refs.py"
  - "app/contact/public.py"
  - "app/platform/documents/services/message_types.py"
  - "app/integration/services/message_delivery.py"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/NoAdvertising*"
  - "tests/contact/test_kan217_message_recipient.py"
  - "tests/contact/test_kan1683*"
---
<!-- Maintainer note. PRD-Contacts FR-23, D-17; Dealer Administration FR-A-52/53; KAN-217, KAN-1683.
Split out of contact.md by KAN-1683 to keep it within its budget. Last verified 2026-12-26. -->

# Contacts — consent and what may be sent

- **One verdict, `contact.public.message_recipient`** (KAN-217): where a message on a channel goes and whether it
  may. The caller never copies a contact's marks to decide (`test_kan217_delivery_takes_contacts_verdict.py`). It
  also gives the letter opening (`letter_salutation.py`). Merged refuses every send; every send needs a usable row (Q1 A).
- **Transactional** (an offer, a contract): nothing more — «Nicht kontaktieren» and «Keine Werbung» let it through
  (Anto, KAN-217 option 2).
- **Marketing:** refused by «Nicht kontaktieren» (`contact_do_not_contact`) and «Keine Werbung»
  (`contact_no_advertising`), whatever the gates say; then D-17's three gates: `marketingConsent` (the revDSG legal
  basis) · the channel's `consentGranted` with `consentScope = marketing` (`channel_authorises_marketing`) · `newsletter`.

## «Keine Werbung» (KAN-1683, ADR-NEW-1683)
- **The mark is the time it was set** (`contact.no_advertising_at`, with `no_advertising_by_id`), so mark and day
  cannot disagree; `noAdvertising` is derived. Written only by `services/no_advertising.py`; create and PATCH take the
  mark alone, **the day and the person are the server's**. Ticking a set mark keeps both; removing clears them (the audit row
  keeps them); setting it again is a new day.
- Every contact's, not the customer role's data: whoever writes `contacts` sets it. The person is named on read
  (ADR-093), never stored as a label.
- **A merge** leaves the survivor marked when either side was; when both were, the **later** day stays with its
  person (fewer earlier yeses count). Audited on the survivor (`update`, reason `contact_merged`) and in the merge
  (`noAdvertisingCarried`). A PATCH of the mark takes the row lock, so one read before such a merge is a 409.
- Read by other contexts as `ContactRef.no_advertising_at`.
