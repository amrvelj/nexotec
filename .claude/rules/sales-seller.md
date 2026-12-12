---
paths:
  - "app/sales/services/ownership.py"
  - "app/sales/services/owner_label.py"
  - "tests/sales/test_sales_owner*.py"
  - "tests/sales/test_sales_seller_only_write.py"
---
<!-- Maintainer note. Split out of sales.md by KAN-1138 (2026-12-12) for the full-stack sales
scenario's byte budget; the text is sales.md's as it stood at main@cdcfcf4. -->

# Sales: the responsible seller

Anto's rulings.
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

