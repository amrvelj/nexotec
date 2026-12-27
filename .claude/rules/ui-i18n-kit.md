---
paths:
  - "frontend/apps/dms/src/shared/**/use*Labels*"
  - "frontend/apps/dms/src/i18n/kitLabels*"
  - "frontend/packages/ui-kit/src/kitLabels*"
  - "frontend/packages/ui-kit/src/test/frenchLabels.ts"
---
<!-- Maintainer note. Anto's ruling on KAN-104; ADR-044. Split out of ui-i18n.md by KAN-1282/KAN-1279 (2026-12-21)
for the full-stack sales scenario's byte budget: a screen's translations do not need the kit's label contract.
Wording unchanged. Last verified against main@99b4635 (2026-12-21). -->

# Kit labels

- **A kit component ships no user-visible string**, accessible names included: it takes required
  labels, so `tsc` refuses a caller without translations — the app's `use…Labels()` hooks
  (`useDataGridLabels`, `useGridToolbarLabels`, `useColumnChooserLabels`, `useFilterConditionLabels`, …), a badge's
  `label`, `OverlayProvider`'s `closeLabel`, a `Picker`'s create path and a `DocumentPreview`
  download with their labels. A saved filter's text is one translated template
  per condition, never field + condition + value glued in the kit. `kitLabels*.render.test.tsx`
  renders each in French and refuses any former English default.
- Bundles and the missing-key marker: `ui-i18n.md`; the form of address: `ui-i18n-address.md`.
