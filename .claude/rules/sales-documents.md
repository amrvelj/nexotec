---
paths:
  - "app/sales/services/document.py"
  - "app/sales/services/document_basics.py"
  - "app/sales/services/contract_terms.py"
  - "app/sales/services/message_send.py"
  - "app/sales/api/documents.py"
  - "app/sales/schemas/document.py"
  - "app/sales/models/document.py"
  - "tests/sales/test_sales_document*.py"
  - "tests/sales/test_kan717_sales_document_location.py"
  - "tests/sales/test_kan1329_*.py"
  - "tests/cross_context/test_kan217_*.py"
  - "tests/architecture/test_margin_never_in_rendered_document.py"
  - "frontend/apps/dms/src/modules/sales/components/DocumentSendDialog*"
  - "frontend/apps/dms/src/modules/sales/components/SalesDocumentsSection*"
  - "frontend/apps/dms/src/modules/sales/components/SalesVersionsSection*"
---
<!-- Maintainer note. ADR-047, ADR-051, ADR-063, ADR-204; Dealer Administration D-A-41, FR-A-51–54.
Split out of sales.md by KAN-800 (2026-11-25) for the scenario budget (KAN-743's precedent).
Last verified against main@e3ef324 (2026-12-21). -->

# Sales documents: rendering, wording, sending

- **ADR-063** — build (at once when «Offerte generieren» opens, KAN-1331), then review the rendered
  document in the **contact's correspondence language** with the seller-only margin panel beside it, never on it
  (`test_margin_never_in_rendered_document.py`). No contact language: the Betrieb's own default
  (Contacts FR-13), never a silent German.
- **A cancelled deal prints no new document** (KAN-1034 the offer, `offer_cancelled`; KAN-1047 the
  contract, `contract_cancelled`; Anto, 2026-12-15): 409 with its reason, «Dokument erzeugen» disabled
  with it on the page; the versions printed before stay listed and open.
- **A draft's document names no number** (KAN-1695, ADR-507): its frozen content holds `NUMBER_AT_PRINT`, filled at
  each print as the watermark is, so the document the seller checked is the one kept, with its number once the offer
  has one. Until then the title is «Offerte» and `{{document.number}}` prints «(Nummer folgt)»; it cannot be sent
  (409 `offer_not_generated`).
- **The wording is the Betrieb's standard text**: offer intro and footer, contract footer, through
  `platform.public.render_standard_text` with Sales' facts; a token Sales cannot fill fails the
  generation before anything is written (a contract being created: `sales-contracts.md`). Sales holds no text column (ADR-051,
  `platform-documents.md`).
- **What offer and Kaufvertrag print alike** (KAN-1329, ADR-436): the car's facts (VIN, Stammnummer, first
  registration, mileage, colour, condition, chosen options) from the `vehicle_snapshot`, the buyer's domicile
  (`contact.public.domicile_address`, D-20), the trade-in car, the leasing figures (`financing_of`), each accessory by
  name, the Swiss day. One «Fahrzeugpreis» where the car has one price; «Grundpreis» and «Listenpreis» only where
  they differ. An option prints once: in the price lines, or under «Ausstattung». `services/car_facts.py` completes an
  unsigned deal's snapshot at each print and at signing: VIN, Stammnummer and first registration follow the car
  while its configuration still bears the frozen name (KAN-955: never one car's name with another's VIN);
  mileage, colour and options wait for «Aktualisieren» (ADR-115). No version bump; a missing snapshot stays missing.
- **The trade-in car's first registration and mileage** (KAN-1621, ADR-500) are its valuation's, frozen on the deal
  when the valuation is attached (`trade_in.py::_take_facts`, one writer), gone with it, and in the version row. A deal
  that kept its own car beside another car's valuation (possible before KAN-1786) gets neither. An unsigned deal that took its valuation before the
  columns existed takes them at the next print or at signing; a contract signed without them prints none.
- **The Kaufvertrag's legal texts** (KAN-1329, Anto 2026-12-22, A; FR-S-15, ADR-437; `services/contract_terms.py`)
  print above the signatures: the seller's warranty and payment line, reservation of ownership, AGB, all the Betrieb's
  `contract` texts. The contract holds the picked code only (`warrantyTextCode`, `paymentTextCode`; null = the Betrieb's
  default line); a pick no longer listed refuses print and signing (409 `contract_text_unavailable`), never swapped.
  The reservation of ownership and the AGB are always on it: neither can be switched off (KAN-1670); with none to print, print and signing refuse (409 `contract_text_missing`).
  **Signing freezes the wording** in the confirmed version's `terms`; a signed contract prints those words, one signed
  before them none. `GET …/contracts/{id}/terms` feeds the page. The offer prints none of them.
- **Sending a document** (KAN-217, ADR-204): `POST /v1/sales/documents/{id}/send`
  (`services/message_send.py`) takes Contacts' recipient and verdict (`contact.public.message_recipient`;
  a refusal is 409 `recipient_refused`, nothing sent), the library's text in the contact's language
  (WhatsApp sends the approved template exactly, 422 `whatsapp_text_fixed`), attaches the PDF to an
  e-mail or a secure link (`platform.public.issue_document_link`) to SMS/WhatsApp, and delivers through
  `integration.public.deliver_message` (`integration-channels.md`). Each side commits its own work
  (ADR-047); Sales writes nothing, and an unused link expires in 14 days.
  It asks the right to write the deal beside `contact_send_dialog` (KAN-1841; Anto, 2026-12-28): `sales_offers` for an
  offer's document, `sales_contracts` for a contract's, after the document is found (404 first); «Senden» follows it.
- **Versions (FR-S-13; KAN-928 PR-3, ADR-352).** Each generated document writes one immutable row,
  `sales_offer_version` / `sales_contract_version` (`services/versions.py`), in the document's transaction:
  the vehicle snapshot, the pricing build-up, the trade-in and a contract's legal texts as JSON, the actor and his name as they
  stood; a contract's signing writes its final row (`kind=confirmed`, no document). Editing a draft
  writes none. Append-only (ADR-276), but for the versions of an untouched draft the daily job deletes with it (KAN-1695); no
  backfill of older generations. `GET /v1/sales/{offers|contracts}/{id}/versions`,
  newest first, 404 as the documents list; the detail's «Versionen» section compares one with the current deal
  and names its «Dokument n» (`DocumentRead.version`, numbered apart: a signing takes a version of its own; KAN-1330).
