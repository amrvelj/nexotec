// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_READABLE_MODULES, installFakeBackend, status } from '../test/fakeBackend'
import { DmsShell } from './DmsShell'

// KAN-910 criterion 33 — the global search finds the screens of «Verwaltung» by name for whom the
// sidebar shows them, and the «Nexotec» ones for platform staff: menus, tabs and the sections of
// «Erweitert», from the table the sidebar reads (`shared/administrationMenus.ts`), filtered by
// entitlement, with no request of its own.

const EMPTY_PAGE = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }

interface Session {
  manager?: boolean
  accessRoles?: string[]
  entitlements?: string[]
  betriebStatus?: string
  language?: string
}

function Where() {
  return <p>{`at ${useLocation().pathname}`}</p>
}

function renderShell({ manager = false, accessRoles = ['sales'], entitlements = ALL_ENTITLEMENTS, betriebStatus = 'active', language = 'de' }: Session) {
  const betrieb = { id: 'd-1', legalName: 'Garage Nord AG', status: betriebStatus }
  // Until its activation the API answers a Betrieb nothing outside its administration (KAN-214).
  const page = () => (betriebStatus === 'pending_onboarding' ? status(404) : EMPTY_PAGE)
  const backend = installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: language, density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'User', email: 'user@example.ch', role: 'gm', accessRoles, status: 'active', version: 1 },
        activeDealership: betrieb,
        memberships: [betrieb],
        entitlements,
        readableModules: ALL_READABLE_MODULES,
        isActiveDealershipManager: manager,
      }),
    },
    { method: 'GET', match: /\/vehicle-mdm\/search$/, handler: () => (betriebStatus === 'pending_onboarding' ? status(404) : { resolved: null, pickerCandidates: [], filtered: EMPTY_PAGE }) },
    { method: 'GET', match: /\/(contacts|stock-items|deals|valuations|service-orders|articles)$/, handler: page },
  ])
  renderWithProviders(
    <DmsShell>
      <Routes>
        <Route path="*" element={<Where />} />
      </Routes>
    </DmsShell>,
  )
  return backend
}

async function search(query: string) {
  await userEvent.click(await screen.findByRole('button', { name: i18n.t('shell.globalSearch.placeholder') }))
  await userEvent.type(screen.getByRole('combobox'), query)
}

const found = async () => (await screen.findAllByRole('option')).map((option) => option.textContent)
const nothing = () => screen.findByText(i18n.t('shell.globalSearch.noResults'))

afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

describe('the global search finds screens (KAN-910 criterion 33)', () => {
  it('a Betriebs-Admin finds a section of «Erweitert» by name, and opens it', async () => {
    renderShell({ manager: true })
    await search('nummern')
    const option = await screen.findByRole('option', { name: /Nummernkreise/ })
    expect(within(option).getByText('Erweitert')).toBeInTheDocument()
    expect(within(screen.getByRole('dialog')).getByText('Verwaltung')).toBeInTheDocument()
    await userEvent.click(option)
    expect(await screen.findByText('at /administration/advanced/number-ranges')).toBeInTheDocument()
  })

  it('finds a menu and a tab, the ones whose name begins with what was typed first', async () => {
    renderShell({ manager: true })
    await search('st')
    // «Standorte», «Standardtexte» and «Stundenansätze» begin with it; «Bestand» (KAN-1628) and «Werkstatt» hold it.
    expect(await found()).toEqual(['StandorteBetrieb', 'StandardtexteBetrieb', 'StundenansätzeWerkstatt', 'BestandVerkauf', 'Werkstatt'])
  })

  it('needs no accent', async () => {
    renderShell({ manager: true })
    await search('veroffentlichung')
    expect(await found()).toEqual(['VeröffentlichungVerkauf'])
  })

  it('leaves out what the Betrieb is not entitled to', async () => {
    renderShell({ manager: true, entitlements: ['sales'] })
    await search('grundwerte')
    expect(await nothing()).toBeInTheDocument()
  })

  it('finds no screen of «Verwaltung» for a user without the flag', async () => {
    renderShell({})
    await search('nummern')
    expect(await nothing()).toBeInTheDocument()
  })

  it('finds the screens of «Nexotec» for platform staff only', async () => {
    renderShell({ accessRoles: ['platform_admin'] })
    await search('referenz')
    const option = await screen.findByRole('option', { name: /Referenzdaten/ })
    expect(within(option).getByText('Inhalte')).toBeInTheDocument()
    expect(within(screen.getByRole('dialog')).getByText('Nexotec')).toBeInTheDocument()
    await userEvent.click(option)
    expect(await screen.findByText('at /platform/content/reference')).toBeInTheDocument()
  })

  it('a Betriebs-Admin finds nothing of «Nexotec»', async () => {
    renderShell({ manager: true })
    await search('referenz')
    expect(await nothing()).toBeInTheDocument()
  })

  it('searches the names of the UI language', async () => {
    renderShell({ manager: true, language: 'fr' })
    await screen.findByRole('button', { name: 'Rechercher…' })
    await search('securite')
    expect(await screen.findByRole('option', { name: /Sécurité/ })).toBeInTheDocument()
  })

  it('works while the Betrieb is being set up, when every other route answers 404 (D-A-21)', async () => {
    const backend = renderShell({ manager: true, betriebStatus: 'pending_onboarding' })
    await search('nummern')
    expect(await screen.findByRole('option', { name: /Nummernkreise/ })).toBeInTheDocument()
    expect(backend.callsTo(/\/contacts$/)).toHaveLength(0)
  })
})
