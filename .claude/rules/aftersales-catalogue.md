---
paths:
  - "app/aftersales/models/service_package.py"
  - "app/aftersales/services/service_packages.py"
  - "app/aftersales/services/service_catalogue_copier.py"
  - "app/aftersales/services/package_labels.py"
  - "app/aftersales/api/service_packages.py"
  - "app/aftersales/schemas/service_package.py"
  - "frontend/apps/dms/src/modules/aftersales/**"
  - "frontend/apps/dms/src/modules/admin/pages/ServicePackagesPage*"
  - "frontend/apps/dms/src/modules/admin/components/serviceCatalogue/**"
  - "tests/aftersales/**"
---

# Aftersales: the service catalogue

- **The service catalogue (KAN-818, section 3.10; `services/service_packages.py`).** `service_package`
  (name + `name_translations`, ruling 176; active/inactive, never deleted; the version-carrying
  aggregate, a change is a PUT of the whole package with If-Match) and `service_package_position`
  (labour: a fixed time with its unit and AW-per-hour as typed, O18/O19 of the Betrieb, a labour
  category by the three-column pattern refreshed nightly by `aftersales.package_labels`, «check
  needed»; or text; or — KAN-964 PR-6, slice 2 3.10 — an article and its quantity, Parts' article by the
  three-column pattern via `parts.public.articles_for_package`, refreshed nightly with the categories). Names unique per Betrieb, case ignored. API `api/service_packages.py` under
  `/dealerships/{id}/aftersales/service-packages`, matrix row `service_packages` (aftersales reads,
  the manager writes), counted as Dealer Administration by the session guard; screen
  `/administration/workshop/service-catalogue`. «From the catalogue» is `POST /service-orders/{id}/jobs/{jobId}/service-packages`
  (If-Match on the order): labour lands as labour by time with the package's time and unit, priced by
  `positions.propose_rate` (check 11), `check_needed` copied onto `service_order_position`; whole or not
  at all (`service_package_labour_rate_missing`); an article lands as an article line priced like a typed one, the
  price Parts proposes at the order's location that day (check 151), refused whole when inactive, without a price or
  its unit no longer takes the quantity (`service_package_article_*`); an inactive package 409 `service_package_inactive`; the order's version
  moves once per copy. D13's third choice «Aus dem Katalog» (`PositionDialog`) lists `?active=true` and calls it.
  Nothing on a workshop position names the package (check 45); the history row names it. Copied from a
  sister Betrieb by `ServiceCatalogueCopier` through `app.core.configuration_copy` (its own session,
  ADR-047, ADR-236), after platform's subsets: a category or O18/O19 arriving in the same copy counts
  (KAN-863, ADR-241). A copy never reactivates a package the target set inactive (`package_inactive_here`). An article is found in the target by its number (`article_missing`, or `article_quantity_unfit` for a quantity its unit does not take, skips the package). An article position typed without a text keeps it empty; the job takes the article's name of that day. Nexotec ships no package (ruling 174).
  «Schnellwahl» (KAN-1667): `aftersales-quick-choice.md`. What a package's work needs (KAN-1389): `aftersales-job-needs.md`.
