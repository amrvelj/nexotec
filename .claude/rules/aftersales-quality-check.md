---
paths:
  - "app/aftersales/services/quality_checks.py"
  - "app/aftersales/services/workshop_status.py"
  - "app/aftersales/services/order_read.py"
  - "app/aftersales/api/service_orders.py"
  - "alembic/versions/aftersales/*kan815*"
  - "alembic/versions/aftersales/*kan1103*"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/HistoryTab*"
  - "tests/aftersales/test_kan815_quality_check.py"
  - "tests/aftersales/test_kan1103_self_check.py"
  - "frontend/apps/dms/src/modules/aftersales/components/order-closing/QualityCheck*"
---
<!-- Maintainer note. KAN-815, KAN-880, KAN-888, KAN-891, KAN-1103; section 3.6, D10, checks 32-34 and ruling 227 of
«Build slice 1 - the order backbone» https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74; ADR-244, ADR-346.
Split out of `aftersales.md` for its byte budget (KAN-1103). Last verified against main@e3ef324 (2026-12-21). -->

# Aftersales: the quality check

- **The quality check (KAN-815; section 3.6, D10; `services/quality_checks.py`).** `service_order_quality_check`,
  append-only (passed, the note — required on a fail —, who with the name frozen, when); `POST
  /service-orders/{id}/quality-checks` (row `service_orders`, If-Match, history `service_order_quality_checked`), refused
  frozen, `…_check_work_not_done`, `…_check_not_needed`, `…_check_passed_holds` (no further check while a pass holds;
  KAN-880, Anto B), and for anybody with a clock entry on the order who gives no reason
  (`service_order_checker_clocked`, ruling 43: the clocks, never a role). With `selfCheckReason` he checks it as a
  «Selbstkontrolle» (ruling 227, KAN-1103): `self_check` + `self_check_reason` on the check (a CHECK constraint ties them),
  the history row's `selfCheck`/`selfCheckReason`, the read's `qualityCheckSelf` (the reader clocked, asked only while a
  check is offered); `aftersales.public.self_checks_of_day` for the Geschäftsführer's daily view (a query, ADR-346). «Prüfung nötig» is `checkNeeded` on a labour
  position (D13). The status reads the latest check that **still holds** — no recorded acceptance, clock start or labour
  done after it (decision 84): passed → checked, failed → in work whatever the labour says; the next check waits for
  work done again, or a stop or no on a job it judged (`judged_job_ids`, ADR-244); none while a clock runs. Labour
  done on a job waiting again keeps its «Prüfung nötig» (`labour_to_check`). «Kontrolle nicht bestanden» = a fail still open (KAN-891, Anto Q3 A):
  the latest check failed and a job it judged, neither declined nor stopped, still has labour with «Prüfung nötig»
  (`workshop_status.fail_positions`, stored by `refresh` in the projection beside the status, read as
  `ServiceOrder.quality_check_failed`, D1 column `qualityCheckFailed`). Only a pass or the customer's no or stop on that work
  ends it: «Prüfung nötig» on those positions is not unticked, nor the position or its job deleted (409
  `service_order_check_failed_open`). A fail states
  `aftersales.service_order_quality_check.failed` (`people`: everyone who clocked; `jobs`: the job each opens on the
  phone — his latest clocked job among those the check judged, else his latest, one for every person, KAN-888); platform
  tells them but the checker of a «Selbstkontrolle» (ADR-172; KAN-1125). P2 (`WorkshopJobRead.failedCheck`, KAN-888) shows the check while the fail is open (the mark;
  Anto, KAN-888 A): the note in full, who, when — through his clock and the wait for the new check. D10 is a card of the page «Abschluss» (`order-closing/QualityCheckCard.tsx`).
