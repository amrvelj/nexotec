---
paths:
  - "app/aftersales/models/service_quick_choice.py"
  - "app/aftersales/services/package_quick_choice.py"
  - "app/aftersales/services/service_packages.py"
  - "app/aftersales/services/positions.py"
  - "app/aftersales/api/service_packages.py"
  - "app/aftersales/api/service_orders.py"
  - "tests/aftersales/test_kan1667_quick_choice.py"
  - "frontend/apps/dms/src/modules/aftersales/components/quick-choice/**"
  - "frontend/apps/dms/src/modules/admin/components/serviceCatalogue/**"
  - "frontend/apps/dms/src/modules/admin/pages/ServicePackagesPage*"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/PositionsTab.tsx"
  - "frontend/apps/dms/src/shared/packageTime.ts"
---
<!-- Maintainer note. KAN-1667 https://app.notion.com/p/4423e79334dd8148bfd6d572c1caccb6 (pictures 1-7); check 45,
rulings 174 and 176. The guide that shows the large buttons is KAN-1361. Split from aftersales.md (its byte budget). -->

# Aftersales: the «Schnellwahl» (KAN-1667)

- **One ordered list per Betrieb**, at most `QUICK_CHOICE_MAX` (12) packages, each once, only active ones:
  `service_quick_choice` (one row, its own `version`) and `service_quick_choice_entry`; **never a column of
  `service_package`**, whose version a mark must not move. Before the first write it reads as empty at version 1;
  a read writes nothing. A package set inactive leaves it in the same transaction, which moves the list's
  version; set active again it does not come back. Every write is under `lock_catalogue`
  (`services/catalogue_lock.py`), audited. Nothing is marked by Nexotec, by a seed or by the copy from a
  sister Betrieb.
- **Read and write.** `GET …/aftersales/service-packages` answers `quickChoice` (`packageIds`, `version`, `maximum`);
  `PUT …/service-packages/quick-choice` sends the whole list, If-Match on the **list's** version, matrix row
  `service_packages`. 422 `service_quick_choice_{too_many,named_twice,package_unknown,package_inactive}`.
- **One write puts a package onto the order:** `POST /service-orders/{id}/package-jobs` (`add_package_job`) makes the
  group (the package's name as typed, `customer`, `draft`) and copies its positions in one transaction, or nothing.
  It has no rule of its own: it shares the bodies of `add_job` (`stage_job`) and `copy_package_onto_job`, so each
  refusal is theirs. A new rule for a group or a copy goes into those bodies, never into this route.
- **Nothing on the order names the package** (check 45): on screen a package is «on the order» while a group carries
  exactly its name as typed and was not declined.
- **The screens.** `PackageQuickChoice` (Aftersales) is the one component, in two forms: `chips` above the groups of
  the order page while the order takes groups (its «Eigene Gruppe», test id `jobs-add`, opens the dialog «Gruppe
  hinzufügen»), `large` for the guide (KAN-1361). The search is client-side over the active packages already loaded
  (`findPackages.ts`). It sends with `takeTurn` like every change of the order. The line under the buttons is shown
  only while it is true. In the Servicekatalog `QuickChoiceBox` and `QuickChoiceCell` change the list through
  `useQuickChoice`: each click shows at once and is saved at once, one request at a time, the next under the
  version the last one left.
- **A package's time** is written by `src/shared/packageTime.ts` alone (words: namespace `packageTime`, part `core`).
