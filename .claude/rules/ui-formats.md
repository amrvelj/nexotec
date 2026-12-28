---
paths:
  - "frontend/packages/ui-kit/src/format/**"
  - "frontend/packages/ui-kit/src/datagrid/FilterEditor*"
  - "frontend/apps/dms/src/shared/format*"
  - "frontend/apps/dms/src/test/screens/chfInputs*"
  - "frontend/apps/dms/src/modules/sales/components/PriceBuildUp.tsx"
  - "frontend/apps/dms/src/i18n/swissNumberInterpolation*"
  - "frontend/apps/dms/src/modules/**/*dateOnly*"
  - "frontend/apps/dms/src/architecture/no-bare-money*"
  - "frontend/apps/dms/src/architecture/number-inputs-are*"
  - "frontend/apps/dms/src/shared/NumberRefusals*"
  - "frontend/apps/dms/src/architecture/date-only*"
  - "frontend/apps/dms/src/architecture/no-utc-calendar-day*"
  - "frontend/apps/dms/src/architecture/no-locale-number-format*"
---
<!-- Maintainer note. ADR-076. Split out of ui.md by KAN-615 (2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# Money, numbers and dates on screen

- **ADR-076 — every CHF amount reads `CHF 12'500.00`, inputs included:** a CHF input is the kit's
  `ChfInput` (or `chfInlineEditor()` inside an `InlineEditField`), never a bare `NumberInput` or
  `<input type="number">`; `no-bare-money-number-input.test.ts` names every NumberInput that is
  not money. A typed comma is the decimal point (the kit's theme), and a figure wholly selected stays so when the
  server brings a new one (KAN-1652). **A pasted text** (dragged in or inserted whole, too) is read for the one figure it
  stands for (KAN-1718, ADR-485; `format/pastedFigure.ts`, each notation in its test): «0,5» is 0.5, «1.234,50» 1234.50,
  «Fr. 12’500.–» 12500. One that allows two («12,500», «12.500»), none, or more decimals than the field takes is refused in words: the figure stays, nothing is sent.
  So every number field is the kit's `NumberInput` or `ChfInput`, never Mantine's own
  (`number-inputs-are-the-kits.test.ts`). What a form keeps of it: `ui-number-fields.md`. A number filter's saved text formats its value through the field's `numberFormat`
  (`ui-grid-filters.md`).
  **A shown CHF amount is rounded half-up (away from zero) to the Rappen** (ADR-076 as amended,
  KAN-1049): the kit's `formatCurrencyChf` from the amount's decimal digits (it takes the API's
  decimal string as well as a number; never `value * 100` in floating point), the backend's
  `format_currency_chf` with `ROUND_HALF_UP` — the same text on screen and on paper.
- **A date-only value** (a backend `dt.date`: birth date, purchase date, first registration, a
  plate's validity …) names a calendar day and renders through `formatDateOnly`; `formatDate` and
  `formatDateTime` are for timestamps, rendered in the browser's zone; a screen that must show the
  Betrieb's own day (the planner, KAN-809) uses `wallClockIn(instant, timeZone)` (`shared/format.ts`). `formatDateTime` writes the UI/UX Specification's
  «dd.MM.yyyy HH:mm» in every language, never Intl's joined form (KAN-1214; `shared/formatDateTime.kan1214.test.ts`); the
  planner's and the workshop clock's own day use `zurichDateTime`.
  `expectedDelivery` (Anto, 24.12.2026) shows as the ISO week of the recorded day through `calendarWeek` («KW 4»,
  «KW 4/2027» outside today's year) — the Stock list, the order card, «Nicht eingekauft», the Verlauf — never shown as a day (the dialog takes a day, the list filters by one).
  `src/architecture/date-only-fields-format.test.ts` judges a field by its name (`…Date`, `…Since`,
  `…FollowUp`, `expectedDelivery`, `vehicleFirstRegistration`) inside `formatDate`/`formatDateTime`,
  in the contact list's `date('…', …)` helper (`contactListColumns.tsx`), as a raw JSX child and as a grid cell returning the
  bare field. **It is a source scan with known misses** (listed in its comment) and cannot judge
  `validFrom`/`validTo` at all (a date on a plate, an accessory, a user's access window, a
  location's validity (KAN-204), a valuation; a timestamp on a contact channel and on a
  sister-Betrieb membership's end): the ones a screen renders, and every screen that renders a
  date-only field, are checked by that screen's render test under `TZ=Pacific/Honolulu`
  (`dateOnlyTabs`, `UsersListPage.dateOnly`, `LocationsPage`, `AuthScreens`).
- **Today's date as a pre-fill is `todayLocalIsoDate()`** (`shared/format.ts`), the user's calendar
  day — never `toISOString().slice(0, 10)`, the UTC day, which is yesterday between midnight and
  01:00/02:00 Swiss time (`src/architecture/no-utc-calendar-day.test.ts`).
  One exception: where the server judges «today or later» against the business's day, the form
  pre-fills that day from the API (KAN-806's labour rates read `today` from their list), so a user
  in another zone is not refused for a day the server does not count.
