---
paths:
  - "app/sales/services/deal.py"
  - "app/sales/api/deals.py"
  - "tests/sales/*deal_list*"
  - "tests/sales/test_kan1788*"
  - "frontend/apps/dms/src/modules/sales/pages/SalesListPage*"
  - "frontend/apps/dms/src/modules/sales/**/salesViews*"
  - "frontend/apps/dms/src/modules/sales/components/dealRowMenu*"
---
<!-- Maintainer note. Split out of sales-screens.md with KAN-1649's batch (2026-12-28; KAN-1051).
Last verified against main@459bda06 (2026-12-27). -->

# The Sales list and its row menu

- **The tabs** (Anto, 24.12.2026, C; `salesViews.ts`): Alle, Meine (`ownerUserId` = me), Offerten, Verträge, «Nicht zugewiesen», Fahrzeug geändert, Übergaben, one at a time; the «Verantwortlich» column.
- **The Sales list's search finds a deal by its cancelled contract** (Anto, KAN-1788): the whole number, in any
  letter case, lists the offer's one row, which says «Vertrag … storniert» beside its number — only when that number is
  why it is listed (`DealRead.cancelledContractNumber`, `services/deal.py`). Drafts stay hidden.
- **«Vertrag erstellen» from an offer** (KAN-921, `dealRowMenu.tsx`): a sent offer's primary
  and row (KAN-944: contracted → «Vertrag öffnen», cancelled → «Offerte kopieren»).
