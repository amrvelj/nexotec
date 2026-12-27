---
paths:
  - "frontend/packages/ui-kit/src/components/FormDialog*"
  - "frontend/packages/ui-kit/src/components/holdWhileSending.tsx"
  - "frontend/packages/ui-kit/src/components/FieldHint*"
  - "frontend/packages/ui-kit/src/components/Picker.tsx"
  - "frontend/packages/ui-kit/src/components/RepeatableRowGroup*"
  - "frontend/packages/ui-kit/src/components/CounterTextarea.tsx"
  - "frontend/packages/ui-kit/src/components/StickyActionFooter*"
  - "frontend/packages/ui-kit/src/detail/InlineEditField*"
  - "frontend/packages/ui-kit/src/wizard/**"
  - "frontend/apps/dms/src/**/*Dialog*"
  - "frontend/apps/dms/src/modules/**/*Modal*"
  - "frontend/apps/dms/src/**/*Create*"
  - "frontend/apps/dms/src/modules/**/*Section.tsx"
  - "frontend/apps/dms/src/shared/address/**"
  - "frontend/apps/dms/src/modules/contact/components/PhoneInput*"
  - "frontend/apps/dms/src/test/screens/inlineEditRefusal*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/OverviewTab.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactDetailContent.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/ExternalIdsTab.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/contactChannels*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/address*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/DetailsTab.tsx"
  - "frontend/apps/dms/src/modules/vehicle/components/vehicle-detail/IdentityTab.tsx"
  - "frontend/apps/dms/src/modules/admin/pages/ReferenceDataPage.tsx"
  - "frontend/apps/dms/src/shared/useFieldHint.ts"
  - "frontend/apps/dms/src/shared/useInlineEditRefusal.ts"
  - "frontend/apps/dms/src/shared/useDebounced*"
  - "frontend/apps/dms/src/architecture/address-autocomplete*"
  - "frontend/apps/dms/src/modules/account/**"
  - "frontend/apps/dms/src/modules/admin/pages/OnboardingPage*"
  - "frontend/apps/dms/src/shared/useMissingFields*"
  - "frontend/apps/dms/src/architecture/submit-disabled-only-in-flight*"
  - "frontend/apps/dms/src/architecture/dialogs-hold-while-sending*"
  - "frontend/packages/ui-kit/src/components/SearchPicker*"
  - "frontend/packages/ui-kit/src/components/submitShortcut.ts"
  - "frontend/packages/ui-kit/src/components/DateInput*"
  - "frontend/packages/ui-kit/src/components/TimeInput.tsx"
  - "frontend/packages/ui-kit/src/components/DateCalendar.tsx"
  - "frontend/packages/ui-kit/src/components/typedEntry.tsx"
  - "frontend/packages/ui-kit/src/components/pressUnderWay.ts"
  - "frontend/apps/dms/src/shared/*umberEntry*"
  - "frontend/apps/dms/src/shared/useDraftFigure.ts"
  - "frontend/apps/dms/src/architecture/number-fields-*"
  - "frontend/packages/ui-kit/src/components/NumberInput*"
  - "frontend/packages/ui-kit/src/components/refusedEntry.ts"
  - "frontend/apps/dms/src/shared/DateField.tsx"
  - "frontend/apps/dms/src/architecture/no-native-date-field*"
  - "frontend/apps/dms/src/architecture/form-dialogs-answer-the-submit-key*"
  - "frontend/apps/dms/src/architecture/no-browser-dialogs*"
  - "frontend/packages/ui-kit/src/detail/FoldableSection*"
  - "frontend/packages/ui-kit/src/detail/FieldGrid*"
  - "frontend/packages/ui-kit/src/detail/SpecGrid*"
---
<!-- Maintainer note. UI/UX Specification (forms, component contracts), ADR-101, ADR-164. Split out
of ui.md by KAN-615 (2026-11-13); forms are listed by file pattern, inside the module folders too
(ADR-161, KAN-636), since a module holds more than its forms. Last verified against main@e3ef324 (2026-12-21). -->

# Forms and inline edit

- **A submit is disabled only while its request is in flight** (UI/UX Specification, Forms; KAN-847): an incomplete form, an unticked confirmation or an unchanged value is submitted and says what is wrong beside the field (`shared/useMissingFields`), sending nothing; `architecture/submit-disabled-only-in-flight.test.ts` refuses `submitDisabled`/`nextDisabled`, a dialog's `<Button disabled>` and every request button's (`loading=`, `type="submit"`, or an `onClick` reaching `api.*`, `.mutate`/`.mutateAsync` or `fetch(` through the file's own functions — KAN-873; app and kit) bound to anything else (reasoned exceptions listed there; a permission or a refusal already on screen is one). Pages too (KAN-868, Anto 29.11.2026): a save with nothing changed says `common.noChanges` («Keine Änderungen»), an upload without a file `common.fileMissing`, the wizard's «Weiter» what its step still needs; the app's `modules/admin/components/business/SectionCard` takes `saveBlocked`/`saveBlockedReason`, never a disable.
- **A date or a time is `DateField` or `TimeField`** (`shared/DateField.tsx`; KAN-1045), never a native `type="date"`, `time` or
  `datetime-local` input, which the browser draws in its own language (`architecture/no-native-date-field.test.ts`, no exceptions).
  Typed and shown as dd.MM.yyyy and HH:mm, `YYYY-MM-DD` and `HH:mm` in and out; the form has the value while it is typed, as soon as it
  reads as one: heard of only on leaving, a message that goes moves the button from under its press (`e2e-layout/bookWorkFirstClick.layout.ts`).
  A field whose `onChange` saves to the server takes `onlyWhenLeft`. A text it cannot read stays there, refused, while the form holds the
  last value it got: `FormDialog`, `Wizard`, `SectionCard` and the submit shortcut go back to the field; any other save asks
  `if (focusRefusedEntry(formRef.current)) return` first, and `useDiscardQuestion`'s `form` counts that text as typed.
- **A number field's state holds the entry as typed** (KAN-1652, ADR-485): `onChange={setPrice}` on a `NumberInput` or `ChfInput`, the figure
  read beside it with `shared/numberEntry.ts::figureOf` ('' for none, never NaN). Read in the `onChange`, «0.5» becomes 5 and «-» NaN
  (`architecture/number-fields-keep-the-entry.test.ts`). A field that must have a figure says it is missing; one that may stay empty takes
  `useOptionalNumberEntry`, which refuses a lone «-» as `DateField` refuses its text; a draft of figures takes `useDraftFigure`.
  A whole-number field takes the point and refuses the fraction (`common.wholeNumber`): with `allowDecimal={false}` «0.5» is 5.
  An inline editor's draft is text: `entryText` keeps the entry, the same hook refuses it, and its `onBlur` answers true when it
  did, so nothing is saved (`SettingCell`; KAN-1712). `InlineEditField` saves nothing while a field in it holds a refused entry.
- **A figure outside `min`/`max` stays as typed and is refused at the field** (KAN-1714, ADR-NEW-1714): every number field is the kit's
  `NumberInput` or `ChfInput`, which never makes the bound of it as Mantine's does (`architecture/number-fields-refuse-outside-their-bounds.test.ts`).
  Its sentence names the bounds (`common.notBetween`, `notBelow`, `notAbove`): no sentence of the form's own for them. A form that is none
  of `FormDialog`, `Wizard`, `SectionCard` or `InlineEditField` asks `focusRefusedEntry` first. No negative figure is `min={0}`, never `allowNegative`.
- **A field's hint is an info icon beside the label** (Anto: "we want less text"): in the app
  `const hint = useFieldHint()` then `{...hint(t('label'), t('labelHint'))}` on any Mantine input,
  never a `description` line. The hint shows in a tooltip on hover and keyboard focus and reaches
  assistive technology as a visually hidden span — linked by Mantine for a wrapper input; a
  Checkbox or Switch passes `{ descriptionId: useId() }` as the third argument. The icon
  (`common.fieldHintIcon`) joins the field's accessible name, so a role query matches the label as
  a prefix — `{ name: (n) => n.startsWith(label) }`, never an unescaped `RegExp` (labels contain
  parentheses). A choice card's own text (a tile's description) is not a field hint and stays.
- **The kit's `Picker` is the entity-selection gesture** ("which contact?": a ranked list in a
  panel, a create path, autofocus). One field among others that picks a record created elsewhere
  from a server search («type, pause, pick a hit from a short table») is the kit's `SearchPicker`
  (ADR-360). A type-ahead that fills the form's own fields from an external
  service and selects no record — the app's `src/shared/address/AddressSearchField.tsx` (ADR-101), on
  Mantine's `Combobox` — is a form input like `PhoneInput` and lives in the app, every string from
  the bundles. A second such field reuses it, never a second local
  combobox; proposals from a list already loaded are Mantine's `Autocomplete` (`BrandField`, KAN-948).
- **Inline edit:** `InlineEditField` and `InlineEditDisplay` take a required `editLabel` — the
  value's accessible name, the app's `common.editField` with the field's translated label
  (KAN-1113); `InlineEditField` also a required `describeError` and, beside an
  `onReload`, a `reloadLabel` — the app's `useInlineEditRefusal()`; only a stale If-Match 409
  (`isStaleVersion`) offers the reload. `RepeatableRowGroup` without a `describeError` shows its
  `genericError` label. A refusal's text follows `ui-i18n-refusals.md`. Inside a kit `DataGrid` cell the
  refusal and reload open in a popover outside the clipping cell (ADR-164, KAN-710) — no caller code.
  Empty reads as the italic empty-field label; a caller whose empty state carries meaning passes
  `emptyDisplay` instead (ADR-220: the settings screen's «not set» badge and inherited value), or an
  `emptyAction` — the step to take, «Preis erfassen» (KAN-923, `InlineEditDisplay`).
- **An editable value at rest is `InlineEditDisplay`, its one look:** a small pencil always shown, not only on
  hover (ADR-343; UI/UX Spec, Anto 2026-12-08, KAN-923 option 1). The kit's other detail parts: `FoldableSection`
  (the title is the button, `aria-expanded`; folded content stays mounted; `scope="page"`: a section of a one-page
  record, with its `state` line while folded, KAN-1266), `FieldGrid` (`minmax(200px, 1fr)`)
  and `SpecValue` (`detail/SpecGrid.tsx`).
- A CHF input is the kit's `ChfInput` (or `chfInlineEditor()` inside an `InlineEditField`), never a
  bare `NumberInput` (`ui-formats.md`).
- **A dialog opens on its first field** (KAN-946): `[data-autofocus]`, else the first field, else the
  first tabbable — never the header's close button (`ui-kit/src/shell/initialFocus.ts`, mounted once
  through `DialogInitialFocus` in `shared/OverlayCloseLabel.tsx`; the kit `Overlay` layer and `Picker`
  follow the same rule); a searchable Select there opens with its list closed (KAN-1333, ADR-442). Every plain focusable element without Mantine's own focus style shows the
  `focus.ring` token (`ui-kit/src/focusRing.css`, a zero-specificity `:where(...)` rule).
- **Never the browser's own box** (KAN-1330, ADR-438): no `window.prompt`, `confirm` or `alert`; a question is a
  `FormDialog`, a message stands on the page (`architecture/no-browser-dialogs.test.ts`, app and kit).
- **A dialog that is sending is held** (KAN-1688, ADR-466): while `submitting` (`sending` on `SendMessageDialog`) neither Escape, ✕,
  a click beside it nor «Abbrechen» closes it, so a refusal is always seen. After 30 s without an answer it says so
  (`common.overlay.noAnswer`) and lets go; an ordinary request ends then too, a slow route's goes on (KAN-1719, `api/requestLimits.ts`).
  The kit's `useHoldWhileSending`; a `FormDialog` that sends passes `submitting`.
  The `Wizard` holds its own «Abbrechen», the dialog around it its ✕ and Escape. One submit and a cancel is a `FormDialog`; a bare `Modal` takes the
  hook's `close`, `closeButtonProps` and `noAnswer`, or is named with why it sends nothing (KAN-1700, ADR-NEW-1700; `architecture/dialogs-hold-while-sending.test.ts`).
- **An answer closes only the dialog it was sent from** (KAN-1719): a page with several closes with `setDialog(closeOnly(dialog))`
  (`shared/closeOnly.ts`), never `setDialog(null)` after an `await`; a dialog without a record of its own opens with a fresh object. An
  answer older than the record on screen is not shown over it (compare `version`).
- **⌘↵ / Ctrl+↵ submits a form dialog** (KAN-1130): the kit's `submitShortcut`; `FormDialog` and `Wizard` use it, a
  form on a bare Mantine `Modal` puts it on its content and presses its own submit path, never while in flight
  (`architecture/form-dialogs-answer-the-submit-key.test.ts`). `SearchPicker` picks a hit with ↑/↓ and Enter without
  submitting the `FormDialog` (KAN-1155).
