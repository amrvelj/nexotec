---
paths:
  - "frontend/apps/dms/src/modules/sales/**"
  - "frontend/apps/dms/src/modules/stock/pages/StockDetailPage.*"
  - "frontend/apps/dms/src/modules/*/pages/*.createOffer.render.test.tsx"
  - "frontend/apps/dms/src/modules/contact/pages/contactScreens.salesEntitlement*"
  - "frontend/apps/dms/src/modules/valuation/components/CreateOfferFromValuationAlert.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/OffersContractsTab.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/offersContracts*"
  - "frontend/apps/dms/src/shared/useDebouncedNumberField.ts"
  - "frontend/apps/dms/src/shared/useSaveQueue.ts"
  - "frontend/apps/dms/src/modules/valuation/hooks/useCreateOfferFromValuation.ts"
  - "frontend/packages/ui-kit/src/components/Sales*"
  - "frontend/packages/ui-kit/src/components/DocumentPreview.tsx"
---
<!-- Maintainer note. PRD-Sales v2, ADR-059, ADR-061, ADR-063, ADR-083. Moved out of sales.md by
KAN-615 (2026-11-13); screens outside src/modules/sales/ listed by file. Last verified against main@e3ef324 (2026-12-21). -->

# Sales screens: the offer workspace, the contract page, the Sales list

- **Both deal workspaces send their saves through `shared/useSaveQueue.ts`**: one after the
  other, each with the version the previous one returned, a refused save said and never retried.
  The trade-in form and removal refuse one changed since they opened; unchanged, a stale save is
  sent once more (`useOpenedTradeIn`).
- **Nothing is signed or generated over an unsaved figure** (ADR-063): «Vertrag bestätigen» and
  its page's «Dokument erzeugen» are disabled while a deal edit is unsaved or in flight; «Offerte
  generieren» waits for the same: pale, never disabled, it says why.
- **The offer workspace is a process** (ADR-378, KAN-1208): on the kit's process bar, «Später
  weitermachen» leaves (back, else to the Sales list) once a pending edit is saved; a refused save,
  a figure held (`onHeldChange`) or a trade-in not saved (both focused) keeps the page. «Offerte generieren»
  is `mainAction`, the only filled button. Not ready, in order: a live contract, a do-not-contact
  buyer (missing parts beside it), missing parts, a held figure, an unsaved edit; an early press
  says it and focuses that part (`data-offer-part`).
- **«Zuletzt begonnen»** (KAN-1695, `RecentDraftsCard.tsx`), the one place that shows a draft: on a new offer nothing was
  entered in, the user's own drafts (at most five); gone for good at the first entry. «Weiterfahren» replaces the empty
  offer in the history, so the way out leads to where the user came from.
- **The five pricing inputs never send a negative figure** (base price, discount, the three
  leasing figures): `useDebouncedNumberField`'s `nonNegative` holds one like a partial entry —
  shown as typed, marked `common.notNegative`, never committed. The inputs still take «-» (an
  input refusing it would empty itself, and that clear would be saved). Its `max` holds a discount
  above the price the same way (KAN-1328). A price of CHF 0.00 still
  shows the pricing container as "in progress".
- **An offer with a live contract** (sales.md) renders read-only in the draft workspace — disabled
  fieldsets over every write control, «Offerte generieren» pale with the reason — under a
  banner naming the contract with «Vertrag öffnen»; a save refused `offer_has_contract` is worded
  in that banner's sentence. What only shows stays live: the contact, vehicle and pricing
  containers take `readOnly` themselves (`LockedWhile.tsx` around their writes), so the contact's
  overlay, the stock number and «Lagerbestand öffnen» still open. On a sent offer the seller picker
  and «Übernehmen» are disabled before the click (`OfferRead.liveContractId`/`Number`), and
  «Dokument erzeugen» is disabled and says why.
- **The responsible seller:** `DealOwnerSelect` on the offer workspace, the sent offer and the
  pending contract; «Übernehmen» is one action (`modules/sales/components/dealRowMenu.tsx`) in the Sales list's
  row menu, both detail overflows and the embedded deals grid (KAN-953; ADR-061; it reads every page, `fetchEveryPage`, ADR-264) and takes an unassigned open deal for the signed-in
  user. The Sales list's tabs (Anto, 24.12.2026, C; `salesViews.ts`): Alle, Meine (`ownerUserId` = me), Offerten, Verträge, «Nicht zugewiesen», Fahrzeug geändert, Übergaben, one at a time; the «Verantwortlich» column.
- **The Sales list's search finds a deal by its cancelled contract** (Anto, KAN-1788): the whole number, in any
  letter case, lists the offer's one row, which says «Vertrag … storniert» beside its number — only when that number is
  why it is listed (`DealRead.cancelledContractNumber`, `services/deal.py`). Drafts stay hidden.
- **The stock number is on screen** (Anto): «Lagernummer S-…» (`InventoryNumberLink`) beside the car
  in the offer workspace's and the pending contract's vehicle container and in the header of a sent
  offer and of a contract past editing, opening the stock detail as an overlay (ADR-059); on the
  Sales grid an optional «Lagernummer» column, hidden by default, sortable.
- **The buyer is picked inside a pending contract** as on the offer (`DealContactContainer`,
  shared). The stock detail's «Vertrag erstellen» creates a pending contract with the car;
  «Offerte erstellen» creates an offer and then sets the same car.
- **«Vertrag erstellen» from an offer** (KAN-921, `dealRowMenu.tsx`): a sent offer's primary
  and row (KAN-944: contracted → «Vertrag öffnen», cancelled → «Offerte kopieren»).
- **The contract page** («Rechnung anfordern», «Vertrag bestätigen»): `sales-contract-screens.md`.
- **A draft's car, buyer and trade-in change and come off** (KAN-948, KAN-1331): their cards carry
  «ändern» (a trade-in's only if entered by hand) and «entfernen» (a trade-in's asks first)
  while the deal is editable (`LockedWhile`); `contactId: null` clears the
  buyer, `vehicleSource: null` on the offer or contract PATCH takes the car off with its snapshot,
  factory-option lines and price build-up (`deal_editing._remove_vehicle`; discount and accessories
  stay). Internal cost and margin sit behind `ProgressiveDisclosure`, closed on every load.
- **The offer's parts in any order** (ADR-380 (2), KAN-1260; Anto, 22.12.2026): above the cards the
  kit's `ProcessParts` row — contact, vehicle, pricing, trade-in — each tile open or done from the
  server's `containers`, a done one naming what was chosen, a click jumping to its card. The
  trade-in is «Freiwillig» until one is attached and never holds «Offerte generieren» back: sending
  waits for contact, vehicle and pricing, and the bar names each open one as a link to its card.
  A valuation attached to an offer without a contact brings its contact (the contact card's own
  PATCH, after the attach); an offer with a contact keeps it, and the card says in whose name the
  valuation is. The contract's cards are unchanged.
