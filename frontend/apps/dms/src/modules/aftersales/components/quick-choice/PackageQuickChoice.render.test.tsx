// @vitest-environment jsdom
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order } from '../../test/serviceOrderFixtures'
import { PackageQuickChoice } from './PackageQuickChoice'

// KAN-1667, criteria 10–17 — the «Schnellwahl» on a workshop order: the row of chips on the order page and
// the large buttons of the guide (KAN-1361). The server here keeps the order: it makes and deletes groups
// under the order's version, as the real one does.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const ORDER_PATH = new RegExp(`^/service-orders/${ORDER_ID}$`)
const PACKAGE_JOBS = new RegExp(`^/service-orders/${ORDER_ID}/package-jobs$`)
const JOB = new RegExp(`^/service-orders/${ORDER_ID}/jobs/([^/]+)$`)

const labour = (quantity: string) => ({
  id: `pos-${quantity}`, sortIndex: 1, kind: 'labour', text: 'Arbeit', labourCategoryId: 'cat-1', labourCategoryLabel: 'Mechanik',
  time: { quantity, unit: 'hours', workUnitsPerHour: null }, checkNeeded: false,
})
const pkg = (id: string, name: string, quantity: string | null, nameTranslations = {}) => ({
  id, name, nameTranslations, isActive: true, positions: quantity ? [labour(quantity)] : [], version: 1, updatedAt: '2026-12-27T08:00:00Z',
})
// As the API lists them: by name.
const PACKAGES = [
  pkg('brakes', 'Bremsen vorne ersetzen', '1.50', { fr: 'Remplacer les freins avant' }),
  pkg('clutch', 'Kupplung ersetzen', '5.00'),
  pkg('climate', 'Klimaservice', '1.00', { fr: 'Service de climatisation' }),
  pkg('wheels-stored', 'Räder einlagern', null),
  pkg('wheels', 'Räderwechsel', '0.50', { fr: 'Changement de roues' }),
]
const MARKED = ['wheels', 'climate', 'brakes']

type Job = ServiceOrderRead['jobs'][number]
const group = (id: string, name: string, overrides: Partial<Job> = {}): Job => ({
  ...order().jobs[0], id, name, answerState: 'draft', answeredAt: null, answeredBy: null, answers: [], positions: [], ...overrides,
})

interface Options {
  jobs?: Job[]
  packages?: typeof PACKAGES
  marked?: string[]
  mayChangeCatalogue?: boolean
  current?: Partial<ServiceOrderRead>
  extra?: FakeRoute[]
}

function backend({ jobs = [], packages = PACKAGES, marked = MARKED, mayChangeCatalogue = true, current = {}, extra = [] }: Options) {
  let shown = order({ jobs, state: 'draft', ...current })
  let made = 0
  const next = (jobsNow: Job[]) => {
    shown = { ...shown, version: shown.version + 1, jobs: jobsNow }
    return shown
  }
  const stale = (headers: Headers) => headers.get('If-Match') !== String(shown.version)
  const refuse = () => status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: shown.version } } })
  const fake = installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Keller', email: 'sk@example.ch', phone: null,
          role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: mayChangeCatalogue ? ALL_GATED_CAPABILITIES : ALL_GATED_CAPABILITIES.filter((each) => each !== 'service_packages'),
      }),
    },
    {
      method: 'GET',
      match: /^\/dealerships\/dealership-1\/aftersales\/service-packages$/,
      handler: () => ({ items: packages, quickChoice: { packageIds: marked, version: 4, maximum: 12 } }),
    },
    { method: 'GET', match: ORDER_PATH, handler: () => shown },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    {
      method: 'POST',
      match: PACKAGE_JOBS,
      handler: ({ headers, body }) => {
        if (stale(headers)) return refuse()
        const added = packages.find((each) => each.id === (body as { servicePackageId: string }).servicePackageId)!
        made += 1
        return next([...shown.jobs, group(`made-${made}`, added.name)])
      },
    },
    {
      method: 'DELETE',
      match: JOB,
      handler: ({ headers, pathname }) => (stale(headers) ? refuse() : next(shown.jobs.filter((job) => job.id !== pathname.split('/').at(-1)))),
    },
  ])
  return {
    writes: () => fake.calls.filter((call) => call.method !== 'GET').map((call) => [call.method, call.pathname, call.body, call.headers.get('If-Match')]),
    calls: fake.calls,
    start: shown,
  }
}

/** The order page (criteria 10–15). */
async function openPage(options: Options = {}) {
  const server = backend(options)
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}` },
  )
  await screen.findByTestId('quick-choice')
  await waitFor(() => expect(server.calls.some((call) => call.pathname.endsWith('/service-packages'))).toBe(true))
  return server
}

/** The large buttons, as the guide will place them (criterion 16). */
function openLarge(options: Options = {}) {
  const server = backend(options)
  const onOwnWork = vi.fn()
  function Host() {
    const [current, setCurrent] = useState(server.start)
    return <PackageQuickChoice form="large" order={current} onOrder={setCurrent} onReload={() => {}} onOwnWork={onOwnWork} />
  }
  renderWithProviders(<Host />)
  return { ...server, onOwnWork }
}

const row = () => within(screen.getByTestId('quick-choice'))
const chip = (name: string) => row().findByRole('button', { name })
const line = () => screen.findByTestId('quick-choice-line')
const field = () => screen.getByRole('textbox', { name: t('quickChoice.find.label') })
const hits = () => screen.findAllByRole('option')
const groups = () => screen.queryAllByTestId(/^job-(made-\d+|job-\d+)$/).length

beforeEach(async () => {
  await i18n.changeLanguage('de')
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('the row «Schnellwahl» on the order page (KAN-1667)', () => {
  it('shows the marked packages in the list’s order, then «Paket suchen» and «Eigene Gruppe»', async () => {
    await openPage()
    await chip('Räderwechsel')
    expect(row().getAllByRole('button').map((button) => button.textContent)).toEqual([
      '+\u00a0Räderwechsel', '+\u00a0Klimaservice', '+\u00a0Bremsen vorne ersetzen', 'Paket suchen', 'Eigene Gruppe',
    ])
  })

  it('one click puts the package onto the order without a dialog; «Rückgängig» takes the group off again', async () => {
    const user = userEvent.setup()
    const server = await openPage()
    await user.click(await chip('Räderwechsel'))
    expect(await line()).toHaveTextContent('Räderwechsel steht als neue Gruppe unten auf dem Auftrag und wartet auf die Antwort.')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByTestId('job-made-1')).toHaveTextContent('Räderwechsel')
    expect(await chip('Räderwechsel')).toHaveAttribute('aria-pressed', 'true')
    expect(await chip('Räderwechsel')).toHaveTextContent('✓')
    const [post] = server.calls.filter((call) => call.method === 'POST')
    expect([post.pathname, post.body, post.headers.get('If-Match')]).toEqual([`/service-orders/${ORDER_ID}/package-jobs`, { servicePackageId: 'wheels' }, '3'])
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()

    const undo = within(await line()).getByRole('button', { name: 'Rückgängig' })
    await waitFor(() => expect(undo).toBeEnabled())
    await user.click(undo)
    await waitFor(() => expect(screen.queryByTestId('quick-choice-line')).toBeNull())
    expect(server.writes().at(-1)).toEqual(['DELETE', `/service-orders/${ORDER_ID}/jobs/made-1`, undefined, '4'])
    expect(screen.queryByTestId('job-made-1')).toBeNull()
    expect(await chip('Räderwechsel')).toHaveAttribute('aria-pressed', 'false')
  })

  it('the line stays until the next click on a chip, which speaks of its own package', async () => {
    const user = userEvent.setup()
    await openPage()
    await user.click(await chip('Räderwechsel'))
    await line()
    await waitFor(async () => expect(await chip('Klimaservice')).toBeEnabled())
    await user.click(await chip('Klimaservice'))
    await waitFor(async () => expect(await line()).toHaveTextContent('Klimaservice steht als neue Gruppe'))
    expect(groups()).toBe(2)
  })

  it('a package already on the order is ticked; a click adds nothing and says so', async () => {
    const user = userEvent.setup()
    const server = await openPage({ jobs: [group('job-1', 'Räderwechsel', { answerState: 'accepted' })] })
    const ticked = await chip('Räderwechsel')
    expect(ticked).toHaveTextContent('✓')
    await user.click(ticked)
    expect(await line()).toHaveTextContent('Räderwechsel ist schon auf dem Auftrag.')
    expect(within(await line()).queryByRole('button')).toBeNull()
    expect(server.writes()).toEqual([])
  })

  it('a declined group, or one whose name only resembles the package’s, is not the package', async () => {
    await openPage({ jobs: [group('job-1', 'Räderwechsel', { answerState: 'declined' }), group('job-2', 'Klimaservice vorne')] })
    expect(await chip('Räderwechsel')).toHaveAttribute('aria-pressed', 'false')
    expect(await chip('Klimaservice')).toHaveAttribute('aria-pressed', 'false')
  })

  it('a refused write shows the server’s sentence and adds no group', async () => {
    const user = userEvent.setup()
    await openPage({
      extra: [
        {
          method: 'POST',
          match: PACKAGE_JOBS,
          handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_package_labour_rate_missing' } } }),
        },
      ],
    })
    await user.click(await chip('Räderwechsel'))
    expect(await screen.findByRole('alert')).toHaveTextContent(t('apiRefusal.reasons.service_package_labour_rate_missing'))
    expect(groups()).toBe(0)
    expect(screen.queryByTestId('quick-choice-line')).toBeNull()
  })

  it('«Eigene Gruppe» opens the dialog «Gruppe hinzufügen»', async () => {
    const user = userEvent.setup()
    await openPage()
    await user.click(row().getByRole('button', { name: 'Eigene Gruppe' }))
    expect(await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.jobs.dialog.name')) })).toBeInTheDocument()
  })

  it('an order that takes no new group has no «Schnellwahl»', async () => {
    backend({ current: { state: 'cancelled' } })
    renderWithProviders(
      <Routes>
        <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      </Routes>,
      { route: `/aftersales/orders/${ORDER_ID}` },
    )
    expect(await screen.findByTestId('jobs-add')).toBeDisabled()
    expect(screen.queryByTestId('quick-choice')).toBeNull()
  })
})

describe('«Paket suchen» (KAN-1667, criterion 13)', () => {
  const openSearch = async (options: Options = {}) => {
    const user = userEvent.setup()
    const server = await openPage(options)
    await chip('Paket suchen')
    await user.click(row().getByRole('button', { name: 'Paket suchen' }))
    expect(field()).toHaveFocus()
    expect(field()).toHaveAttribute('placeholder', 'Anderes Paket suchen, z. B. Bremsen, Zahnriemen, Kupplung')
    return { user, server }
  }

  it('finds every typed word, without case and accents, the marked ones first, and asks the server nothing', async () => {
    const { user, server } = await openSearch({ jobs: [group('job-1', 'Räder einlagern')] })
    const before = server.calls.length
    await user.type(field(), 'RADER')
    expect((await hits()).map((hit) => hit.textContent)).toEqual([
      'Räderwechsel0.5 h · in der Schnellwahl+ Auf den Auftrag',
      'Räder einlagern–schon auf dem Auftrag',
    ])
    expect(screen.getByText('Die Eingabetaste setzt den obersten Treffer auf den Auftrag.')).toBeInTheDocument()
    await user.clear(field())
    await user.type(field(), 'ersetzen brems')
    expect((await hits()).map((hit) => hit.textContent)).toEqual(['Bremsen vorne ersetzen1.5 h · in der Schnellwahl+ Auf den Auftrag'])
    expect(server.calls).toHaveLength(before)
  })

  it('the Enter key puts the top hit onto the order; the field is free for the next one', async () => {
    const { user, server } = await openSearch()
    await user.type(field(), 'kupp')
    await hits()
    await user.keyboard('{Enter}')
    expect(await line()).toHaveTextContent('Kupplung ersetzen steht als neue Gruppe')
    expect(server.writes()).toEqual([['POST', `/service-orders/${ORDER_ID}/package-jobs`, { servicePackageId: 'clutch' }, '3']])
    expect(field()).toHaveValue('')
  })

  it('a click takes any hit; one already on the order adds nothing', async () => {
    const { user, server } = await openSearch({ jobs: [group('job-1', 'Räder einlagern')] })
    await user.type(field(), 'räder')
    await user.click((await hits())[1])
    expect(await line()).toHaveTextContent('Räder einlagern ist schon auf dem Auftrag.')
    expect(server.writes()).toEqual([])
  })

  it('while a change of the order is on its way a hit shows that it waits; then the Enter key takes it', async () => {
    let answer = () => {}
    const { user, server } = await openSearch({
      extra: [{ method: 'POST', match: PACKAGE_JOBS, handler: () => new Promise((resolve) => (answer = () => resolve(status(500, { error: { code: 'x', message: 'x' } })))) }],
    })
    await user.type(field(), 'kupp')
    await user.click((await hits())[0])
    await waitFor(async () => expect((await hits())[0]).toHaveAttribute('data-combobox-disabled'))
    await user.click((await hits())[0])
    await user.keyboard('{Enter}')
    expect(server.writes()).toHaveLength(1)
    answer()
    await waitFor(async () => expect((await hits())[0]).not.toHaveAttribute('data-combobox-disabled'))
    await user.click(field())
    await user.keyboard('{Enter}')
    await waitFor(() => expect(server.writes()).toHaveLength(2))
  })

  it('says when nothing is found', async () => {
    const { user, server } = await openSearch()
    await user.type(field(), 'zahnriemen')
    expect(await screen.findByText('Kein Paket gefunden.')).toBeInTheDocument()
    expect(screen.queryByText(t('quickChoice.find.enter'))).toBeNull()
    await user.keyboard('{Enter}')
    expect(server.writes()).toEqual([])
  })

  it('finds a package by its name in the user’s language and as typed', async () => {
    await i18n.changeLanguage('fr')
    const { user } = await (async () => {
      const typing = userEvent.setup()
      await openPage()
      await typing.click(row().getByRole('button', { name: t('quickChoice.search') }))
      return { user: typing }
    })()
    await user.type(field(), 'roues')
    expect((await hits())[0]).toHaveTextContent('Changement de roues')
    await user.clear(field())
    await user.type(field(), 'raderwechsel')
    expect((await hits())[0]).toHaveTextContent('Changement de roues')
  })
})

describe('nothing to choose from (KAN-1667, criterion 14)', () => {
  it('nothing marked: the sentence, the link for who may change the catalogue, and the search still works', async () => {
    const user = userEvent.setup()
    await openPage({ marked: [] })
    expect(await row().findByText(t('quickChoice.noneMarked'))).toBeInTheDocument()
    expect(row().getByRole('link', { name: 'Servicekatalog öffnen' })).toHaveAttribute('href', '/administration/workshop/service-catalogue')
    await user.click(row().getByRole('button', { name: 'Paket suchen' }))
    await user.type(field(), 'klima')
    expect(await hits()).toHaveLength(1)
  })

  it('who may not change the catalogue gets no link to it', async () => {
    await openPage({ marked: [], mayChangeCatalogue: false })
    expect(await row().findByText(t('quickChoice.noneMarked'))).toBeInTheDocument()
    expect(row().queryByRole('link')).toBeNull()
  })

  it('no active package at all', async () => {
    await openPage({ packages: [], marked: [] })
    expect(await row().findByText('Der Servicekatalog enthält noch kein Paket.')).toBeInTheDocument()
    expect(row().getByRole('button', { name: 'Eigene Gruppe' })).toBeEnabled()
  })
})

describe('the large buttons (KAN-1667, criterion 16)', () => {
  it('each with its time; one click puts the package onto the order, and the button says so', async () => {
    const user = userEvent.setup()
    const { writes, onOwnWork } = openLarge()
    const buttons = within(await screen.findByRole('group', { name: 'Schnellwahl' }))
    expect(buttons.getAllByRole('button').map((button) => button.textContent)).toEqual(['Räderwechsel0.5 h', 'Klimaservice1 h', 'Bremsen vorne ersetzen1.5 h'])
    await user.click(buttons.getByRole('button', { name: /^Klimaservice/ }))
    expect(await line()).toHaveTextContent(/^Klimaservice ist auf dem Auftrag\.Rückgängig$/)
    expect(buttons.getByRole('button', { name: /^Klimaservice/ })).toHaveTextContent('✓Klimaserviceauf dem Auftrag')
    expect(writes()).toHaveLength(1)
    // The search is open from the start, «Eigene Arbeit erfassen» beside it.
    await user.type(field(), 'kupplung')
    expect((await hits())[0]).toHaveTextContent('Kupplung ersetzen5 h+ Auf den Auftrag')
    await user.click(screen.getByRole('button', { name: 'Eigene Arbeit erfassen' }))
    expect(onOwnWork).toHaveBeenCalledOnce()
  })

  it('«Rückgängig» takes the group off again', async () => {
    const user = userEvent.setup()
    const { writes } = openLarge()
    await user.click(await screen.findByRole('button', { name: /^Räderwechsel/ }))
    await user.click(within(await line()).getByRole('button', { name: 'Rückgängig' }))
    await waitFor(() => expect(screen.queryByTestId('quick-choice-line')).toBeNull())
    expect(writes().map(([method]) => method)).toEqual(['POST', 'DELETE'])
    expect(screen.getByRole('button', { name: /^Räderwechsel/ })).toHaveTextContent('0.5 h')
  })

  // A width along the row of chips would be a height in the stack of the large form.
  it('nothing marked: the sentence takes a width in the row, and only its own height above the search', async () => {
    openLarge({ marked: [] })
    expect((await screen.findByTestId('quick-choice-empty')).style.flexBasis).toBe('')
    cleanup()
    await openPage({ marked: [] })
    expect((await screen.findByTestId('quick-choice-empty')).style.flexBasis).toBe('320px')
  })
})
