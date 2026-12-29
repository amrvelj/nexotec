// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, type FakeRoute } from '../../../../test/fakeBackend'
import { CopyConfigurationSection } from './CopyConfigurationSection'
import i18n from '../../../../i18n'

// KAN-220 — Firmendaten › «Konfiguration übernehmen von …»: only the active
// Betrieb's manager sees it, and only with a sister Betrieb to copy from; the
// preview is the server's dry run, the confirmation sends the same request
// with dryRun false, and the result says what was copied.

const ME = (isActiveDealershipManager: boolean, entitlements: readonly string[] = ALL_ENTITLEMENTS): FakeRoute => ({
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch' },
    activeDealership: { id: 'dealership-1', legalName: 'Garage Ziel AG' },
    memberships: [
      { id: 'dealership-1', legalName: 'Garage Ziel AG' },
      { id: 'dealership-2', legalName: 'Garage Quelle AG' },
    ],
    entitlements,
    writableCapabilities: ALL_GATED_CAPABILITIES,
    isActiveDealershipManager,
  }),
})

const SOURCES: FakeRoute = {
  method: 'GET',
  match: /\/dealerships\/dealership-1\/copy-configuration\/sources$/,
  handler: () => ({ items: [{ id: 'dealership-2', legalName: 'Garage Quelle AG' }] }),
}

const result = (dryRun: boolean) => ({
  sourceDealershipId: 'dealership-2',
  sourceLegalName: 'Garage Quelle AG',
  dryRun,
  items: [
    { subset: 'standard_texts', key: 'offer.intro.standard', outcome: 'created', label: 'Unsere Einleitung', language: 'de', reason: null },
    { subset: 'document_template', key: 'header_notes', outcome: 'overwritten', label: null, language: null, reason: null },
    { subset: 'number_ranges', key: 'offer', outcome: 'skipped', label: 'OF-{counter:5}', language: null, reason: 'number_range_frozen' },
  ],
  counts: { created: 1, overwritten: 1, unchanged: 0, skipped: 1 },
})

describe('CopyConfigurationSection (KAN-220)', () => {
  it('previews the dry run, then copies with the same request and reports the result', async () => {
    const backend = installFakeBackend([
      ME(true),
      SOURCES,
      {
        method: 'POST',
        match: /\/dealerships\/dealership-1\/copy-configuration$/,
        handler: (req) => result((req.body as { dryRun: boolean }).dryRun),
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<CopyConfigurationSection dealershipId="dealership-1" />, { route: '/administration/business/company' })

    const section = within(await screen.findByRole('region', { name: 'Konfiguration übernehmen von …' }))
    const preview = section.getByRole('button', { name: 'Vorschau anzeigen' })
    // KAN-868: no source chosen — the preview says so beside the field and asks nothing.
    await user.click(preview)
    expect(section.getByText('Wählen Sie den Betrieb, aus dem übernommen wird.')).toBeInTheDocument()
    expect(backend.callsTo(/\/copy-configuration$/, 'POST')).toHaveLength(0)
    await user.click(section.getByRole('textbox', { name: 'Betrieb, aus dem übernommen wird' }))
    await user.click(await screen.findByRole('option', { name: 'Garage Quelle AG' }))
    // Leave the number ranges out.
    await user.click(section.getByRole('checkbox', { name: (n) => n.startsWith('Nummernkreis-Muster') }))
    await user.click(preview)

    const table = within(await section.findByRole('table', { name: 'Was übernommen wird' }))
    expect(table.getByText('Unsere Einleitung')).toBeInTheDocument()
    expect(table.getByText('Neu')).toBeInTheDocument()
    expect(table.getByText('Wird überschrieben')).toBeInTheDocument()
    expect(table.getByText('Dieser Nummernkreis hat schon eine Nummer vergeben und ist gesperrt.')).toBeInTheDocument()
    const posts = () => backend.callsTo(/\/copy-configuration$/, 'POST')
    expect(posts()[0].body).toEqual({ sourceDealershipId: 'dealership-2', subsets: ['standard_texts', 'document_template', 'contact_groups', 'settings', 'labour_rate_categories', 'service_catalogue'], dryRun: true })

    await user.click(section.getByRole('button', { name: '2 Änderungen übernehmen' }))
    await waitFor(() => expect(posts()).toHaveLength(2))
    expect(posts()[1].body).toEqual({ sourceDealershipId: 'dealership-2', subsets: ['standard_texts', 'document_template', 'contact_groups', 'settings', 'labour_rate_categories', 'service_catalogue'], dryRun: false })
    expect(await section.findByText(/übernommen: 1 neu/)).toHaveTextContent(
      'Aus Garage Quelle AG übernommen: 1 neu, 1 überschrieben, 1 übersprungen.',
    )
    const done = within(await section.findByRole('table', { name: 'Was übernommen wird' }))
    expect(done.getByText('Überschrieben')).toBeInTheDocument()
    expect(done.queryByText('Wird überschrieben')).toBeNull()
  })

  // KAN-868 (Anto, 29.11.2026): a confirmation that would change nothing says «Keine Änderungen»
  // and copies nothing.
  it('confirming a preview with nothing to copy says «Keine Änderungen» and sends nothing more', async () => {
    const backend = installFakeBackend([
      ME(true),
      SOURCES,
      {
        method: 'POST',
        match: /\/dealerships\/dealership-1\/copy-configuration$/,
        handler: () => ({
          sourceDealershipId: 'dealership-2',
          sourceLegalName: 'Garage Quelle AG',
          dryRun: true,
          items: [{ subset: 'standard_texts', key: 'offer.intro.standard', outcome: 'unchanged', label: 'Unsere Einleitung', language: 'de', reason: null }],
          counts: { created: 0, overwritten: 0, unchanged: 1, skipped: 0 },
        }),
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<CopyConfigurationSection dealershipId="dealership-1" />, { route: '/administration/business/company' })
    const section = within(await screen.findByRole('region', { name: 'Konfiguration übernehmen von …' }))
    await user.click(section.getByRole('textbox', { name: 'Betrieb, aus dem übernommen wird' }))
    await user.click(await screen.findByRole('option', { name: 'Garage Quelle AG' }))
    await user.click(section.getByRole('button', { name: 'Vorschau anzeigen' }))
    await section.findByRole('table', { name: 'Was übernommen wird' })
    const posts = () => backend.callsTo(/\/copy-configuration$/, 'POST')
    await waitFor(() => expect(posts()).toHaveLength(1))

    await user.click(section.getByRole('button', { name: '0 Änderungen übernehmen' }))
    expect(section.getByRole('status')).toHaveTextContent('Keine Änderungen')
    expect(posts()).toHaveLength(1)
  })

  it('lists a setting by its label, and a stale source value as skipped (KAN-805)', async () => {
    i18n.addResource('de', 'translation', 'settings.keys.testarea.wait_minutes.label', 'Wartezeit')
    i18n.addResource('de', 'translation', 'settings.keys.testarea.desk_note.label', 'Hinweis am Empfang')
    installFakeBackend([
      ME(true),
      SOURCES,
      {
        method: 'POST',
        match: /\/dealerships\/dealership-1\/copy-configuration$/,
        handler: () => ({
          sourceDealershipId: 'dealership-2',
          sourceLegalName: 'Garage Quelle AG',
          dryRun: true,
          items: [
            { subset: 'settings', key: 'testarea.desk_note', outcome: 'created', label: null, language: null, reason: null },
            { subset: 'settings', key: 'testarea.wait_minutes', outcome: 'skipped', label: null, language: null, reason: 'setting_value_stale' },
            // KAN-1670: the other Betrieb's reservation of ownership is off.
            { subset: 'standard_texts', key: 'contract.title_retention.standard', outcome: 'skipped', label: 'Vorbehalt', language: 'de', reason: 'standard_text_always_on' },
            // KAN-1389: a package whose need the target's planner lists lack is skipped whole.
            { subset: 'service_catalogue', key: 'Hochvolt-Service', outcome: 'skipped', label: 'Hochvolt-Service', language: null, reason: 'planner_need_missing' },
          ],
          counts: { created: 1, overwritten: 0, unchanged: 0, skipped: 3 },
        }),
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<CopyConfigurationSection dealershipId="dealership-1" />, { route: '/administration/business/company' })

    const section = within(await screen.findByRole('region', { name: 'Konfiguration übernehmen von …' }))
    expect(section.getByRole('checkbox', { name: (n) => n.startsWith('Einstellungen') })).toBeChecked()
    await user.click(section.getByRole('textbox', { name: 'Betrieb, aus dem übernommen wird' }))
    await user.click(await screen.findByRole('option', { name: 'Garage Quelle AG' }))
    await user.click(section.getByRole('button', { name: 'Vorschau anzeigen' }))

    const table = within(await section.findByRole('table', { name: 'Was übernommen wird' }))
    expect(table.getByText('Hinweis am Empfang')).toBeInTheDocument()
    expect(table.getByText('Wartezeit')).toBeInTheDocument()
    expect(
      table.getByText('Der Wert passt nicht mehr zu dieser Einstellung und gilt dort als nicht angegeben.'),
    ).toBeInTheDocument()
    expect(table.getAllByText('Einstellungen')).toHaveLength(2)
    expect(
      table.getByText('Der Text ist im anderen Betrieb ausgeschaltet. Seine Position steht auf jedem Kaufvertrag, deshalb muss er aktiv sein.'),
    ).toBeInTheDocument()
    expect(
      table.getByText(
        'Dieser Betrieb hat in seinen Planer-Listen keinen Eintrag mit dem Namen eines Bedarfs dieses Pakets (Technikertyp, Qualifikation oder Arbeitsplatztyp).',
      ),
    ).toBeInTheDocument()
  })

  it('is absent for a user who is not the active Betrieb’s manager', async () => {
    const backend = installFakeBackend([ME(false), SOURCES])
    renderWithProviders(
      <>
        <h1>Betrieb</h1>
        <CopyConfigurationSection dealershipId="dealership-1" />
      </>,
      { route: '/administration/business/company' },
    )
    expect(await screen.findByRole('heading', { name: 'Betrieb' })).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/\/auth\/me$/, 'GET').length).toBeGreaterThan(0))
    expect(screen.queryByRole('region', { name: 'Konfiguration übernehmen von …' })).toBeNull()
    expect(backend.callsTo(/copy-configuration/, 'GET')).toHaveLength(0)
  })

  it('is absent when there is no sister Betrieb to copy from', async () => {
    const backend = installFakeBackend([
      ME(true),
      { method: 'GET', match: /\/copy-configuration\/sources$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(<CopyConfigurationSection dealershipId="dealership-1" />, { route: '/administration/business/company' })
    await waitFor(() => expect(backend.callsTo(/\/copy-configuration\/sources$/, 'GET')).toHaveLength(1))
    expect(screen.queryByRole('region', { name: 'Konfiguration übernehmen von …' })).toBeNull()
  })

  it('offers the service catalogue only where the Betrieb holds Aftersales (KAN-818)', async () => {
    installFakeBackend([ME(true, ALL_ENTITLEMENTS.filter((module) => module !== 'aftersales')), SOURCES])
    renderWithProviders(<CopyConfigurationSection dealershipId="dealership-1" />, { route: '/administration/business/company' })
    const section = within(await screen.findByRole('region', { name: 'Konfiguration übernehmen von …' }))
    expect(section.getByRole('checkbox', { name: (name) => name.startsWith('Einstellungen') })).toBeInTheDocument()
    expect(section.queryByRole('checkbox', { name: (name) => name.startsWith('Servicekatalog') })).toBeNull()
    // KAN-832: the labour categories are Aftersales' too.
    expect(section.queryByRole('checkbox', { name: (name) => name.startsWith('Arbeitskategorien') })).toBeNull()
  })
})
