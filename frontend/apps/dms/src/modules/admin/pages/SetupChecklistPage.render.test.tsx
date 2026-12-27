// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { SetupChecklistPage } from './SetupChecklistPage'

// KAN-214 — Dealer Administration › Setup: the derived checklist with what
// each item blocks and where to fix it; «Betrieb aktivieren» with the ToS /
// DPA acceptance and the number-range freeze warning, accepted before the
// activation, which goes under If-Match.

const ITEMS = ['branding', 'vat_and_rounding', 'bank_account', 'number_ranges', 'location_opening_hours', 'users']
const LINKS: Record<string, string> = {
  branding: '/administration/advanced/branding',
  vat_and_rounding: '/administration/advanced/company-data',
  bank_account: '/administration/advanced/company-data',
  number_ranges: '/administration/advanced/number-ranges',
  location_opening_hours: '/administration/business/locations',
  users: '/administration/business/users',
}

// KAN-1267 (ADR-380 (10)): activation waits only for what a document needs.
const REQUIRED = ['vat_and_rounding', 'bank_account', 'number_ranges', 'labour_rates']

const summary = (documentType: 'tos' | 'dpa') => ({
  id: `doc-${documentType}`,
  documentType,
  version: '0.9',
  language: 'de',
  effectiveDate: '2026-11-14',
  title: documentType === 'tos' ? 'Nutzungsbedingungen (Entwurf)' : 'Auftragsverarbeitungsvertrag (Entwurf)',
  draft: true,
})

const checklist = (overrides: Record<string, unknown> = {}, open: string[] = []) => ({
  dealershipId: 'dealership-1',
  status: 'pending_onboarding',
  complete: open.length === 0,
  readyForActivation: !open.some((code) => REQUIRED.includes(code)),
  items: ITEMS.map((code) => ({
    code,
    complete: !open.includes(code),
    blocks: null,
    link: LINKS[code],
    requiredForActivation: REQUIRED.includes(code),
  })),
  legalAcceptance: { documents: [summary('dpa'), summary('tos')], dueBy: '2026-12-14', held: false },
  legalDocumentsFinal: true,
  mayActivate: false,
  numberRangesConfirmedAt: null,
  version: 7,
  ...overrides,
})

function install(body: unknown, extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    { method: 'GET', match: /^\/dealerships\/dealership-1\/setup-checklist$/, handler: () => body },
    {
      method: 'GET',
      match: /^\/legal-documents\/current$/,
      handler: () => ({
        items: (['dpa', 'tos'] as const).map((type) => ({
          ...summary(type),
          bodyMarkdown: `> **Entwurf 0.9**\n\n## 1. Gegenstand\n\nText ${type}.`,
          acceptanceGraceDays: 30,
          publishedAt: '2026-11-14T00:00:00Z',
        })),
      }),
    },
  ])
}

afterEach(() => {
  cleanup()
})

describe('SetupChecklistPage (KAN-214)', () => {
  it('lists every item with its state and a link to the screen that completes it', async () => {
    install(checklist({}, ['bank_account', 'number_ranges']))
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })

    const table = await screen.findByRole('table', { name: i18n.t('setup.itemsTitle') })
    const bank = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('setup.items.bank_account.title')) })
    expect(within(bank).getByText(i18n.t('setup.missing'))).toBeInTheDocument()
    expect(within(bank).getByRole('link', { name: i18n.t('setup.open') })).toHaveAttribute('href', '/administration/advanced/company-data')
    const branding = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('setup.items.branding.title')) })
    expect(within(branding).getByText(i18n.t('setup.complete'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('setup.pendingNotice'))).toBeInTheDocument()
    // Incomplete: activation is not offered yet.
    expect(screen.getByRole('button', { name: i18n.t('setup.activate.button') })).toBeDisabled()
    expect(screen.getByText(i18n.t('setup.activate.incomplete'))).toBeInTheDocument()
  })

  it('activation needs both documents ticked, accepts them, then activates under If-Match', async () => {
    const user = userEvent.setup()
    const backend = install(checklist(), [
      { method: 'POST', match: /\/legal-acceptances$/, handler: () => status(201, { id: 'acc' }) },
      { method: 'POST', match: /\/activation$/, handler: () => ({ dealershipId: 'dealership-1', status: 'active', activatedAt: '2026-11-14T10:00:00Z', version: 8 }) },
    ])
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })

    await user.click(await screen.findByRole('button', { name: i18n.t('setup.activate.button') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('setup.activate.title') })
    expect(within(dialog).getByText(i18n.t('setup.activate.freezeWarning'))).toBeInTheDocument()
    const submit = within(dialog).getByRole('button', { name: i18n.t('setup.activate.submit') })
    const boxes = await within(dialog).findAllByRole('checkbox')
    expect(boxes).toHaveLength(2)
    // KAN-847 (Anto, 28.11: confirmation ticks too): never held back — an unticked document
    // says so beside its tick and nothing is sent.
    expect(submit).toBeEnabled()
    await user.click(submit)
    const unticked = await within(dialog).findAllByText(/^Bitte bestätigen Sie, dass Sie «/)
    expect(unticked).toHaveLength(2)
    expect(backend.calls.filter((c) => c.method === 'POST')).toHaveLength(0)
    await user.click(boxes[0])
    await user.click(submit)
    expect(within(dialog).getAllByText(/^Bitte bestätigen Sie, dass Sie «/)).toHaveLength(1)
    expect(backend.calls.filter((c) => c.method === 'POST')).toHaveLength(0)
    await user.click(boxes[1])
    await user.click(submit)

    await waitFor(() => expect(backend.calls.some((c) => c.method === 'POST' && c.pathname.endsWith('/activation'))).toBe(true))
    const posts = backend.calls.filter((c) => c.method === 'POST')
    expect(posts.map((c) => c.pathname)).toEqual([
      '/dealerships/dealership-1/legal-acceptances',
      '/dealerships/dealership-1/legal-acceptances',
      '/dealerships/dealership-1/activation',
    ])
    expect(posts.slice(0, 2).map((c) => (c.body as { legalDocumentId: string }).legalDocumentId).sort()).toEqual(['doc-dpa', 'doc-tos'])
    expect(posts[2].headers.get('if-match')).toBe('7')
  })

  it('says why the server refused the activation, in the UI language', async () => {
    const user = userEvent.setup()
    install(checklist(), [
      { method: 'POST', match: /\/legal-acceptances$/, handler: () => status(201, { id: 'acc' }) },
      {
        method: 'POST',
        match: /\/activation$/,
        handler: () =>
          status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'setup_checklist_incomplete', missing: ['users'] } } }),
      },
    ])
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })
    await user.click(await screen.findByRole('button', { name: i18n.t('setup.activate.button') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('setup.activate.title') })
    for (const box of await within(dialog).findAllByRole('checkbox')) await user.click(box)
    await user.click(within(dialog).getByRole('button', { name: i18n.t('setup.activate.submit') }))
    expect(await within(dialog).findByText(i18n.t('apiRefusal.reasons.setup_checklist_incomplete'))).toBeInTheDocument()
  })

  it('production waits for the final texts: activation is not offered on a draft', async () => {
    install(checklist({ legalDocumentsFinal: false }))
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })
    expect(await screen.findByText(i18n.t('setup.legal.notFinal'))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: i18n.t('setup.activate.button') })).toBeDisabled()
  })

  it('an active Betrieb shows what each item blocks after activation, and no activation', async () => {
    install(
      checklist(
        {
          status: 'active',
          items: [
            {
              code: 'location_opening_hours',
              complete: false,
              blocks: 'marketplace_publishing',
              link: '/administration/business/locations',
              requiredForActivation: false,
            },
          ],
          legalAcceptance: { documents: [], dueBy: null, held: false },
        },
        ['location_opening_hours'],
      ),
    )
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })
    expect(await screen.findByText(i18n.t('setup.blocks.marketplace_publishing'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('setup.activeNotice'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('setup.activate.button') })).not.toBeInTheDocument()
  })

  // KAN-1336: three rows shared one sentence, and «Stundenansätze erfasst» was really the choice
  // net or incl. VAT; the planner's people and workplaces were not in the guide at all.
  it('says in each row what to do and why, in its own words', async () => {
    const codes = ['labour_rates.rates_entered', 'planning.grid_minutes', 'planning.slot_minutes', 'planner_resources']
    install(
      checklist(
        {
          items: codes.map((code) => ({
            code,
            complete: false,
            blocks: null,
            link: code === 'planner_resources' ? '/administration/workshop/planner-resources' : '/administration/settings/planning',
            requiredForActivation: false,
            refusesItsUse: true,
          })),
        },
        codes,
      ),
    )
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })
    const table = await screen.findByRole('table', { name: i18n.t('setup.itemsTitle') })
    const row = (title: string) => within(table).getByRole('row', { name: (n) => n.startsWith(title) })
    expect(within(row('Stundenansätze netto oder inkl. MWST')).getByText(/^Legen Sie fest, ob Sie Ihre Stundenansätze netto/)).toBeInTheDocument()
    expect(within(row('Raster des Planers')).getByText(/^Legen Sie fest, in welchen Schritten/)).toBeInTheDocument()
    expect(within(row('Dauer eines Annahme- oder Abholtermins')).getByText(/^Legen Sie fest, wie viel Zeit/)).toBeInTheDocument()
    const planner = row('Personen und Arbeitsplätze im Planer')
    expect(within(planner).getByText(/^Erfassen Sie an einem aktiven Standort mindestens eine Person/)).toBeInTheDocument()
    expect(within(planner).getByRole('link', { name: i18n.t('setup.open') })).toHaveAttribute(
      'href',
      '/administration/workshop/planner-resources',
    )
    expect(within(table).queryByText(i18n.t('setup.settingItem.description'))).not.toBeInTheDocument()
  })

  it('names a setting item the guide has no words for by the setting\'s label and links to its area (KAN-805)', async () => {
    i18n.addResource('de', 'translation', 'settings.keys.testarea.wait_minutes.label', 'Wartezeit')
    install(
      checklist(
        {
          items: [
            { code: 'testarea.wait_minutes', complete: false, blocks: null, link: '/administration/settings/testarea', requiredForActivation: false },
          ],
        },
        ['testarea.wait_minutes'],
      ),
    )
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })
    const table = await screen.findByRole('table', { name: i18n.t('setup.itemsTitle') })
    const row = within(table).getByRole('row', { name: (n) => n.startsWith('Wartezeit') })
    // What completes it: the Betrieb's own value (ADR-216), never values at the locations alone.
    expect(
      within(row).getByText('Die Einstellung hat einen Wert für den Betrieb. Ein Wert eines Standorts gilt dort, erfüllt diesen Punkt aber nicht.'),
    ).toBeInTheDocument()
    // KAN-1267: a setting item is a reminder — it can wait, and says it blocks nothing.
    expect(within(row).getByText(i18n.t('setup.canWait'))).toBeInTheDocument()
    expect(within(row).getByText(i18n.t('setup.blocks.nothing'))).toBeInTheDocument()
    expect(within(row).getByRole('link', { name: i18n.t('setup.open') })).toHaveAttribute(
      'href',
      '/administration/settings/testarea',
    )
  })
})

// KAN-1267 (ADR-380 (10); Anto, 2026-12-10, «Only what a document needs»): logo, opening hours
// and the rest are reminders — «Kann warten», listed with their links, never holding activation back.
describe('SetupChecklistPage — reminders that can wait (KAN-1267)', () => {
  it('offers «Betrieb aktivieren» with logo and opening hours open, each marked «Kann warten» and listed', async () => {
    install(checklist({}, ['branding', 'location_opening_hours']))
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })

    const table = await screen.findByRole('table', { name: i18n.t('setup.itemsTitle') })
    for (const code of ['branding', 'location_opening_hours']) {
      const row = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t(`setup.items.${code}.title`)) })
      expect(within(row).getByText(i18n.t('setup.canWait'))).toBeInTheDocument()
      expect(within(row).queryByText(i18n.t('setup.blocks.activation'))).not.toBeInTheDocument()
    }
    const vat = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('setup.items.vat_and_rounding.title')) })
    expect(within(vat).getByText(i18n.t('setup.blocks.activation'))).toBeInTheDocument()

    const reminders = screen.getByRole('region', { name: i18n.t('setup.reminders.title') })
    expect(within(reminders).getByText(i18n.t('setup.items.branding.title'))).toBeInTheDocument()
    expect(within(reminders).getByText(i18n.t('setup.items.location_opening_hours.title'))).toBeInTheDocument()
    expect(within(reminders).getAllByRole('link', { name: i18n.t('setup.open') }).map((a) => a.getAttribute('href'))).toEqual([
      '/administration/advanced/branding',
      '/administration/business/locations',
    ])
    expect(screen.getByRole('button', { name: i18n.t('setup.activate.button') })).toBeEnabled()
    expect(screen.queryByText(i18n.t('setup.activate.incomplete'))).not.toBeInTheDocument()
  })

  it('holds activation back while an item a document needs is open, whatever can wait', async () => {
    install(checklist({}, ['branding', 'bank_account']))
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })

    const table = await screen.findByRole('table', { name: i18n.t('setup.itemsTitle') })
    const bank = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('setup.items.bank_account.title')) })
    expect(within(bank).getByText(i18n.t('setup.missing'))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: i18n.t('setup.activate.button') })).toBeDisabled()
    expect(screen.getByText(i18n.t('setup.activate.incomplete'))).toBeInTheDocument()
  })

  it('says that a setting its area refuses to work without blocks that work, never «Sperrt nichts»', async () => {
    install(
      checklist(
        {
          items: [
            {
              code: 'planning.grid_minutes',
              complete: false,
              blocks: null,
              link: '/administration/settings/planning',
              requiredForActivation: false,
              refusesItsUse: true,
            },
          ],
        },
        ['planning.grid_minutes'],
      ),
    )
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })
    const table = await screen.findByRole('table', { name: i18n.t('setup.itemsTitle') })
    const row = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('setup.settingItems.planning.grid_minutes.title')) })
    expect(within(row).getByText(i18n.t('setup.blocks.ownUse'))).toBeInTheDocument()
    expect(within(row).queryByText(i18n.t('setup.blocks.nothing'))).not.toBeInTheDocument()
  })

  it('an active Betrieb lists its open reminders with their links', async () => {
    install(checklist({ status: 'active', legalAcceptance: { documents: [], dueBy: null, held: false } }, ['branding']))
    renderWithProviders(<SetupChecklistPage />, { route: '/administration/advanced/setup' })

    const reminders = await screen.findByRole('region', { name: i18n.t('setup.reminders.title') })
    expect(within(reminders).getByText(i18n.t('setup.items.branding.title'))).toBeInTheDocument()
    expect(within(reminders).getByRole('link', { name: i18n.t('setup.open') })).toHaveAttribute('href', '/administration/advanced/branding')
    expect(screen.getByText(i18n.t('setup.activeNotice'))).toBeInTheDocument()
  })
})
