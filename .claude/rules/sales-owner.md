---
paths:
  - "app/sales/services/ownership.py"
  - "app/sales/services/deal_projection.py"
  - "tests/sales/*owner*"
  - "frontend/apps/dms/src/modules/sales/components/deal-workspace/DealOwnerSelect*"
  - "frontend/apps/dms/src/modules/sales/components/dealRowMenu*"
---
<!-- Maintainer note. Split out of sales.md and sales-screens.md with KAN-1649's batch (2026-12-28), whose sales
scenario had 481 bytes left (KAN-1051). Last verified against main@459bda06 (2026-12-27). -->

# The responsible seller of a deal

- `owner_user_id` + label on offer, contract and deal (rule 2): the creator by default when they
  act in the Betrieb (`platform.public.get_active_user_acting_in` — homed or an active member,
  active or invited; the contact advisor's rule too), a colleague after a hand-over, nobody once a
  leaver's deals went to the unassigned queue (open offers and pending contracts; drafts stay
  hidden). `created_by` stays who typed it (A-RULE-5). The PATCH takes `ownerUserId` (422 for
  someone who cannot act there); alone, also on an open offer without a live contract and on a
  pending contract priced without inputs. A contract takes its offer's seller only while that
  seller is active or invited, else its creator. `services/ownership.py` is Sales' ownership
  provider (`platform-users.md`, D-A-35). The labels follow a rename overnight
  (`events-worker.md`); the buyer's name and language move on open work only, signed work keeps
  its name, and an offer with a live contract of its own buyer mirrors it. `contact_locality`
  stays unfilled (ruled).
- **The responsible seller:** `DealOwnerSelect` on the offer workspace, the sent offer and the
  pending contract; «Übernehmen» is one action (`modules/sales/components/dealRowMenu.tsx`) in the Sales list's
  row menu, both detail overflows and the embedded deals grid (KAN-953; ADR-061; it reads every page, `fetchEveryPage`, ADR-264) and takes an unassigned open deal for the signed-in
  user.
