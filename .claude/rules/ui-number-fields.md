---
paths:
  - "frontend/packages/ui-kit/src/format/NumberInput*"
  - "frontend/packages/ui-kit/src/format/ChfInput*"
  - "frontend/packages/ui-kit/src/components/refusedEntry.ts"
  - "frontend/apps/dms/src/shared/*umberEntry*"
  - "frontend/apps/dms/src/shared/chfInlineEditor*"
  - "frontend/apps/dms/src/shared/NumberRefusals*"
  - "frontend/apps/dms/src/shared/useDraftFigure.ts"
  - "frontend/apps/dms/src/shared/useDebouncedNumberField*"
  - "frontend/apps/dms/src/modules/sales/components/PriceBuildUp*"
  - "frontend/apps/dms/src/modules/sales/components/deal-workspace/DealDepositFields*"
  - "frontend/apps/dms/src/modules/sales/components/deal-workspace/DealLeasingContainer*"
  - "frontend/apps/dms/src/architecture/number-*"
  - "frontend/apps/dms/src/architecture/no-bare-money-number-input*"
  - "frontend/apps/dms/src/**/*Dialog*"
  - "frontend/apps/dms/src/modules/**/*Section*.tsx"
  - "frontend/apps/dms/src/modules/admin/components/settings/SettingCell.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/OverviewTab.tsx"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/DetailsTab.tsx"
---
<!-- Maintainer note. ADR-485, ADR-506. Split out of ui-forms.md by KAN-1714 (2026-12-27), which it had
outgrown. How a figure is written and pasted: ui-formats.md. Last verified against main@459bda06 (2026-12-27). -->

# Number fields

Every number field is the kit's `NumberInput` or, for money, `ChfInput` (`ui-formats.md`). What is typed stays;
what the field cannot take is refused at the field in words, and nothing is sent. No figure is changed without a word.

- **The form's state holds the entry as typed** (KAN-1652, ADR-485): `onChange={setPrice}`, the figure read beside it with
  `shared/numberEntry.ts::figureOf` ('' for none, never NaN). Read in the `onChange`, «0.5» becomes 5 and «-» NaN
  (`architecture/number-fields-keep-the-entry.test.ts`).
- **A field that may stay empty takes `useOptionalNumberEntry`**: left with a lone «-» or «.», the input empties itself, which would
  clear the stored figure; the hook refuses it (`common.notYetANumber`). One that must have a figure says it is missing. A
  draft of figures takes `useDraftFigure`.
- **A whole-number field takes the point and refuses the fraction** (the hook's `whole`, `common.wholeNumber`): with
  `allowDecimal={false}` or a `decimalScale` of 0, «0.5» is 5; the same guard refuses both (KAN-1797). Where the unit decides, the form
  checks the fraction at the save too (`ArticleDialog`): the unit may be chosen after the figure.
- **In an `InlineEditField`** the draft is text: `useInlineNumberEntry(editor)` on the field, `chfInlineEditor()` for an amount
  (KAN-1712, KAN-1797). A refused entry ends the edit neither with Enter nor by leaving it; emptied on purpose, the value is cleared.
- **A figure outside `min`/`max` stays as typed and is refused** (KAN-1714, ADR-506), where Mantine's own makes the bound of it. The
  field's sentence names the bounds (`common.notBetween`, `notBelow`, `notAbove`): no sentence of the form's own for them. A form that is
  none of `FormDialog`, `Wizard`, `SectionCard` or `InlineEditField` asks `focusRefusedEntry` before it sends
  (`architecture/number-fields-refuse-outside-their-bounds.test.ts`). No negative figure is `min={0}`, never `allowNegative`.
- **The five pricing inputs of a deal never send a negative figure** (base price, discount, the three
  leasing figures): `useDebouncedNumberField`'s `nonNegative` holds one like a partial entry —
  shown as typed, marked `common.notNegative`, never committed. The inputs still take «-» (an
  input refusing it would empty itself, and that clear would be saved). Its `max` holds a discount
  above the price the same way (KAN-1328). A price of CHF 0.00 still
  shows the pricing container as "in progress".
