// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import { BreadcrumbProvider, type BreadcrumbSegment } from '@nexotec/ui-kit'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../../test/fakeBackend'
import { AdvancedPage } from './AdvancedPage'

// KAN-910 criteria 21 to 23 (D-A-43, D-A-21): the overview «Erweitert» — its headings and cards
// in the ruled order, what is still open from the setup checklist and the status page, and
// «Einrichtung» standing first at full width until the Betrieb is active.

const checklistItem = (code: string, complete: boolean, link: string) => ({ code, complete, link, blocks: null, requiredForActivation: false })

const DONE = [
  checklistItem('branding', true, '/administration/advanced/branding'),
  checklistItem('vat_and_rounding', true, '/administration/advanced/company-data'),
]

const statusItem = (overrides: Record<string, unknown>) => ({
  key: 'number_range.offer',
  source: 'number_ranges',
  state: 'warning',
  messageKey: 'statusPage.items.numberRange.nearlyExhausted',
  params: { documentType: 'offer', percent: 93 },
  link: '/administration/advanced/number-ranges',
  incident: null,
  ...overrides,
})

interface Given {
  betriebStatus?: string
  entitlements?: string[]
  checklist?: ReturnType<typeof checklistItem>[] | null
  statusItems?: ReturnType<typeof statusItem>[] | null
}

function renderOverview({ betriebStatus = 'active', entitlements = ALL_ENTITLEMENTS, checklist = DONE, statusItems = [] }: Given = {}) {
  const betrieb = { id: 'dealership-1', legalName: 'Garage Nord AG', status: betriebStatus }
  installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch', accessRoles: ['sales'] },
        activeDealership: betrieb,
        memberships: [betrieb],
        entitlements,
        writableCapabilities: [],
        isActiveDealershipManager: true,
      }),
    },
    {
      method: 'GET',
      match: /^\/dealerships\/dealership-1\/setup-checklist$/,
      handler: () => (checklist ? { dealershipId: 'dealership-1', status: betriebStatus, items: checklist, version: 1 } : status(500)),
    },
    {
      method: 'GET',
      match: /^\/dealerships\/dealership-1\/status$/,
      handler: () =>
        statusItems ? { dealershipId: 'dealership-1', state: 'ok', attentionCount: statusItems.length, items: statusItems } : status(500),
    },
  ])
  const crumbs: BreadcrumbSegment[][] = []
  renderWithProviders(
    <BreadcrumbProvider value={(segments) => crumbs.push(segments)}>
      <AdvancedPage />
    </BreadcrumbProvider>,
    { route: '/administration/advanced' },
  )
  return crumbs
}

const headings = () => screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent)
const cards = (group: string) =>
  within(screen.getByRole('region', { name: group }))
    .getAllByRole('link')
    .map((link) => [link.getAttribute('aria-labelledby') && document.getElementById(link.getAttribute('aria-labelledby')!)?.textContent, link.getAttribute('href')])
const card = (name: string) => screen.findByRole('link', { name })

describe('Verwaltung › Erweitert: the overview (criterion 21)', () => {
  it('shows its headings and cards in the ruled order, each card a link to its page', async () => {
    const crumbs = renderOverview()
    expect(await screen.findByRole('heading', { level: 1, name: 'Erweitert' })).toBeInTheDocument()
    await card('Grundwerte')
    expect(headings()).toEqual(['Betrieb', 'Dokumente', 'Anbindungen', 'Werkstatt'])
    expect(cards('Betrieb')).toEqual([
      ['Einrichtung', '/administration/advanced/setup'],
      ['Firmendaten', '/administration/advanced/company-data'],
      ['Sicherheit', '/administration/advanced/security'],
      ['Nummernkreise', '/administration/advanced/number-ranges'],
      ['Datenexport', '/administration/advanced/export'],
      ['Support-Sitzungen', '/administration/advanced/support-sessions'],
    ])
    expect(cards('Dokumente')).toEqual([
      ['Logo und Farben', '/administration/advanced/branding'],
      ['Briefkopf und Vorlage', '/administration/advanced/letterhead'],
    ])
    expect(cards('Anbindungen')).toEqual([
      ['Integrationen', '/administration/advanced/integrations'],
      ['Mails an Kontakte', '/administration/advanced/mail'],
      ['KI-Texte', '/administration/advanced/ai'],
    ])
    expect(cards('Werkstatt')).toEqual([['Grundwerte', '/administration/advanced/base-values']])
    expect(crumbs.at(-1)).toEqual(['Verwaltung', 'Erweitert'])
  })

  it('without the Werkstatt module leaves out its card, and the heading with it', async () => {
    renderOverview({ entitlements: ['sales'] })
    await card('Firmendaten')
    expect(headings()).toEqual(['Betrieb', 'Dokumente', 'Anbindungen'])
    expect(screen.queryByRole('link', { name: 'Grundwerte' })).not.toBeInTheDocument()
  })
})

describe('«Offen» on a card (criterion 22)', () => {
  it('names what the checklist still misses, on the card of the screen that completes it', async () => {
    renderOverview({
      checklist: [
        checklistItem('vat_and_rounding', false, '/administration/advanced/company-data'),
        checklistItem('bank_account', false, '/administration/advanced/company-data'),
        checklistItem('branding', true, '/administration/advanced/branding'),
        // The API links a setting by its area; the card is the one of the screen showing it.
        checklistItem('labour_rates.rates_entered', false, '/administration/settings/labour_rates'),
        // Completed on a screen outside «Erweitert»: no card of this page says so.
        checklistItem('users', false, '/administration/business/users'),
      ],
    })
    const company = await card('Firmendaten')
    await waitFor(() => expect(within(company).getByText('Offen')).toBeInTheDocument())
    expect(company).toHaveAccessibleDescription(/Offen: .+, .+\.$/)
    expect(within(await card('Grundwerte')).getByText('Offen')).toBeInTheDocument()
    expect(within(await card('Logo und Farben')).queryByText('Offen')).not.toBeInTheDocument()
    expect(screen.getByText(/2 Bereiche sind noch offen\./)).toBeInTheDocument()
  })

  it('says the status page’s sentences, two of them, and counts the rest', async () => {
    renderOverview({
      statusItems: ['offer', 'contract', 'offer', 'contract'].map((documentType, index) =>
        statusItem({ key: `number_range.${index}`, params: { documentType, percent: 90 + index } }),
      ),
    })
    const ranges = await card('Nummernkreise')
    await waitFor(() => expect(within(ranges).getByText('Offen')).toBeInTheDocument())
    expect(ranges).toHaveTextContent('90')
    expect(ranges).toHaveTextContent('91')
    expect(ranges).not.toHaveTextContent('92')
    expect(ranges).toHaveTextContent('2 weitere Punkte.')
    expect(screen.getByText(/1 Bereich ist noch offen\./)).toBeInTheDocument()
  })

  it('shows no badge for an item in order, or for one no screen fixes', async () => {
    renderOverview({ statusItems: [statusItem({ state: 'ok' }), statusItem({ key: 'nexotec.incident', link: null })] })
    await card('Nummernkreise')
    await waitFor(() => expect(screen.getByText('Betrieb aktiv')).toBeInTheDocument())
    expect(screen.queryByText('Offen')).not.toBeInTheDocument()
    expect(screen.queryByText(/noch offen/)).not.toBeInTheDocument()
  })

  it.each([
    ['the checklist', { checklist: null }],
    ['the status page', { statusItems: null }],
  ])('says so when %s cannot be read: a missing badge then means nothing', async (_name, given) => {
    renderOverview(given)
    expect(await screen.findByText(/Was noch offen ist, konnte nicht geladen werden/)).toBeInTheDocument()
    expect(await card('Firmendaten')).toHaveAttribute('href', '/administration/advanced/company-data')
  })
})

describe('«Einrichtung» (criterion 23)', () => {
  const FIVE_OF_EIGHT = Array.from({ length: 8 }, (_, index) =>
    checklistItem(`step-${index}`, index < 5, '/administration/business/users'),
  )

  it('until the Betrieb is active stands first at full width, with its progress and the button', async () => {
    renderOverview({ betriebStatus: 'pending_onboarding', checklist: FIVE_OF_EIGHT })
    const setup = await screen.findByRole('group', { name: 'Einrichtung' })
    const items = within(screen.getByRole('region', { name: 'Betrieb' })).getAllByRole('listitem')
    expect(items[0]).toContainElement(setup)
    expect(items.filter((item) => item.hasAttribute('data-wide'))).toEqual([items[0]])
    expect(await within(setup).findByText('5 von 8 erledigt')).toBeInTheDocument()
    expect(within(setup).getByRole('progressbar', { name: 'Einrichtung' })).toHaveAttribute('aria-valuetext', '5 von 8 erledigt')
    expect(within(setup).getByRole('link', { name: 'Einrichtung fortsetzen' })).toHaveAttribute('href', '/administration/advanced/setup')
    expect(screen.queryByText('Betrieb aktiv')).not.toBeInTheDocument()
  })

  it('afterwards is an ordinary card saying «Betrieb aktiv»', async () => {
    renderOverview({ checklist: FIVE_OF_EIGHT })
    const setup = await card('Einrichtung')
    expect(within(setup).getByText('Betrieb aktiv')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Einrichtung fortsetzen' })).not.toBeInTheDocument()
  })
})
