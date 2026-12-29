---
paths:
  - "frontend/apps/dms/src/modules/sales/pages/ContractDetailPage*"
  - "frontend/apps/dms/src/modules/sales/components/contract-detail/**"
  - "frontend/apps/dms/src/modules/sales/test/confirmContract.ts"
  - "frontend/apps/dms/src/modules/sales/test/cancelContract.ts"
  - "frontend/apps/dms/src/modules/sales/components/deal-workspace/DealDepositFields.tsx"
---
<!-- Maintainer note. PRD-Sales v2 (FR-S-11), ADR-061, ADR-408. Split out of sales-screens.md by KAN-1563
(2026-12-25): the rules only the contract page's own files need; sales-screens.md loads beside this file
for them. Last verified against main@6df7f04 (2026-12-25). -->

# Sales screens: the contract page

- **«Rechnung anfordern»** is the contract page's primary action on a confirmed contract
  (`RequestInvoiceDialog`: the plate of «Einlösung», read-only; while that has none, the plate and canton or «ohne
  Kontrollschild», which the list has then; nothing «Ohne Einlösung»; a plate current on another car asks before it moves). Once requested it stays visible but disabled, naming the day, and the header
  carries «Rechnung angefordert am … von …» (KAN-1176: `invoiceRequestedByLabel`, the name as it stood; the day alone
  on a contract requested before).
- **«Eintausch ist da»** (`TradeInArrival`; KAN-1566, FR-S-33): a line of a signed contract with a trade-in, never of a
  legacy one; one click notes it and asks nothing, «Zurücknehmen» only on a seller's own note.
- **«Vertragstexte»** (`ContractTermsSection`; KAN-1329, FR-S-15): while pending, the seller picks the warranty and the
  payment line and reads what will print in the contract's language, Nexotec's samples marked «Vorlage — bitte prüfen»;
  own wording is entered in Verwaltung › Betrieb › Standardtexte (A-RULE-0). A text that cannot print,
  or a missing reservation of ownership or AGB, disables «Vertrag bestätigen».
  A signed contract shows the words it was signed with.
- **«Vertrag bestätigen» asks once** (`ConfirmContractDialog`; KAN-1563, Anto 24.12.2026, A; FR-S-11):
  what it does (signed, frozen, the car reserved), «Unterzeichnet am: heute» shown and never
  editable, the delivery day optional (it fills «Übergabe»). A signed contract shows «Unterzeichnet am»,
  and the document the signing wrote, selected in place of the one before it (KAN-955);
  «Senden» is off while the document list is read again or could not be. Disabled, «Vertrag bestätigen» says
  «wird gespeichert» only while something is: an entry no save will come for (a held or refused figure, a due
  day without an amount; `onHeldChange`) is named instead.
- **The deposit** (KAN-1376): while pending «Anzahlung» and «Zahlbar bis» close the Preisaufbau
  (`DealDepositFields`), only where something is left to pay, the hint telling it from the leasing's;
  signed, the region «Übergabe» (`HandoverDeposit`) shows it, «Anzahlung überfällig» once its day has
  passed, and sets or raises it («nach Vertragsabschluss vereinbart am … von …»). Refused
  over itself it stays typed, the reason beside its field; another edit refused over it says so above
  (`depositRefusalText`).
- **«Einlösung»** (KAN-1378; `HandoverRegistration`, below the deposit): who registers, the points, the
  keeper and the remark, each control saving on its own through `useContractRegistration` (one save after the
  other; the next takes the version our own last one returned, never one read from the cache). A car without
  its vehicle record shows the note and disabled points. The plate (KAN-1379; `RegistrationPlate`) goes with every save of
  its point; the question about another car stands at the point that asked it, «Eingelöst am» too; a change of who registers
  asks nothing and names the car to end it at.
- **A cancelled sale lists what is done of its registration** (`RegistrationDone`; KAN-1379, FR-S-32), in the dialog and
  on the contract after it: a cancellation takes nothing back at the Strassenverkehrsamt, nor the plate off the car.
- **A car another contract holds** (`ReservedCarRefusal`; KAN-1588): the refusal at the creation, the change of car and «Wieder
  öffnen» names that contract, its number a link for a role that reads contracts.
- **«Stornieren …» asks in a dialog** (`CancelContractDialog`; KAN-1330, FR-S-11): the reason, and only what this contract
  undoes: a reserved car (`reservationId`, or a signed configured car, whose reservation is Stock's), an unsigned
  contract's trade-in valuation, a signed one's trade-in car (`tradeInCar.ts`; Stock deletes or keeps it, so the
  sentence promises nothing for a car still listed or reserved; KAN-1694). A refusal stands on the page and the dialog keeps the reason under its key.
- **A cancelled contract links to its offer** (KAN-1843; Anto, 28.12.2026), «Offerte O-… öffnen» under the figures, for a
  reading role too: an offer that is a draft again stands in no list (`sales.md`).
- **What holds «Vertrag bestätigen» back stands under the header** (`ContractMissingLine`; KAN-1330), all of it, each item a
  link to its card (`data-contract-part`) or to the buyer's record. A record page: no process bar (ADR-378).
