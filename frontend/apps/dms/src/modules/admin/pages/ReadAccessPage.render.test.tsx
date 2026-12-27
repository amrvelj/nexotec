// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReadAccessCellRead } from '../../../api/types'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, readableModulesOf, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import { ReadAccessPage } from './ReadAccessPage'

// KAN-872 (ADR-348) — Dealer Administration › Leserechte: seven roles, six modules. Which cell is
// fixed, always readable, partial or takes no «ohne Preise» comes from the API, never from a table here.

const ROLES = ['sales', 'aftersales', 'parts', 'inventory', 'finance', 'technician', 'auditor'] as const
const MODULES = ['stock', 'sales', 'valuations', 'workshop', 'contacts', 'vehicles'] as const
type Role = (typeof ROLES)[number]
type Module = (typeof MODULES)[number]

/** The API's default answer (`GET …/read-access`), as `tests/platform/test_kan872_role_read_access.py` holds it. */
function cell(role: Role, module: Module, overrides: Partial<ReadAccessCellRead> = {}): ReadAccessCellRead {
  const alwaysReadable = module === 'contacts' || module === 'vehicles'
  const readsWorkshop = role !== 'sales' && role !== 'inventory' && role !== 'technician'
  const mayRead = alwaysReadable || (module === 'workshop' ? readsWorkshop : role !== 'technician')
  return {
    role,
    module,
    mayRead,
    withPrices: mayRead,
    isDefault: true,
    isPartial: module === 'workshop' && (role === 'parts' || role === 'auditor'),
    alwaysReadable,
    isFixed: role === 'finance',
    withoutPricesAvailable: !alwaysReadable && role === 'auditor',
    ...overrides,
  }
}

const all = (changed: ReadAccessCellRead[] = []) => ({
  items: ROLES.flatMap((role) =>
    MODULES.map((module) => changed.find((c) => c.role === role && c.module === module) ?? cell(role, module)),
  ),
})

function session(entitlements: string[], writableCapabilities: string[]): FakeRoute {
  const dealership = { id: 'dealership-1', legalName: 'Test Motors AG', status: 'active' }
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: [], isDealerManager: true },
      activeDealership: dealership,
      memberships: [dealership],
      entitlements,
      writableCapabilities,
      readableModules: readableModulesOf(entitlements),
      isActiveDealershipManager: true,
    }),
  }
}

function open({
  changed = [],
  routes = [],
  entitlements = ALL_ENTITLEMENTS,
  writable = ALL_GATED_CAPABILITIES,
}: { changed?: ReadAccessCellRead[]; routes?: FakeRoute[]; entitlements?: string[]; writable?: string[] } = {}) {
  const backend = installFakeBackend([
    ...routes,
    session(entitlements, writable),
    { method: 'GET', match: /^\/dealerships\/dealership-1\/read-access$/, handler: () => all(changed) },
  ])
  renderWithProviders(<ReadAccessPage />, { route: '/administration/business/read-access' })
  return backend
}

const t = i18n.getFixedT('de')
const table = () => screen.findByRole('table', { name: t('readAccess.tableLabel') })
const rowOf = async (role: string) =>
  within(await table())
    .getAllByRole('row')
    .find((row) => within(row).queryByRole('rowheader')?.textContent === role)!
/** The field of a cell: a select named by its role and module. */
const field = (role: string, module: string) => screen.getByRole('textbox', { name: `${role}, ${module}` })

async function options(role: string, module: string) {
  await userEvent.click(field(role, module))
  const listbox = await screen.findByRole('listbox', { name: `${role}, ${module}` })
  return within(listbox).getAllByRole('option')
}

afterEach(() => cleanup())

describe('ReadAccessPage (KAN-872)', () => {
  it('shows a row per role and a column per module, named as the sidebar names them', async () => {
    open()
    const headings = within(await table()).getAllByRole('columnheader').map((th) => th.textContent)
    expect(headings).toEqual(['Rolle', 'Lager', 'Verkauf', 'Bewertungen', 'Werkstatt', 'Kontakte', 'Fahrzeuge'])
    const roles = within(await table()).getAllByRole('rowheader').map((th) => th.textContent)
    expect(roles).toEqual(['Verkauf', 'Aftersales', 'Teile', 'Lager', 'Finanzen', 'Werkstatt', 'Revisor (nur lesen)'])
  })

  it('shows contacts and vehicles as always readable and the finance row as fixed, neither with a field', async () => {
    open()
    const sales = await rowOf('Verkauf')
    expect(within(sales).getAllByText('immer lesbar')).toHaveLength(2)
    expect(within(sales).getAllByRole('textbox')).toHaveLength(4)
    const finance = await rowOf('Finanzen')
    expect(within(finance).queryByRole('textbox')).not.toBeInTheDocument()
    expect(within(finance).getAllByText('darf lesen, mit Preisen')).toHaveLength(4)
    expect(within(finance).getAllByText('fest eingestellt')).toHaveLength(4)
  })

  it('says what «ohne Preise» hides, that the looser setting decides, and that the Betriebs-Admin reads everything', async () => {
    open()
    await table()
    for (const note of ['prices', 'looser', 'closed', 'admin']) expect(screen.getByText(t(`readAccess.notes.${note}`))).toBeInTheDocument()
    expect(screen.queryByText(t('readAccess.moduleNotHeldNotice'))).not.toBeInTheDocument()
  })

  it('offers «ohne Preise» only where the API stores it', async () => {
    open()
    await table()
    expect((await options('Revisor (nur lesen)', 'Verkauf')).map((o) => o.textContent)).toEqual([
      'darf nicht lesen', 'darf lesen, ohne Preise', 'darf lesen, mit Preisen',
    ])
    await userEvent.keyboard('{Escape}')
    expect((await options('Verkauf', 'Verkauf')).map((o) => o.textContent)).toEqual(['darf nicht lesen', 'darf lesen, mit Preisen'])
  })

  it('shows the partial default of parts and the auditor on the workshop, with what it covers', async () => {
    open()
    await table()
    for (const role of ['Teile', 'Revisor (nur lesen)']) {
      expect(field(role, 'Werkstatt')).toHaveValue('Standard: teilweise')
      expect(field(role, 'Werkstatt')).toHaveAccessibleDescription(t('readAccess.partialHint'))
    }
    expect(screen.getAllByText(t('readAccess.partialHint'))).toHaveLength(2)
    expect(field('Aftersales', 'Werkstatt')).toHaveValue('darf lesen, mit Preisen')
    expect(field('Aftersales', 'Werkstatt')).toHaveAccessibleDescription('Standard')
  })

  it('stores a choice through the PUT and offers the way back to the default', async () => {
    const backend = open({
      routes: [
        {
          method: 'PUT',
          match: /\/read-access\/parts\/workshop$/,
          handler: (req: FakeRequest) => cell('parts', 'workshop', { ...(req.body as object), isDefault: false, isPartial: false }),
        },
        { method: 'DELETE', match: /\/read-access\/parts\/workshop$/, handler: () => cell('parts', 'workshop') },
      ],
    })
    await table()
    expect(screen.queryByRole('button', { name: /Auf Standard zurücksetzen/ })).not.toBeInTheDocument()

    const choice = (await options('Teile', 'Werkstatt')).find((o) => o.textContent === 'darf lesen, mit Preisen')!
    await userEvent.click(choice)
    await waitFor(() => expect(field('Teile', 'Werkstatt')).toHaveValue('darf lesen, mit Preisen'))
    const puts = backend.callsTo(/\/dealerships\/dealership-1\/read-access\/parts\/workshop$/, 'PUT')
    expect(puts.map((call) => call.body)).toEqual([{ mayRead: true, withPrices: true }])

    await userEvent.click(screen.getByRole('button', { name: 'Auf Standard zurücksetzen: Teile, Werkstatt' }))
    await waitFor(() => expect(field('Teile', 'Werkstatt')).toHaveValue('Standard: teilweise'))
    expect(backend.callsTo(/\/read-access\/parts\/workshop$/, 'DELETE')).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /Auf Standard zurücksetzen/ })).not.toBeInTheDocument()
  })

  it('«Auf Standard» by keyboard leaves the focus on the field of the cell, also when it is refused', async () => {
    let refuse = true
    open({
      changed: [cell('parts', 'workshop', { isDefault: false, isPartial: false })],
      routes: [
        {
          method: 'DELETE',
          match: /\/read-access\/parts\/workshop$/,
          handler: () => (refuse ? status(500, { error: { code: 'internal_error', message: 'x' } }) : cell('parts', 'workshop')),
        },
      ],
    })
    await table()
    const reset = () => screen.getByRole('button', { name: 'Auf Standard zurücksetzen: Teile, Werkstatt' })
    reset().focus()
    await userEvent.keyboard('{Enter}')
    expect(await screen.findByText(t('readAccess.saveError'))).toBeInTheDocument()
    expect(field('Teile', 'Werkstatt')).toHaveFocus()

    refuse = false
    await userEvent.tab()
    expect(reset()).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    await waitFor(() => expect(field('Teile', 'Werkstatt')).toHaveValue('Standard: teilweise'))
    expect(field('Teile', 'Werkstatt')).toHaveFocus()
    // The focus alone opens no list.
    expect(screen.queryByRole('option')).not.toBeInTheDocument()
  })

  it.each([
    ['darf nicht lesen', { mayRead: false, withPrices: false }],
    ['darf lesen, ohne Preise', { mayRead: true, withPrices: false }],
  ])('stores «%s» as the API takes it', async (label, body) => {
    const backend = open({
      routes: [
        {
          method: 'PUT',
          match: /\/read-access\/auditor\/stock$/,
          handler: (req: FakeRequest) => cell('auditor', 'stock', { ...(req.body as object), isDefault: false }),
        },
      ],
    })
    await table()
    await userEvent.click((await options('Revisor (nur lesen)', 'Lager')).find((o) => o.textContent === label)!)
    await waitFor(() => expect(field('Revisor (nur lesen)', 'Lager')).toHaveValue(label))
    expect(backend.callsTo(/\/read-access\/auditor\/stock$/, 'PUT').map((call) => call.body)).toEqual([body])
  })

  it('says a refusal in the UI language and keeps the cell as it stands', async () => {
    open({
      routes: [
        {
          method: 'PUT',
          match: /\/read-access\/auditor\/stock$/,
          handler: () =>
            status(422, { error: { code: 'unprocessable_entity', message: 'English', details: { reason: 'read_without_prices_writer' } } }),
        },
      ],
    })
    await table()
    await userEvent.click((await options('Revisor (nur lesen)', 'Lager'))[1])
    expect(await screen.findByText(t('apiRefusal.reasons.read_without_prices_writer'))).toBeInTheDocument()
    expect(field('Revisor (nur lesen)', 'Lager')).toHaveValue('darf lesen, mit Preisen')
  })

  it('marks a module the Betrieb does not hold, and keeps its settings open', async () => {
    open({ entitlements: ['sales'] })
    const heading = within(await table()).getByRole('columnheader', { name: /^Werkstatt/ })
    expect(heading).toHaveTextContent('Modul nicht freigeschaltet')
    expect(screen.getAllByText('Modul nicht freigeschaltet')).toHaveLength(1)
    expect(screen.getByText(t('readAccess.moduleNotHeldNotice'))).toBeInTheDocument()
    expect(field('Aftersales', 'Werkstatt')).toBeInTheDocument()
  })

  it('shows the settings without a field to who may not change them', async () => {
    open({ writable: ALL_GATED_CAPABILITIES.filter((name) => name !== 'dealership_users') })
    const parts = await rowOf('Teile')
    expect(screen.getByText(t('readAccess.readOnly'))).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(within(parts).getByText('Standard: teilweise')).toBeInTheDocument()
    expect(within(parts).getByText(t('readAccess.partialHint'))).toBeInTheDocument()
  })

  it('says a failed load, and that Nexotec itself has none', async () => {
    const notFound = { method: 'GET', match: /\/read-access$/, handler: () => status(404, { error: { code: 'not_found', message: 'x' } }) }
    open({ routes: [notFound] })
    expect(await screen.findByText(t('readAccess.platformTenant'))).toBeInTheDocument()
    expect(screen.queryByText(t('readAccess.loadError'))).not.toBeInTheDocument()
    cleanup()
    open({ routes: [{ ...notFound, handler: () => status(500, { error: { code: 'internal_error', message: 'x' } }) }] })
    expect(await screen.findByText(t('readAccess.loadError'))).toBeInTheDocument()
  })
})
