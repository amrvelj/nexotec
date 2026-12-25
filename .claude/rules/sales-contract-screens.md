---
paths:
  - "frontend/apps/dms/src/modules/sales/pages/ContractDetailPage*"
  - "frontend/apps/dms/src/modules/sales/components/contract-detail/**"
  - "frontend/apps/dms/src/modules/sales/test/confirmContract.ts"
---
<!-- Maintainer note. PRD-Sales v2 (FR-S-11), ADR-061, ADR-408. Split out of sales-screens.md by KAN-1563
(2026-12-25): the rules only the contract page's own files need; sales-screens.md loads beside this file
for them. Last verified against main@6df7f04 (2026-12-25). -->

# Sales screens: the contract page

- **«Rechnung anfordern»** is the contract page's primary action on a confirmed contract
  (`RequestInvoiceDialog`: the plate and canton, or «ohne Kontrollschild»; a plate current on
  another car asks before it moves). Once requested it stays visible but disabled, naming the day, and the header
  carries «Rechnung angefordert am … von …» (KAN-1176: `invoiceRequestedByLabel`, the name as it stood; the day alone
  on a contract requested before).
- **«Vertragstexte»** (`ContractTermsSection`; KAN-1329, FR-S-15): while pending, the seller picks the warranty and the
  payment line and reads what will print in the contract's language, Nexotec's samples marked «Vorlage — bitte prüfen»;
  own wording is entered in Verwaltung › Standardtexte (A-RULE-0). A text that cannot print disables «Vertrag bestätigen».
  A signed contract shows the words it was signed with.
- **«Vertrag bestätigen» asks once** (`ConfirmContractDialog`; KAN-1563, Anto 24.12.2026, A; FR-S-11):
  what it does (signed, frozen, the car reserved), «Unterzeichnet am: heute» shown and never
  editable, the delivery day optional (it fills «Übergabe»). A signed contract shows «Unterzeichnet am».
