// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { detailsPresent } from '../../test/catalogueDetails'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../test/configuratorFixtures'
import { CODED_FIELDS, SPEC_SECTIONS, specFieldLabelKey, type SpecSheetField } from '../../configurationOptions'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-923 (Anto, 2026-12-08, option 1) — the configurator's «Spezifikation»
// was about fifty fields in one flat form: labels wrapped in narrow columns
// («Hubraum (cm³)», «Energieverbrauch (kWh)») and fields sat on different
// baselines. Now: six named, foldable sections, every field in exactly one;
// the unit inside the field at its right edge, never in the label.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

function install() {
  installFakeBackend([
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants\/v1\/specification$/,
      handler: () => ({
        hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
        dealerCanUploadImages: true, options: [], colours: [], tyreSpecs: [], images: [], optionRelations: [],
      }),
    },
  ])
}

/** A saved manual `record` configuration: it shows every field the form has
 * — the names, the five coded selects, VIN, first registration, mileage. */
const MANUAL_RECORD = configurationRead({
  source: 'manual', mode: 'record', catalogueMatchStatus: 'unverified', matchMethod: 'manual', catalogueVariantId: null,
  catalogueVariantLabel: null, spec: { ps: 245, displacementCcm: 1984 },
})

function fieldLabel(field: SpecSheetField): string {
  if (field.source === 'spec') return i18n.t(specFieldLabelKey(field.def.key as string))
  if (field.source === 'coded') return i18n.t(CODED_FIELDS.find((f) => f.key === field.key)!.labelKey)
  return i18n.t(
    {
      brandDisplayName: 'catalogueBrowse.columns.brand',
      modelGroupName: 'catalogueBrowse.columns.modelGroup',
      variantName: 'catalogueBrowse.columns.variant',
      vin: 'configurator.vehicleLink.vin',
      firstRegistrationDate: 'configurator.summary.firstRegistration',
      mileageKm: 'configurator.summary.mileage',
    }[field.key],
  )
}

/** The form controls labelled exactly `label` (a required field's «*» and a
 * hint's icon aside) — «PS» is not «Gesamt-PS». */
function controlsLabelled(label: string): HTMLElement[] {
  return screen
    .getAllByLabelText((content) => content.trim() === label || content.startsWith(`${label} `))
    .filter((el) => el instanceof HTMLInputElement && el.type !== 'hidden')
}

async function openManualRecord() {
  install()
  renderWithProviders(<ConfiguratorOverlay existing={MANUAL_RECORD} onCommitted={vi.fn()} onClose={vi.fn()} />)
  return await screen.findByTestId('configurator-spec-sheet')
}

describe('The configurator\'s spec sheet (KAN-923)', () => {
  it('shows the six sections Anto named, in his order, each named on its fold button', async () => {
    const sheet = await openManualRecord()
    const sections = Array.from(sheet.querySelectorAll(':scope > section[data-section]'))
    expect(sections.map((s) => s.getAttribute('data-section'))).toEqual(SPEC_SECTIONS.map((s) => s.id))
    expect(SPEC_SECTIONS.map((s) => i18n.t(s.titleKey))).toEqual([
      'Fahrzeugtyp', 'Motor & Antrieb', 'Masse & Gewichte', 'Verbrauch & Emissionen', 'Abmessungen', 'Zulassung',
    ])
    for (const section of SPEC_SECTIONS) {
      expect(within(sheet).getByRole('button', { name: i18n.t(section.titleKey) })).toHaveAttribute('aria-expanded', 'true')
    }
  })

  it('renders every field of the registry once, in its own section, with no unit in any label', async () => {
    const sheet = await openManualRecord()
    await waitFor(() => expect(controlsLabelled(i18n.t(CODED_FIELDS[0].labelKey))).toHaveLength(1))
    let walked = 0
    for (const section of SPEC_SECTIONS) {
      for (const field of section.fields) {
        const label = fieldLabel(field)
        const controls = controlsLabelled(label)
        expect(controls, `«${label}» is one field`).toHaveLength(1)
        expect(controls[0].closest('section[data-section]')?.getAttribute('data-section'), `«${label}»`).toBe(section.id)
        // No label names a unit: no «(cm³)», no «(kWh)», nor the field's own unit.
        expect(label, `«${label}»`).not.toMatch(/\(.*\)/)
        if (field.source === 'spec' && field.def.unit) expect(label.split(/\s+/)).not.toContain(field.def.unit)
        walked += 1
      }
    }
    // Every field of the registry was found on screen, and nothing else is a field of the sheet.
    expect(walked).toBe(SPEC_SECTIONS.flatMap((s) => s.fields).length)
    const sheetInputs = Array.from(sheet.querySelectorAll('input')).filter((el) => el.type !== 'hidden')
    expect(sheetInputs).toHaveLength(walked)
  })

  it('shows the unit inside the field at its right edge, never in the label («Hubraum» … «cm³»)', async () => {
    await openManualRecord()
    const [displacement] = controlsLabelled('Hubraum')
    expect(displacement).toHaveValue('1984')
    const unit = displacement.parentElement!.querySelector('[data-spec-unit]')
    expect(unit).toHaveTextContent('cm³')
    // The unit is the field's right section, beside the input — not the label's text.
    expect(displacement.parentElement!.getAttribute('data-with-right-section')).toBe('true')
    expect(document.querySelector(`label[for="${displacement.id}"]`)).toHaveTextContent(/^Hubraum$/)
    for (const [label, unitText] of [
      ['Leergewicht', 'kg'], ['Anhängelast', 'kg'], ['Energieverbrauch', 'kWh'], ['Batteriekapazität', 'kWh'],
      ['Verbrauch gemischt', 'l/100 km'], ['Radstand', 'mm'],
    ] as const) {
      const [input] = controlsLabelled(label)
      expect(input.parentElement!.querySelector('[data-spec-unit]'), label).toHaveTextContent(unitText)
      // A screen reader hears the unit too: the label no longer says it, the description does.
      expect(input, label).toHaveAccessibleDescription(unitText)
      // The hidden description sits above the input; Mantine would give the input a top
      // margin for it, setting unit fields lower than their row (seen at 1135 px).
      expect(input.parentElement!.style.marginTop, label).toBe('0px')
    }
    expect(displacement).toHaveAccessibleDescription('cm³')
  })

  it('folds a section away and back, keeping what its fields hold', async () => {
    const user = userEvent.setup()
    const sheet = await openManualRecord()
    const toggle = within(sheet).getByRole('button', { name: 'Masse & Gewichte' })
    const [weight] = controlsLabelled('Leergewicht')
    await user.type(weight, '1450')
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('textbox', { name: 'Leergewicht' })).not.toBeInTheDocument()
    await user.click(toggle)
    expect(screen.getByRole('textbox', { name: 'Leergewicht' })).toHaveValue('1450')
  })

  it("says once, at the head of «Fahrzeugtyp», that a provider configuration's coded values are the catalogue's", async () => {
    install()
    renderWithProviders(
      <ConfiguratorOverlay existing={configurationRead({ fuelType: 'petrol' })} onCommitted={vi.fn()} onClose={vi.fn()} />,
    )
    const sheet = await screen.findByTestId('configurator-spec-sheet')
    const vehicleType = sheet.querySelector('section[data-section="vehicleType"]') as HTMLElement
    expect(within(vehicleType).getAllByText(i18n.t('configurator.spec.codedLocked'))).toHaveLength(1)
    for (const f of CODED_FIELDS) {
      expect(within(vehicleType).getByRole('textbox', { name: i18n.t(f.labelKey) })).toHaveAttribute('readonly')
    }
    // A provider configuration's names are the catalogue's too: no inputs for them.
    expect(within(sheet).queryByRole('textbox', { name: i18n.t('catalogueBrowse.columns.brand') })).not.toBeInTheDocument()
  })
})
