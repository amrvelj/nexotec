// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import type { DeductionPresetRead } from '../../../api/types'
import { ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRequest } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ValuationSettingsPage } from './ValuationSettingsPage'

// KAN-1435 (UIR-32; FR-V-19, FR-A-67): Verwaltung › Verkauf › Bewertungen, the Betrieb's own list «Abzüge».

const SCRATCH = 'Kratzer, Lackschaden'
const DENT = 'Delle'
const TYRES = 'Reifen abgefahren'
const row = (id: string, label: string, amount: string | null, sortIndex: number): DeductionPresetRead => ({
  id, label, amount, sortIndex, version: sortIndex + 1,
})
const THREE = [row('p1', SCRATCH, '600.00', 0), row('p2', DENT, null, 1), row('p3', TYRES, '450.00', 2)]

const refused = (code: number, reason: string, details: Record<string, unknown> = {}) =>
  status(code, { error: { code: 'conflict', message: 'english', details: { reason, ...details } } })

/** A list the server keeps: a write changes it unless `answer` refuses. */
function show(rows: DeductionPresetRead[], answer?: (req: FakeRequest) => unknown, capabilities = ALL_GATED_CAPABILITIES) {
  let list = [...rows]
  const write = (change: (req: FakeRequest) => unknown) => (req: FakeRequest) => answer?.(req) ?? change(req)
  const idOf = (req: FakeRequest) => req.pathname.split('/').at(-1)!
  const renumber = () => (list = list.map((item, index) => ({ ...item, sortIndex: index })))
  const backend = installFakeBackend([
    {
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Test', lastName: 'User', email: 'test@example.ch', accessRoles: [], isDealerManager: true },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements: ['sales'],
        writableCapabilities: capabilities,
      }),
    },
    { method: 'GET', match: /\/valuations\/deduction-presets$/, handler: () => ({ items: list }) },
    {
      method: 'POST',
      match: /\/valuations\/deduction-presets$/,
      handler: write((req) => {
        const body = req.body as { label: string; amount: string | null }
        const added = { id: `n${list.length}`, version: 1, sortIndex: list.length, ...body }
        list = [...list, added]
        return status(201, added)
      }),
    },
    {
      method: 'PATCH',
      match: /\/valuations\/deduction-presets\/[^/]+$/,
      handler: write((req) => {
        const { sortIndex, ...rest } = req.body as Partial<DeductionPresetRead>
        const at = list.findIndex((item) => item.id === idOf(req))
        const [changed] = list.splice(at, 1)
        list.splice(sortIndex ?? at, 0, { ...changed!, ...rest, version: changed!.version + 1 })
        return renumber().find((item) => item.id === changed!.id)
      }),
    },
    {
      method: 'DELETE',
      match: /\/valuations\/deduction-presets\/[^/]+$/,
      handler: write((req) => {
        list = list.filter((item) => item.id !== idOf(req))
        renumber()
        return status(204)
      }),
    },
  ])
  renderWithProviders(<ValuationSettingsPage />, { route: '/administration/sales/valuations' })
  return { backend, writes: (method: string) => backend.callsTo(/\/deduction-presets(\/[^/]+)?$/, method) }
}

const button = (name: string) => screen.getByRole('button', { name })
const labels = () => screen.getAllByRole('row').slice(1).map((line) => within(line).getAllByRole('cell')[0]!.textContent)
const field = (dialog: HTMLElement, name: RegExp) => within(dialog).getByRole('textbox', { name })
const LABEL = /^Bezeichnung/
const AMOUNT = /^Betrag \(freiwillig\)/

beforeEach(() => i18n.changeLanguage('de'))
afterEach(cleanup)

describe('Verwaltung › Bewertungen › Abzüge (KAN-1435)', () => {
  it('an empty list says what it is for and offers the first row', async () => {
    show([])

    expect(await screen.findByText(/^Noch keine Abzüge\. Legen Sie die Abzüge an/)).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()
    expect(button('Abzug hinzufügen')).toBeInTheDocument()
  })

  it('three rows show name, amount and the arrows that lead somewhere', async () => {
    show(THREE)

    const lines = (await screen.findAllByRole('row')).slice(1)
    expect(lines.map((line) => within(line).getAllByRole('cell').slice(0, 2).map((cell) => cell.textContent))).toEqual([
      [SCRATCH, 'CHF 600.00'],
      [DENT, 'ohne Betrag'],
      [TYRES, 'CHF 450.00'],
    ])
    expect(screen.queryByRole('button', { name: `${SCRATCH} nach oben` })).toBeNull()
    expect(screen.queryByRole('button', { name: `${TYRES} nach unten` })).toBeNull()
    for (const name of [`${SCRATCH} nach unten`, `${DENT} nach oben`, `${DENT} nach unten`, `${TYRES} nach oben`]) {
      expect(button(name)).toBeInTheDocument()
    }
  })

  it('a reader without the write right sees the list, the line that says why, and no button', async () => {
    show(THREE, undefined, ALL_GATED_CAPABILITIES.filter((c) => c !== 'valuation_deduction_presets'))

    expect(await screen.findByText(SCRATCH)).toBeInTheDocument()
    expect(screen.getByText('Nur ein Betriebs-Admin ändert diese Liste. Sie sehen sie.')).toBeInTheDocument()
    expect(screen.queryAllByRole('button')).toEqual([])
  })

  it('adds one row after the other without closing, until «Fertig»', async () => {
    const user = userEvent.setup()
    const { writes } = show([])
    await user.click(await screen.findByRole('button', { name: 'Abzug hinzufügen' }))
    const dialog = await screen.findByRole('dialog')

    await user.type(field(dialog, LABEL), SCRATCH)
    await user.type(field(dialog, AMOUNT), '600')
    await user.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(field(dialog, LABEL)).toHaveValue(''))
    expect(field(dialog, LABEL)).toHaveFocus()
    expect(field(dialog, AMOUNT)).toHaveValue('')
    // Enter alone saves too, but user-event looks for the submit button inside the form only.
    await user.keyboard(`${DENT}{Control>}{Enter}{/Control}`)
    await waitFor(() => expect(writes('POST')).toHaveLength(2))
    await user.click(await within(dialog).findByRole('button', { name: 'Fertig' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(labels()).toEqual([SCRATCH, DENT])
    expect(writes('POST').map((call) => call.body)).toEqual([
      { label: SCRATCH, amount: '600.00' },
      { label: DENT, amount: null },
    ])
    const keys = writes('POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(keys[0]).toBeTruthy()
    expect(keys[0]).not.toBe(keys[1])
  })

  it('an edit sends only what changed, under the row’s version, and closes', async () => {
    const user = userEvent.setup()
    const { writes } = show(THREE)
    await user.click(await screen.findByRole('button', { name: `Bearbeiten: ${TYRES}` }))
    const dialog = await screen.findByRole('dialog')
    expect(field(dialog, LABEL)).toHaveValue(TYRES)

    await user.clear(field(dialog, AMOUNT))
    await user.click(within(dialog).getByRole('button', { name: 'Speichern' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const [patch] = writes('PATCH')
    expect(patch!.pathname).toBe('/dealerships/d-1/valuations/deduction-presets/p3')
    expect(patch!.body).toEqual({ amount: null })
    expect(patch!.headers.get('If-Match')).toBe('3')
  })

  it('says a missing name and an amount of zero at their fields and sends nothing', async () => {
    const user = userEvent.setup()
    const { writes } = show([])
    await user.click(await screen.findByRole('button', { name: 'Abzug hinzufügen' }))
    const dialog = await screen.findByRole('dialog')

    await user.type(field(dialog, AMOUNT), '0')
    await user.click(within(dialog).getByRole('button', { name: 'Speichern' }))

    expect(field(dialog, LABEL)).toHaveAccessibleDescription('Geben Sie eine Bezeichnung ein.')
    expect(field(dialog, AMOUNT)).toHaveAccessibleDescription('Der Betrag muss grösser als null sein.')
    expect(writes('POST')).toEqual([])
  })

  it.each([
    ['valuation_deduction_preset_label_taken', 'Diesen Abzug gibt es schon.'],
    ['valuation_deduction_preset_limit', 'Höchstens 50 Abzüge.'],
  ])('says «%s» at «Bezeichnung»', async (reason, text) => {
    const user = userEvent.setup()
    show(THREE, (req) => (req.method === 'POST' ? refused(409, reason) : undefined))
    await user.click(await screen.findByRole('button', { name: 'Abzug hinzufügen' }))
    const dialog = await screen.findByRole('dialog')

    await user.type(field(dialog, LABEL), DENT)
    await user.click(within(dialog).getByRole('button', { name: 'Speichern' }))

    await waitFor(() => expect(field(dialog, LABEL)).toHaveAccessibleDescription(text))
    expect(within(dialog).queryByRole('alert')).toBeNull()
    expect(field(dialog, LABEL)).toHaveValue(DENT)
  })

  it('moves a row by one, keeps the focus on its arrow and says the new place', async () => {
    const user = userEvent.setup()
    const { writes } = show(THREE)

    await user.click(await screen.findByRole('button', { name: `${TYRES} nach oben` }))
    await waitFor(() => expect(labels()).toEqual([SCRATCH, TYRES, DENT]))
    await waitFor(() => expect(button(`${TYRES} nach oben`)).toHaveFocus())
    expect(screen.getByRole('status')).toHaveTextContent(`${TYRES}: Platz 2 von 3`)

    await user.keyboard('{Enter}')
    await waitFor(() => expect(labels()).toEqual([TYRES, SCRATCH, DENT]))
    // At the top there is no arrow up any more: the focus goes to the row's other arrow.
    await waitFor(() => expect(button(`${TYRES} nach unten`)).toHaveFocus())
    expect(writes('PATCH').map((call) => [call.body, call.headers.get('If-Match')])).toEqual([
      [{ sortIndex: 1 }, '3'],
      [{ sortIndex: 0 }, '4'],
    ])
  })

  it('a refused move is said above the list, which then shows what is there now', async () => {
    const user = userEvent.setup()
    const { backend } = show(THREE, (req) =>
      req.method === 'PATCH'
        ? status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 9 } } })
        : undefined,
    )
    await user.click(await screen.findByRole('button', { name: `${DENT} nach oben` }))

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/\/deduction-presets$/, 'GET').length).toBeGreaterThan(1))
    expect(labels()).toEqual([SCRATCH, DENT, TYRES])
  })

  it('asks once before it removes a row', async () => {
    const user = userEvent.setup()
    const { writes } = show(THREE)
    await user.click(await screen.findByRole('button', { name: `Entfernen: ${SCRATCH}` }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent(`Abzug «${SCRATCH}» entfernen? Bestehende Bewertungen bleiben unverändert.`)

    await user.click(within(dialog).getByRole('button', { name: 'Entfernen' }))

    await waitFor(() => expect(labels()).toEqual([DENT, TYRES]))
    expect(writes('DELETE')[0]!.headers.get('If-Match')).toBe('1')
  })
})
