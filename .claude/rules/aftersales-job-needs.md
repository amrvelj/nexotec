---
paths:
  - "app/aftersales/models/work_needs.py"
  - "app/aftersales/services/work_needs.py"
  - "app/aftersales/services/job_needs.py"
  - "app/aftersales/services/work_kinds.py"
  - "app/aftersales/services/need_labels.py"
  - "app/aftersales/api/job_needs.py"
  - "app/aftersales/schemas/work_needs.py"
  - "app/planning/services/list_records.py"
  - "tests/aftersales/test_kan1389_*.py"
---
<!-- Maintainer note. KAN-1389 (AS6-01), ADR-517. Summarises «Build slice 6 - the planner» section 3.1
https://app.notion.com/p/43e3e79334dd81fd832fe477969b4d8b (binding; read it before building against a line). -->

# Aftersales: what a job needs (slice 6, 3.1)

- **Three needs, one shape on three owners** (decision 11; ADR-517): one technician type, qualifications, one workplace
  type or «kein Arbeitsplatz nötig» (`no_workplace_needed`, never beside a type) — `NeedsMixin` on `service_package`,
  `service_work_kind`, `service_order_job`; qualifications in `service_{package,work_kind,order_job}_qualification`.
  Each entry is Planning's list entry by the three-column pattern, read through `planning.public.list_entries_of`
  (an entry not of the Betrieb's lists: 422 `planning_list_entry_unknown`); `services/work_needs.py` is the one value
  (`NeedSet`), refreshed nightly with `aftersales.package_labels` (`need_labels.py`), orphans reported by reconciliation.
- **Copies, never links** (check 601): a package put onto a job (or as a job of its own) copies its needs onto the job
  its lines land on; a job with needs merges (qualifications of both; the job's type and workplace first). Changing a
  package or a kind changes no job. A package's PUT without `needs` keeps them.
- **On the job** (`api/job_needs.py`, the order's If-Match, history `service_order_job_changed`): `PUT …/jobs/{id}/needs`
  (check 602, source `typed`), `…/work-kind` (check 603, ruling 31: copies the kind's needs, keeps its name), `…/hours-to-plan`.
  `needs_source` empty is «Anforderungen unbekannt» (`needsState: unknown`); given and empty is `none` (ruling 401).
- **Hours to plan** (check 605; `JobPlanningRead.hoursToPlan`): typed, else the labour time sold, else one step of O6 at
  the order's location, `source` says which. The order's read asks the qualifications and O6 only when needed (KAN-996).
- **Kinds of work** (`/dealerships/{id}/aftersales/work-kinds`, Verwaltung → Werkstatt, the catalogue's router and row
  `service_packages`): a versioned aggregate (PUT whole, DELETE, If-Match), names unique by `fold_name` (409
  `planning_list_entry_name_taken`), audited `service_work_kind`. Nexotec ships none.
- The copy from a sister matches each need by name in the target's lists; one missing skips the package (`planner_need_missing`).
  The needs reach the planner with the booking (P-1) in AS6-04, not here.
