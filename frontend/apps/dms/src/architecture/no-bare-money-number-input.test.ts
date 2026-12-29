/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { ALL_SPEC_FIELDS } from '../modules/vehicle/configurationOptions'

// KAN-168 / ADR-076: every CHF amount reads `CHF 12'500.00`, inputs included.
// A CHF input is the kit's ChfInput (or `chfInlineEditor` inside an
// InlineEditField); a Mantine NumberInput shows `12500`. oxlint has no
// custom-rule mechanism, so this is a build-failing scan, like
// no-locale-number-format.test.ts beside it.
//
// A NumberInput is still right for what is not money — a quantity, months,
// kilometres, a percentage, a spec figure. Each one left is named below by its
// label, so a new NumberInput fails here until someone decides it is not a CHF
// amount and adds its label, in a diff a reviewer sees.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

const NOT_MONEY_LABELS = new Set([
  "t('parts.dialog.minimum')", // a stock level in the article's unit (KAN-963)
  "t('parts.supplier.returnDays')", // a period in days (KAN-963, T15)
  "t('parts.supplier.oldPartsReturnDays')", // a period in days (KAN-963, T15)
  "t('parts.dialog.target')", // a stock level in the article's unit (KAN-963)
  "t('parts.dialog.purchaseUnitContent')", // a quantity in stock units (KAN-963)
  "t('offerWorkspace.lineItems.accessoryQuantity')", // a count
  "t('offerWorkspace.leasing.termMonths')", // months
  "t('offerWorkspace.leasing.kmPerYear')", // kilometres
  "t('serviceCatalogue.dialog.time')", // a labour time in hours or work units (KAN-818)
  "t('valuationCreate.validForDays')", // days
  "t('serviceOrderBilling.time.typedLabel')", // minutes to bill, D11 (KAN-816)
  "t('business.fiscal.paymentTerms')", // days (KAN-203)
  "t('business.fiscal.vatRate')", // a percentage (KAN-203)
  "t('numberRanges.startValue')", // a counter's start (KAN-207)
  "t('business.security.idleMinutes')", // minutes (KAN-229)
  "t('business.security.absoluteHours')", // hours (KAN-229)
  "t('setup.platform.publish.grace')", // days (KAN-214)
  "t('stockDetail.purchase.technical.keyCount')", // the keys handed over, a count (KAN-1265 PR 12b)
  "t('publishing.fields.financingTermMonths')", // months (KAN-225)
  "t('publishing.fields.financingNominalRatePct')", // a percentage (KAN-225)
  "t('publishing.fields.financingEffectiveRatePct')", // a percentage (KAN-225)
  "t('plannerResources.entryDialog.rank')", // a rank, 1–99 (KAN-808)
  "t('plannerResources.entryDialog.factor')", // a counted-time factor, 0.01–9.99 (KAN-808)
  "t('plannerResources.resourceDialog.sortOrder')", // a position in the planner (KAN-808)
  "t('workingTime.categories.sortOrder')", // a place in the list of absence types (KAN-1873)
  "t('partsAdmin.entryDialog.markup')", // an article group's markup, a percentage (KAN-963)
  "t('serviceOrder.positionDialog.quantity')", // an article line's quantity in the article's unit (KAN-964 PR-5)
  "t('serviceCatalogue.dialog.quantity')", // a package article's quantity in the article's unit (KAN-964 PR-6)
  // The workshop order's position dialog: a labour time in hours or work units (KAN-810, ruling 183);
  // its two prices render ChfInputs (the CHF file list below).
  'labourTimeLabel',
  // The settings screen's `number` kind (KAN-805: minutes, a count, a factor);
  // its `amount` kind renders a ChfInput — SettingCell is on the CHF file list
  // below, and its render test types an amount through it.
  'settingNumberLabel',
  // PriceBuildUp: the discount value as a percentage (or disabled with no
  // discount type); an amount discount renders a ChfInput instead — the label
  // is shared, so the last test below pins the ChfInput branch.
  "t('offerWorkspace.pricing.discountValue')",
  // ConfiguratorSpecFields: the spec block's `int` and `decimal` figures (power,
  // weights, consumption, years); a `chf` field renders a ChfInput instead —
  // the last test below pins which fields are `chf`.
  'withMark',
])

function collectFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (entry === 'node_modules') continue
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collectFiles(full, out)
    else if (entry.endsWith('.tsx') && !entry.includes('.test.')) out.push(full)
  }
  return out
}

interface NumberInputUse {
  where: string
  label: string | null
}

function numberInputUses(file: string): NumberInputUse[] {
  const source = readFileSync(file, 'utf8')
  const uses: NumberInputUse[] = []
  for (const match of source.matchAll(/<NumberInput\b/g)) {
    const start = match.index ?? 0
    const end = source.indexOf('/>', start)
    const element = source.slice(start, end === -1 ? undefined : end)
    // The label is `label={…}`, or the first argument of a hinted field's
    // spread — `{...hint(label, hint)}` from `useFieldHint()`, or the kit's
    // `{...fieldHint(label, hint, labels)}` (KAN-443). That first argument is a
    // `t('…')` call or, as with `label={…}`, a named constant (KAN-810: the
    // position dialog's `labourTimeLabel`) — named, so the list below judges it.
    const label =
      element.match(/\blabel=\{([^}]*\)?)\}/)?.[1]?.trim() ??
      element.match(/\{\.\.\.(?:fieldHint|hint)\(\s*(t\('[^']*'\)|[A-Za-z_]\w*)\s*,/)?.[1] ??
      null
    const line = source.slice(0, start).split('\n').length
    uses.push({ where: `${relative(APP_ROOT, file)}:${line}`, label })
  }
  return uses
}

describe('a CHF amount is never typed into a bare NumberInput (KAN-168)', () => {
  const files = collectFiles(APP_ROOT)
  const uses = files.flatMap(numberInputUses)

  it('every NumberInput left in apps/dms is named as not money', () => {
    // An empty walk would pass vacuously.
    expect(uses.length).toBeGreaterThan(0)
    const unnamed = uses.filter((u) => u.label === null || !NOT_MONEY_LABELS.has(u.label))
    expect(unnamed.map((u) => `${u.where} label=${u.label ?? '(none)'}`)).toEqual([])
  })

  it('every name on the not-money list is still in use (no stale exemptions)', () => {
    const labels = new Set(uses.map((u) => u.label))
    expect([...NOT_MONEY_LABELS].filter((label) => !labels.has(label))).toEqual([])
  })

  it('no raw <input type="number"> stands in for either', () => {
    const offenders = files.filter((file) => /type=["']number["']/.test(readFileSync(file, 'utf8')))
    expect(offenders.map((file) => relative(APP_ROOT, file))).toEqual([])
  })

  it('the CHF inputs the ticket names render through the kit', () => {
    const chfUses = files.filter((file) => /<ChfInput\b|chfInlineEditor\(/.test(readFileSync(file, 'utf8')))
    expect(chfUses.map((file) => relative(APP_ROOT, file)).sort()).toEqual(
      [
        // KAN-806: a labour rate and an agreed rate, per hour.
        'modules/admin/components/labourRates/LabourRateDialogs.tsx',
        // KAN-1005: the amount paid at the handover, and its correction.
        'modules/aftersales/components/order-detail/HandoverPayment.tsx',
        'modules/admin/components/settings/SettingCell.tsx',
        'modules/sales/components/OfferAccessoriesAndOptions.tsx',
        'modules/sales/components/PriceBuildUp.tsx',
        // KAN-1331: the final offer of a trade-in entered by hand.
        'modules/sales/components/deal-workspace/DealWorkspaceContainers.tsx',
        // KAN-1376: a contract's deposit, before signing and after it.
        'modules/sales/components/deal-workspace/DealDepositFields.tsx',
        'modules/sales/components/contract-detail/HandoverDeposit.tsx',
        'modules/vehicle/components/configurator/ColourWheelsTab.tsx',
        // KAN-1208: the spec field moved out of ConfiguratorOverlay.tsx (KAN-617's size limit).
        'modules/vehicle/components/configurator/ConfiguratorSpecFields.tsx',
        'modules/vehicle/components/configurator/IdentificationPanel.tsx',
        'modules/contact/components/contact-detail/OverviewTab.tsx',
        // KAN-951: the credit limit, entered at create as on Contact 360.
        'modules/contact/components/ContactCreateFlow.tsx',
        'modules/admin/components/publishing/ProfileSections.tsx',
        'modules/stock/components/stock-detail/DetailsTab.tsx',
        // KAN-1797: the inline editor of an amount, for OverviewTab and DetailsTab.
        'shared/chfInlineEditor.tsx',
        // KAN-1265 PR 3: the car page's sale price, set in place.
        'modules/stock/components/stock-detail/CarPriceInPlace.tsx',
        // KAN-1265 PR 10: «Einkauf erfassen» on the car page (the purchase dialog's fields, moved).
        'modules/stock/components/stock-detail/CarPurchaseInPlace.tsx',
        'modules/stock/components/stock-detail/RecordCostDialog.tsx',
        'modules/valuation/components/ValuationCreateDialog.tsx',
        // KAN-1435: a deduction of the Betrieb's own list.
        'modules/admin/components/valuationSettings/DeductionPresetDialog.tsx',
        // KAN-943: the leasing down payment, moved out of OfferWorkspacePage to serve the contract too.
        'modules/sales/components/deal-workspace/DealLeasingContainer.tsx',
        // KAN-810: a position's price, net and incl. VAT (D13).
        'modules/aftersales/components/order-detail/PositionDialog.tsx',
        // KAN-964 PR-5: an article line's price per unit, net and incl. VAT (D13 «Artikel»).
        'modules/aftersales/components/order-detail/ArticleLineFields.tsx',
        // KAN-963: an article's purchase price, list price and price set by hand (T4).
        'modules/parts/components/ArticleDialog.tsx',
        // KAN-816: the order's cost ceiling «Kostendach», in «Übersicht» (KAN-1266).
        'modules/aftersales/components/order-detail/BillingTermsCard.tsx',
      ].sort(),
    )
  })

  it('the two shared-label exemptions cannot hide a CHF amount', () => {
    // The discount label covers a percentage (NumberInput) and an amount
    // (ChfInput): exactly one of each, so the amount cannot turn back into
    // a NumberInput unnoticed.
    const priceBuildUp = readFileSync(join(APP_ROOT, 'modules/sales/components/PriceBuildUp.tsx'), 'utf8')
    const discountLabel = /label=\{t\('offerWorkspace\.pricing\.discountValue'\)\}/
    const elements = [...priceBuildUp.matchAll(/<(ChfInput|NumberInput)\b/g)].map((m) =>
      priceBuildUp.slice(m.index ?? 0, priceBuildUp.indexOf('/>', m.index ?? 0)),
    )
    const discount = elements.filter((element) => discountLabel.test(element)).map((element) => element.split(/\s/)[0])
    expect(discount.sort()).toEqual(['<ChfInput', '<NumberInput'])

    // Every spec-block field that holds a price is a `chf` field (ChfInput).
    const priced = ALL_SPEC_FIELDS.filter((f) => /price|surcharge|amount|cost/i.test(String(f.key)))
    expect(priced.length).toBeGreaterThan(0)
    expect(priced.filter((f) => f.kind !== 'chf' && !/year/i.test(String(f.key))).map((f) => f.key)).toEqual([])
  })
})
