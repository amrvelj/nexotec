// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import {
  ALL_ENTITLEMENTS,
  ALL_GATED_CAPABILITIES,
  installFakeBackend,
  status,
  type FakeRequest,
  type FakeRoute,
} from '../../../test/fakeBackend'
import { ServicePackagesPage } from './ServicePackagesPage'

// KAN-1667, criterion 5 — the box «Schnellwahl im Werkstattauftrag» and the column «Schnellwahl» of the
// Servicekatalog. The server here keeps the list and its version and refuses an old one, as the real one does.

const PACKAGES = '/dealerships/dealership-1/aftersales/service-packages'
const QUICK_CHOICE = new RegExp(`^${PACKAGES}/quick-choice$`)
const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const words = (key: string, options?: Record<string, unknown>) => t(`serviceCatalogue.quickChoice.${key}`, options)

const pkg = (id: string, name: string, isActive = true) => ({
  id, name, nameTranslations: {}, isActive, positions: [], version: 1, updatedAt: '2026-12-27T08:00:00Z',
})
const NAMES = ['Batterie ersetzen', 'Diagnose', 'Klimaservice', 'Räderwechsel', 'Ölwechsel']
const CATALOGUE = NAMES.map((name, index) => pkg(`pkg-${index}`, name, name !== 'Batterie ersetzen'))
const id = (name: string) => CATALOGUE.find((each) => each.name === name)!.id

interface Options {
  marked?: string[]
  packages?: typeof CATALOGUE
  canWrite?: boolean
  extra?: FakeRoute[]
  slow?: (request: FakeRequest) => boolean
  /** A reading of the catalogue that answers late, with the list as it was when it was asked. */
  slowRead?: () => boolean
  /** A save that lands and whose answer is late. */
  slowAnswer?: () => boolean
}

function open({ marked = ['Räderwechsel', 'Ölwechsel', 'Diagnose'], packages = CATALOGUE, canWrite = true, extra = [], slow = () => false, slowRead = () => false, slowAnswer = () => false }: Options = {}) {
  let list = { packageIds: marked.map((name) => packages.find((each) => each.name === name)!.id), version: 1, maximum: 12 }
  let shown = packages
  const waiting: (() => void)[] = []
  const reading: (() => void)[] = []
  const backend = installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch' },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: canWrite ? ALL_GATED_CAPABILITIES : ALL_GATED_CAPABILITIES.filter((each) => each !== 'service_packages'),
      }),
    },
    {
      method: 'GET',
      match: new RegExp(`^${PACKAGES}$`),
      handler: async () => {
        const answer = { items: shown, quickChoice: list }
        if (slowRead()) await new Promise<void>((resolve) => reading.push(resolve))
        return answer
      },
    },
    { method: 'GET', match: /\/labour-rate-categories$/, handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: /\/setting-areas\/labour_rates$/,
      handler: () => ({ area: 'labour_rates', showsLocations: false, locations: [], settings: [] }),
    },
    {
      method: 'PUT',
      match: QUICK_CHOICE,
      handler: async (request) => {
        if (slow(request)) await new Promise<void>((resolve) => waiting.push(resolve))
        if (request.headers.get('If-Match') !== String(list.version)) {
          return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: list.version } } })
        }
        list = { ...list, packageIds: (request.body as { packageIds: string[] }).packageIds, version: list.version + 1 }
        const answer = list
        if (slowAnswer()) await new Promise<void>((resolve) => waiting.push(resolve))
        return answer
      },
    },
    {
      method: 'PUT',
      match: new RegExp(`^${PACKAGES}/pkg-\\d+$`),
      handler: ({ pathname, body }) => {
        const changed = pathname.split('/').at(-1)!
        const { isActive } = body as { isActive: boolean }
        shown = shown.map((each) => (each.id === changed ? { ...each, isActive } : each))
        // As the server does: a package set inactive leaves the list, whose version moves.
        if (!isActive && list.packageIds.includes(changed)) {
          list = { ...list, packageIds: list.packageIds.filter((each) => each !== changed), version: list.version + 1 }
        }
        return shown.find((each) => each.id === changed)
      },
    },
  ])
  const { queryClient } = renderWithProviders(<ServicePackagesPage />, { route: '/administration/workshop/service-catalogue' })
  return {
    queryClient,
    waiting,
    reading,
    reads: () => backend.callsTo(new RegExp(`^${PACKAGES}$`), 'GET').length,
    go: () => waiting.splice(0).forEach((answer) => answer()),
    changeElsewhere: (names: string[]) => {
      list = { ...list, packageIds: names.map(id), version: list.version + 1 }
    },
    sent: () => backend.callsTo(QUICK_CHOICE, 'PUT').map((call) => [(call.body as { packageIds: string[] }).packageIds, call.headers.get('If-Match')]),
  }
}

afterEach(() => {
  cleanup()
})

const box = async () => within(await screen.findByRole('region', { name: words('title') }))
const order = async () =>
  within((await box()).getByRole('list', { name: words('order') }))
    .getAllByRole('listitem')
    .map((item) => item.textContent)
const row = (name: string) => within(screen.getByRole('row', { name: (rowName) => rowName.startsWith(name) }))
const press = (key: string, name: string) => userEvent.click(screen.getAllByRole('button', { name: words(key, { name }) })[0])

describe('the «Schnellwahl» in the Servicekatalog (KAN-1667)', () => {
  it('shows the list in its order with the count, and the place of each package in the table', async () => {
    open()
    expect(await order()).toEqual(['1Räderwechsel', '2Ölwechsel', '3Diagnose'])
    expect((await box()).getByText('3 von höchstens 12')).toBeInTheDocument()
    expect((await box()).getByText(words('body'))).toBeInTheDocument()
    // The column stands between «Status» and «Aktionen».
    expect(screen.getAllByRole('columnheader').map((header) => header.textContent || header.getAttribute('aria-label')).slice(-3)).toEqual([
      'Status', 'Schnellwahl', t('serviceCatalogue.columns.actions'),
    ])
    const third = row('Diagnose').getByRole('button', { name: 'Diagnose aus der Schnellwahl nehmen' })
    expect(third).toHaveTextContent('Platz 3')
    expect(third).toHaveAttribute('aria-pressed', 'true')
    expect(row('Klimaservice').getByRole('button', { name: 'Klimaservice in die Schnellwahl aufnehmen' })).toHaveAttribute('aria-pressed', 'false')
    // An inactive package has no pill.
    expect(row('Batterie ersetzen').getByText('inaktiv')).toBeInTheDocument()
    expect(row('Batterie ersetzen').queryByRole('button', { name: (name) => name.includes('Schnellwahl') })).toBeNull()
  })

  it('saves every click at once, whole and under the version of the list', async () => {
    const server = open()
    await order()
    await press('takeIn', 'Klimaservice')
    expect(await order()).toEqual(['1Räderwechsel', '2Ölwechsel', '3Diagnose', '4Klimaservice'])
    await waitFor(() => expect(server.sent()).toHaveLength(1))
    await press('forward', 'Ölwechsel')
    expect(await order()).toEqual(['1Ölwechsel', '2Räderwechsel', '3Diagnose', '4Klimaservice'])
    await waitFor(() => expect(server.sent()).toHaveLength(2))
    await press('back', 'Diagnose')
    await waitFor(() => expect(server.sent()).toHaveLength(3))
    await press('takeOut', 'Räderwechsel')
    expect(await order()).toEqual(['1Ölwechsel', '2Klimaservice', '3Diagnose'])
    const ids = (...names: string[]) => names.map(id)
    await waitFor(() =>
      expect(server.sent()).toEqual([
        [ids('Räderwechsel', 'Ölwechsel', 'Diagnose', 'Klimaservice'), '1'],
        [ids('Ölwechsel', 'Räderwechsel', 'Diagnose', 'Klimaservice'), '2'],
        [ids('Ölwechsel', 'Räderwechsel', 'Klimaservice', 'Diagnose'), '3'],
        [ids('Ölwechsel', 'Klimaservice', 'Diagnose'), '4'],
      ]),
    )
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('the first has no way forward and the last none back; the focus goes with a moved package', async () => {
    open()
    await order()
    expect(screen.getByRole('button', { name: 'Räderwechsel nach vorne' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Diagnose nach hinten' })).toBeDisabled()
    await press('forward', 'Diagnose')
    expect(screen.getByRole('button', { name: 'Diagnose nach vorne' })).toHaveFocus()
    await press('forward', 'Diagnose')
    // At the front that arrow leads nowhere: the other one has the focus.
    expect(screen.getByRole('button', { name: 'Diagnose nach hinten' })).toHaveFocus()
  })

  it('a click made while the one before is being saved goes out after it, under the version it left', async () => {
    let first = true
    const server = open({ slow: () => first })
    await order()
    await press('takeIn', 'Klimaservice')
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    await press('takeOut', 'Räderwechsel')
    expect(await order()).toEqual(['1Ölwechsel', '2Diagnose', '3Klimaservice'])
    first = false
    server.go()
    await waitFor(() => expect(server.sent()).toHaveLength(2))
    expect(server.sent()[1]).toEqual([[id('Ölwechsel'), id('Diagnose'), id('Klimaservice')], '2'])
    expect(await order()).toEqual(['1Ölwechsel', '2Diagnose', '3Klimaservice'])
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('a reading that left before a save and lands after it brings nothing back: neither the list nor, with the next click, the change', async () => {
    let late = false
    const server = open({ slowRead: () => late })
    await order()
    await press('takeIn', 'Klimaservice')
    await waitFor(() => expect(server.sent()).toHaveLength(1))
    late = true
    // As when the browser tab gets the focus back: the catalogue, stale since the write, is asked for again.
    act(() => void server.queryClient.refetchQueries())
    await waitFor(() => expect(server.reading).toHaveLength(1))
    // Asked with Klimaservice on the list; the next click takes Räderwechsel off it before the answer is here.
    await press('takeOut', 'Räderwechsel')
    await waitFor(() => expect(server.sent()).toHaveLength(2))
    late = false
    await act(async () => server.reading.splice(0).forEach((answer) => answer()))
    expect(await order()).toEqual(['1Ölwechsel', '2Diagnose', '3Klimaservice'])

    await press('takeOut', 'Diagnose')
    await waitFor(() => expect(server.sent()[2]).toEqual([[id('Ölwechsel'), id('Klimaservice')], '3']))
    expect(await order()).toEqual(['1Ölwechsel', '2Klimaservice'])
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('somebody else’s newer list read while a save is on its way does not lend its version to the clicks before it', async () => {
    let first = true
    const server = open({ slowAnswer: () => first })
    await order()
    await press('takeIn', 'Klimaservice')
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    await press('takeOut', 'Räderwechsel')
    // Saved, not answered yet; somebody else changes the list, and a reading brings theirs.
    server.changeElsewhere(['Diagnose'])
    const reads = server.reads()
    await act(() => server.queryClient.refetchQueries())
    expect(server.reads()).toBeGreaterThan(reads)
    first = false
    server.go()
    expect(await screen.findByRole('alert')).toHaveTextContent(words('changedMeanwhile'))
    expect(server.sent().map(([, version]) => version)).toEqual(['1', '2'])
    await waitFor(async () => expect(await order()).toEqual(['1Diagnose']))
  })

  it('a refused write puts the screen back and shows the server’s sentence', async () => {
    open({
      extra: [
        {
          method: 'PUT',
          match: QUICK_CHOICE,
          handler: () => status(422, { error: { code: 'validation_error', message: 'x', details: { reason: 'service_quick_choice_package_inactive' } } }),
        },
      ],
    })
    await order()
    await press('takeIn', 'Klimaservice')
    expect(await screen.findByRole('alert')).toHaveTextContent(t('apiRefusal.reasons.service_quick_choice_package_inactive'))
    expect(await order()).toEqual(['1Räderwechsel', '2Ölwechsel', '3Diagnose'])
    await waitFor(() => expect(screen.getByRole('button', { name: 'Klimaservice in die Schnellwahl aufnehmen' })).toBeEnabled())
  })

  it('a list changed by somebody else meanwhile is loaded again, and the page says so', async () => {
    const server = open()
    await order()
    server.changeElsewhere(['Diagnose'])
    await press('takeIn', 'Klimaservice')
    expect(await screen.findByRole('alert')).toHaveTextContent(words('changedMeanwhile'))
    await waitFor(async () => expect(await order()).toEqual(['1Diagnose']))
    // The next click is made on the list as it is now.
    await waitFor(() => expect(screen.getByRole('button', { name: 'Klimaservice in die Schnellwahl aufnehmen' })).toBeEnabled())
    await press('takeIn', 'Klimaservice')
    await waitFor(() => expect(server.sent().at(-1)).toEqual([[id('Diagnose'), id('Klimaservice')], '2']))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('a package set inactive leaves the list, and the next click carries the version that left', async () => {
    const server = open()
    await order()
    await userEvent.click(screen.getByRole('button', { name: t('serviceCatalogue.deactivateNamed', { name: 'Ölwechsel' }) }))
    await waitFor(async () => expect(await order()).toEqual(['1Räderwechsel', '2Diagnose']))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Klimaservice in die Schnellwahl aufnehmen' })).toBeEnabled())
    await press('takeIn', 'Klimaservice')
    await waitFor(() => expect(server.sent()).toEqual([[[id('Räderwechsel'), id('Diagnose'), id('Klimaservice')], '2']]))
  })

  it('a full list: the packages outside it read «voll (12)» and have no pill', async () => {
    const many = Array.from({ length: 13 }, (_, index) => pkg(`pkg-${index}`, `Paket ${String(index + 1).padStart(2, '0')}`))
    open({ packages: many, marked: many.slice(0, 12).map((each) => each.name) })
    expect(await order()).toHaveLength(12)
    expect((await box()).getByText('12 von höchstens 12')).toBeInTheDocument()
    expect(row('Paket 13').getByText('voll (12)')).toBeInTheDocument()
    expect(row('Paket 13').queryByRole('button', { name: (name) => name.includes('Schnellwahl') })).toBeNull()
    expect(row('Paket 12').getByRole('button', { name: 'Paket 12 aus der Schnellwahl nehmen' })).toHaveTextContent('Platz 12')
  })

  it('an empty list says how to fill it', async () => {
    open({ marked: [] })
    expect((await box()).getByText('Noch kein Paket in der Schnellwahl. Ein Klick auf den Stern in der Liste setzt eines hierher.')).toBeInTheDocument()
    expect((await box()).getByText('0 von höchstens 12')).toBeInTheDocument()
  })

  it('who may only read sees box and column without an arrow, a cross or a pill', async () => {
    open({ canWrite: false })
    expect(await order()).toEqual(['1Räderwechsel', '2Ölwechsel', '3Diagnose'])
    expect(screen.getByText(t('serviceCatalogue.readOnly'))).toBeInTheDocument()
    expect(row('Diagnose').getByText('Platz 3')).toBeInTheDocument()
    expect(row('Batterie ersetzen').getByText('inaktiv')).toBeInTheDocument()
    expect(screen.queryAllByRole('button')).toEqual([])
  })

  it('who may only read an empty list is not told to click a star', async () => {
    open({ canWrite: false, marked: [] })
    expect((await box()).getByText('Noch kein Paket in der Schnellwahl.')).toBeInTheDocument()
  })
})
