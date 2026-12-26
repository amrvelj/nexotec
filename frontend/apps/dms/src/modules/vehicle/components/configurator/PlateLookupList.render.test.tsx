// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient } from '@tanstack/react-query'
import { DEFAULT_STALE_TIME_MS } from '../../../../api/queryClient'
import { useAuth } from '../../../../auth/AuthContext'
import i18n from '../../../../i18n'
import { installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import type { PlateLookupRead } from '../../../../api/types'
import { identification } from '../../test/configuratorFixtures'
import { ConfiguratorFindPhase } from './ConfiguratorFindPhase'
import { IdentificationPanel } from './IdentificationPanel'

// KAN-1169 (Anto, 24.12.2026) — under the field where a plate is typed stands the list of the
// Betrieb's own plate lookups: plate, car, date; newest first; a click looks the plate up as if it
// had been typed. It shows while the field is empty and gives way to the search; five lines first,
// the rest on demand; nothing without a lookup.

const line = (n: number): PlateLookupRead => ({
  plate: `ZH${1000 + n}`,
  brandName: 'Volkswagen',
  modelDescription: `Golf ${n}`,
  lookedUpAt: `2026-12-${String(28 - n).padStart(2, '0')}T10:00:00Z`,
})

/** The server's list, paged as it pages: `lines` newest first, the cursor a place in it. */
const paged = (lines: PlateLookupRead[]) => (req: FakeRequest) => {
  const from = Number(req.params.get('cursor') ?? 0)
  const to = from + Number(req.params.get('limit') ?? 50)
  return { items: lines.slice(from, to), nextCursor: to < lines.length ? String(to) : null }
}

const LIST = /^\/vehicle-identification\/plate-lookups$/
const LOOKUP = /^\/vehicle-identification$/

/** The app's own memory: an answer stays for minutes and is fresh for 30 seconds — the harness's
 * client forgets it with the list, which would hide a line that is no longer true. */
const rememberingClient = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: DEFAULT_STALE_TIME_MS } } })

function mount(
  list: FakeRoute['handler'],
  props: Partial<Parameters<typeof IdentificationPanel>[0]> = {},
  queryClient?: QueryClient,
) {
  const backend = installFakeBackend([
    { method: 'GET', match: LIST, handler: list },
    {
      method: 'GET',
      match: LOOKUP,
      handler: () => identification({ kind: 'kontrollschild', matchMethod: 'kontrollschild', notes: ['plate_cache_hit'] }),
    },
  ])
  renderWithProviders(<IdentificationPanel allowedModes={['build', 'record']} onStart={vi.fn()} onReuse={vi.fn()} {...props} />, { queryClient })
  return backend
}

const field = () => screen.getByLabelText(i18n.t('configurator.find.idLabel'), { exact: false })
const list = () => screen.queryByRole('list', { name: 'Zuletzt abgefragte Kontrollschilder' })
const lines = () => within(list()!).getAllByRole('button').map((b) => b.textContent)
const showAll = () => screen.queryByRole('button', { name: 'Alle anzeigen' })

describe('the Betrieb\'s own plate lookups under the identification field (KAN-1169)', () => {
  it('shows plate, car and date of each lookup, as the server orders them', async () => {
    const backend = mount(paged([line(1), { ...line(2), brandName: 'Alfa Romeo', modelDescription: 'Alfa Romeo Giulietta' }]))

    await waitFor(() => expect(list()).toBeInTheDocument())
    expect(lines()).toEqual(['ZH 1001 Volkswagen Golf 1 27.12.2026', 'ZH 1002 Alfa Romeo Giulietta 26.12.2026'])
    expect(showAll()).not.toBeInTheDocument()
    expect(backend.callsTo(LOOKUP)).toHaveLength(0)
  })

  it('shows the newest five, the rest on demand', async () => {
    const user = userEvent.setup()
    const everyLine = Array.from({ length: 130 }, (_, i) => ({ ...line(1), plate: `ZH${1001 + i}` }))
    const backend = mount(paged(everyLine))

    await waitFor(() => expect(list()).toBeInTheDocument())
    expect(lines()).toHaveLength(5)
    expect(backend.callsTo(LIST).map((c) => c.params.get('limit'))).toEqual(['5'])

    await user.click(showAll()!)
    await waitFor(() => expect(lines()).toHaveLength(130))
    expect(lines()[129]).toContain('ZH 1130')
    expect(showAll()).not.toBeInTheDocument()
  })

  it('says when the rest cannot be loaded, keeps the five, and asks again on the next click', async () => {
    const user = userEvent.setup()
    let failing = true
    const everyLine = [1, 2, 3, 4, 5, 6].map(line)
    mount((req) => (failing && req.params.get('limit') !== '5' ? status(500, null) : paged(everyLine)(req)))

    await waitFor(() => expect(list()).toBeInTheDocument())
    await user.click(showAll()!)
    expect(await screen.findByText('Die weiteren Abfragen konnten nicht geladen werden.')).toBeInTheDocument()
    expect(lines()).toHaveLength(5)

    failing = false
    await user.click(showAll()!)
    await waitFor(() => expect(lines()).toHaveLength(6))
    expect(screen.queryByText('Die weiteren Abfragen konnten nicht geladen werden.')).not.toBeInTheDocument()
  })

  it('a click looks the plate up as if it had been typed: once, the plate in the field, the list gone', async () => {
    const user = userEvent.setup()
    const onQueryChange = vi.fn()
    const backend = mount(paged([line(1), line(2)]), { onQueryChange })
    await waitFor(() => expect(list()).toBeInTheDocument())

    await user.click(within(list()!).getByRole('button', { name: /ZH 1002/ }))

    expect(await screen.findByTestId('identification-result')).toBeInTheDocument()
    expect(backend.callsTo(LOOKUP).map((c) => c.params.get('q'))).toEqual(['ZH 1002'])
    expect(field()).toHaveValue('ZH 1002')
    expect(field()).toHaveFocus()
    expect(onQueryChange).toHaveBeenLastCalledWith('ZH 1002')
    expect(list()).not.toBeInTheDocument()
    // Nothing but reads of our own API: the kept answer is the server's to give (its own test counts the requests).
    expect(backend.calls.filter((c) => c.method !== 'GET')).toHaveLength(0)
  })

  it('gives way to what is typed and stands there again once the field is empty, a plate just looked up first', async () => {
    const user = userEvent.setup()
    let kept = [line(2)]
    mount((req) => paged(kept)(req), {}, rememberingClient())
    await waitFor(() => expect(list()).toBeInTheDocument())

    await user.type(field(), 'ZH 1001')
    expect(list()).not.toBeInTheDocument()
    kept = [line(1), line(2)]
    await user.keyboard('{Enter}')
    expect(await screen.findByTestId('identification-result')).toBeInTheDocument()
    expect(list()).not.toBeInTheDocument()

    await user.clear(field())
    await waitFor(() => expect(lines()).toHaveLength(2))
    expect(lines()[0]).toContain('ZH 1001')
  })

  it('is not there without a lookup, nor when the list cannot be read: no heading, no empty box, no error', async () => {
    const empty = mount(paged([]))
    await waitFor(() => expect(empty.callsTo(LIST)).toHaveLength(1))
    expect(screen.queryByTestId('plate-lookups')).not.toBeInTheDocument()
    expect(screen.queryByText('Zuletzt abgefragte Kontrollschilder')).not.toBeInTheDocument()
  })

  it.each([403, 404, 500])('is not there when its read answers %i, and the field works on', async (code) => {
    const user = userEvent.setup()
    const refused = mount(() => status(code, { error: { code: 'x', message: 'x', details: null } }))
    await waitFor(() => expect(refused.callsTo(LIST)).toHaveLength(1))
    expect(screen.queryByTestId('plate-lookups')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    await user.type(field(), 'ZH 1001{Enter}')
    expect(await screen.findByTestId('identification-result')).toBeInTheDocument()
  })

  it('never shows one Betrieb\'s lines in another: they leave with the switch, before the new answer is in', async () => {
    const user = userEvent.setup()
    let active = { id: 'd-1', legalName: 'Garage Nord AG' }
    let answerSecond = () => {}
    const session = () => ({
      user: { id: 'u-1', accessRoles: ['sales'] }, activeDealership: active, memberships: [], entitlements: ['sales'],
      writableCapabilities: ['record_configurations'], readableModules: [],
    })
    installFakeBackend([
      { method: 'GET', match: /^\/auth\/me$/, handler: session },
      {
        method: 'POST',
        match: /^\/auth\/switch-dealership$/,
        handler: () => {
          active = { id: 'd-2', legalName: 'Garage Süd AG' }
          return session()
        },
      },
      {
        method: 'GET',
        match: LIST,
        handler: async (req) => {
          if (active.id === 'd-1') return paged([line(1)])(req)
          await new Promise<void>((resolve) => { answerSecond = resolve })
          return paged([line(2)])(req)
        },
      },
    ])
    function Switch() {
      const { switchDealership } = useAuth()
      return <button onClick={() => void switchDealership('d-2')}>switch</button>
    }
    renderWithProviders(
      <>
        <Switch />
        <IdentificationPanel allowedModes={['record']} onStart={vi.fn()} onReuse={vi.fn()} />
      </>,
      { queryClient: rememberingClient() },
    )
    await waitFor(() => expect(lines()).toEqual([expect.stringContaining('ZH 1001')]))

    await user.click(screen.getByRole('button', { name: 'switch' }))
    await waitFor(() => expect(list()).not.toBeInTheDocument())
    answerSecond()
    await waitFor(() => expect(lines()).toEqual([expect.stringContaining('ZH 1002')]))
  })
})

describe('the configurator\'s find step (KAN-1169)', () => {
  const noop = () => {}
  const findPhase = (identificationPrefill: string) => {
    const backend = installFakeBackend([
      { method: 'GET', match: LIST, handler: paged([line(1)]) },
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [], state: 'ok' }) },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }) },
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
      },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(
      <ConfiguratorFindPhase
        allowedModes={['record']} mode="record" setMode={noop} error={null} startFromIdentification={noop} onReuse={noop}
        setVinInput={noop} identificationPrefill={identificationPrefill} startManual={noop} startFromVariant={noop}
        onClose={noop} leaveTo={noop}
      />,
    )
    return backend
  }

  it('shows the list under its field', async () => {
    findPhase('')
    await waitFor(() => expect(lines()).toEqual(['ZH 1001 Volkswagen Golf 1 27.12.2026']))
  })

  it('shows none while the host\'s VIN stands in the field', async () => {
    const backend = findPhase('WVWZZZCDZLW654321')
    expect(await screen.findByDisplayValue('WVWZZZCDZLW654321')).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/\/catalogue\/brands$/).length).toBeGreaterThan(0))
    expect(list()).not.toBeInTheDocument()
    expect(backend.callsTo(LIST)).toHaveLength(0)
  })
})
