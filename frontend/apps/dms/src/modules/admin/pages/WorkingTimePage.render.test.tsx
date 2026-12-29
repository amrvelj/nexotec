// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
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
import { WorkingTimePage } from './WorkingTimePage'

// jsdom has no layout: every row is drawn.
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

// KAN-1872 — Verwaltung › Betrieb › Arbeitszeit: «Pausen» (Z.08) and «Arbeitszeitmodelle».

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const WORKTIME = '^/dealerships/dealership-1/worktime'
const at = (path: string) => new RegExp(`${WORKTIME}/${path}$`)

const pause = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  id,
  name,
  startsAt: '09:00:00',
  endsAt: '09:20:00',
  minutes: 20,
  weekdays: [1, 2, 3, 4, 5],
  locationId: null,
  locationLabel: null,
  countsAsWorkingTime: false,
  version: 3,
  ...extra,
})
const BREAKS = [
  pause('b-1', 'Znüni'),
  pause('b-2', 'Mittag Werkstatt', { startsAt: '12:00:00', endsAt: '13:00:00', minutes: 60, locationId: 'loc-old', locationLabel: 'Alte Filiale', weekdays: [6] }),
]
const hours = { startsAt: '07:30:00', endsAt: '12:00:00', secondStartsAt: '13:00:00', secondEndsAt: '17:00:00' }
const template = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  id,
  name,
  stamps: true,
  twoWeeks: false,
  isFullTime: false,
  days: [1, 2, 3, 4].map((weekday) => ({ week: 1, weekday, ...hours })),
  weekMinutes: 1960,
  version: 5,
  ...extra,
})
const TEMPLATES = [
  template('t-1', 'Werkstatt Vollzeit', { isFullTime: true, days: [1, 2, 3, 4, 5].map((weekday) => ({ week: 1, weekday, ...hours })), weekMinutes: 2450 }),
  template('t-2', 'Büro 80 %'),
  template('t-3', 'Jeder zweite Samstag', {
    twoWeeks: true,
    stamps: false,
    days: [{ week: 1, weekday: 5, ...hours }, { week: 2, weekday: 5, ...hours }, { week: 2, weekday: 6, ...hours }],
    weekMinutes: 765,
  }),
]

function install({ extra = [], canWrite = true, breaks = BREAKS, templates = TEMPLATES }: {
  extra?: FakeRoute[]
  canWrite?: boolean
  breaks?: unknown[]
  templates?: unknown[]
} = {}) {
  return installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch' },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: canWrite ? ALL_GATED_CAPABILITIES : ALL_GATED_CAPABILITIES.filter((name) => name !== 'worktime_settings'),
      }),
    },
    { method: 'GET', match: at('breaks'), handler: () => ({ items: breaks }) },
    { method: 'GET', match: at('templates'), handler: () => ({ items: templates }) },
    {
      method: 'GET',
      match: /^\/dealerships\/dealership-1\/locations$/,
      handler: () => ({ items: [{ id: 'loc-1', name: 'Hauptstandort', isActive: true }, { id: 'loc-old', name: 'Alte Filiale', isActive: false }] }),
    },
  ])
}

const open = (list = '') => renderWithProviders(<WorkingTimePage />, { route: `/administration/business/working-time${list}` })
const breaksTable = () => screen.findByRole('table', { name: t('workingTime.breaks.title') })
const row = (table: HTMLElement, name: string) => within(table).getByRole('row', { name: (n) => n.includes(name) })
const edit = async (user: ReturnType<typeof userEvent.setup>, name: string, action = 'workingTime.edit') => {
  const line = (await screen.findByText(name)).closest('tr, [role="row"]') as HTMLElement
  await user.click(within(line).getByRole('button', { name: (n) => n.startsWith('Aktionen') || n === t('common.rowActionsLabel') }))
  await user.click(await screen.findByRole('menuitem', { name: t(action) }))
  return screen.findByRole('dialog')
}
const save = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: t('common.save') })
const answered = (id: string) => (req: FakeRequest) => ({ ...(req.body as object), id, version: 9 })

afterEach(cleanup)

describe('the fixed breaks', () => {
  it('shows each break with its time, length, days, location and what it does to the working time', async () => {
    install()
    open()
    const table = await breaksTable()
    const znueni = row(table, 'Znüni')
    for (const text of ['09:00', '09:20', '0:20', 'Alle Standorte', 'wird abgezogen']) expect(within(znueni).getByText(text)).toBeInTheDocument()
    expect(within(znueni).getByRole('img', { name: 'Montag, Dienstag, Mittwoch, Donnerstag, Freitag' })).toBeInTheDocument()
    expect(within(row(table, 'Mittag Werkstatt')).getByText('Alte Filiale')).toBeInTheDocument()
    expect(within(table).getAllByText('Sa')).toHaveLength(2)
    expect(within(table).queryByText('So')).not.toBeInTheDocument()
    expect(screen.getByText(t('workingTime.breaks.law'))).toBeInTheDocument()
  })

  it('switches «Zählt als Arbeitszeit» in the row with the whole break and its version', async () => {
    const user = userEvent.setup()
    const backend = install({ extra: [{ method: 'PUT', match: at('breaks/b-2'), handler: answered('b-2') }] })
    open()
    await user.click(within(await breaksTable()).getByRole('switch', { name: t('workingTime.breaks.countsNamed', { name: 'Mittag Werkstatt' }) }))
    await waitFor(() => expect(backend.callsTo(at('breaks'), 'GET')).toHaveLength(2))
    const [put] = backend.callsTo(at('breaks/b-2'), 'PUT')
    expect(put.headers.get('If-Match')).toBe('3')
    expect(put.body).toEqual({
      name: 'Mittag Werkstatt', startsAt: '12:00:00', endsAt: '13:00:00', weekdays: [6], locationId: 'loc-old', countsAsWorkingTime: true,
    })
  })

  it('says what is missing beside the field and sends nothing, then adds the break', async () => {
    const user = userEvent.setup()
    const backend = install({ breaks: [], extra: [{ method: 'POST', match: at('breaks'), handler: answered('b-9') }] })
    open()
    expect(await screen.findByText(t('workingTime.breaks.empty'))).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: t('workingTime.breaks.add') }))
    const dialog = await screen.findByRole('dialog')
    for (const day of ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag']) await user.click(within(dialog).getByRole('checkbox', { name: day }))
    await user.click(save(dialog))
    for (const field of ['name', 'startsAt', 'endsAt', 'weekdays']) expect(within(dialog).getByText(t(`workingTime.missing.${field}`))).toBeInTheDocument()
    await waitFor(() => expect(within(dialog).getByRole('textbox', { name: /^Name/ })).toHaveFocus())

    await user.type(within(dialog).getByRole('textbox', { name: /^Name/ }), ' Zvieri ')
    await user.type(within(dialog).getByRole('textbox', { name: /^Von/ }), '15:10')
    await user.type(within(dialog).getByRole('textbox', { name: /^Bis/ }), '15:00')
    await user.click(within(dialog).getByRole('checkbox', { name: 'Samstag' }))
    await user.click(within(dialog).getByRole('checkbox', { name: 'Dienstag' }))
    await user.click(save(dialog))
    expect(within(dialog).getByText('Das Ende muss nach dem Beginn liegen.')).toBeInTheDocument()
    expect(backend.callsTo(at('breaks'), 'POST')).toHaveLength(0)

    await user.clear(within(dialog).getByRole('textbox', { name: /^Bis/ }))
    await user.type(within(dialog).getByRole('textbox', { name: /^Bis/ }), '15:20')
    await user.click(save(dialog))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(backend.callsTo(at('breaks'), 'POST').map((call) => call.body)).toEqual([
      { name: 'Zvieri', startsAt: '15:10', endsAt: '15:20', weekdays: [2, 6], locationId: null, countsAsWorkingTime: false },
    ])
  })

  it('keeps a deactivated location the break is entered for, and offers the active ones', async () => {
    const user = userEvent.setup()
    install()
    open()
    const dialog = await edit(user, 'Mittag Werkstatt')
    const location = within(dialog).getByRole('textbox', { name: t('workingTime.breaks.location') })
    expect(location).toHaveValue('Alte Filiale')
    await user.click(location)
    expect((await screen.findAllByRole('option')).map((option) => option.textContent)).toEqual(['Alle Standorte', 'Hauptstandort', 'Alte Filiale'])
  })

  it('asks before a break is deleted and offers the reload when somebody changed it meanwhile', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [{
        method: 'DELETE',
        match: at('breaks/b-1'),
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'stale_version', currentVersion: 4 } } }),
      }],
    })
    open()
    const dialog = await edit(user, 'Znüni', 'workingTime.delete')
    expect(backend.callsTo(at('breaks/b-1'), 'DELETE')).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: t('workingTime.delete') }))
    await user.click(await within(dialog).findByRole('button', { name: t('common.inlineEdit.reload') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(backend.callsTo(at('breaks'), 'GET')).toHaveLength(2)
  })

  it('offers nothing to change to whoever may not write', async () => {
    install({ canWrite: false })
    open()
    const table = await breaksTable()
    expect(within(table).getAllByText('wird abgezogen')).toHaveLength(2)
    expect(within(table).queryByRole('switch')).not.toBeInTheDocument()
    expect(within(table).queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('workingTime.breaks.add') })).not.toBeInTheDocument()
  })
})

describe('a list that does not load', () => {
  it.each(['breaks', 'templates'])('says so for %s', async (list) => {
    install({ extra: [{ method: 'GET', match: at(list), handler: () => status(500, { error: { code: 'internal', message: 'boom', details: null } }) }] })
    open(`?list=${list}`)
    expect(await screen.findByText(t('workingTime.loadError'))).toBeInTheDocument()
  })
})

describe('the pattern templates', () => {
  const grid = () => screen.findByRole('table', { name: t('workingTime.templates.title') })

  it('offers nothing to change to whoever may not write', async () => {
    install({ canWrite: false })
    open('?list=templates')
    const row = (await within(await grid()).findByText('Werkstatt Vollzeit')).closest('[role="row"]') as HTMLElement
    expect(within(row).queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('workingTime.templates.add') })).not.toBeInTheDocument()
  })

  it('opens from the switch and lists days, rhythm, hours a week, full time and stamping', async () => {
    const user = userEvent.setup()
    install()
    open()
    await user.click(await screen.findByRole('radio', { name: t('workingTime.templates.title') }))
    const full = within(await grid()).getByText('Werkstatt Vollzeit').closest('[role="row"]') as HTMLElement
    for (const text of ['Vollzeit', 'Mo–Fr', 'Jede Woche', '40:50', 'Ja']) expect(within(full).getByText(text)).toBeInTheDocument()
    const twoWeeks = within(await grid()).getByText('Jeder zweite Samstag').closest('[role="row"]') as HTMLElement
    for (const text of ['Fr / Fr, Sa', 'Zwei Wochen', '12:45', 'Nein']) expect(within(twoWeeks).getByText(text)).toBeInTheDocument()
    expect(screen.queryByText(t('workingTime.templates.noFullTime'))).not.toBeInTheDocument()
  })

  it('says that a percentage needs a full week when no template is one', async () => {
    install({ templates: [TEMPLATES[1]] })
    open('?list=templates')
    expect(await screen.findByText(t('workingTime.templates.noFullTime'))).toBeInTheDocument()
  })

  it('adds a two-week template: the second week starts as the first, a wrong day is named at the day', async () => {
    const user = userEvent.setup()
    const backend = install({ templates: [], extra: [{ method: 'POST', match: at('templates'), handler: answered('t-9') }] })
    open('?list=templates')
    await waitFor(() => expect(screen.getByText(t('workingTime.templates.emptyTitle'))).toBeInTheDocument())
    await user.click(await screen.findByRole('button', { name: t('workingTime.templates.add') }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox', { name: /^Name/ }), 'Teilzeit')
    await user.click(within(dialog).getByRole('switch', { name: (n) => n.startsWith(t('workingTime.templates.fullTime')) }))
    await user.click(save(dialog))
    expect(within(dialog).getByText(t('apiRefusal.reasons.worktime_full_week_empty'))).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: t('workingTime.week.enterNamed', { day: 'Freitag' }) }))
    await user.click(within(dialog).getByRole('switch', { name: t('workingTime.week.second') }))
    const second = within(within(dialog).getByRole('table', { name: 'Woche 2' }))
    await user.click(second.getByRole('button', { name: t('workingTime.week.enterNamed', { day: 'Samstag' }) }))
    const end = second.getByRole('textbox', { name: 'Samstag: Vormittag bis' })
    await user.clear(end)
    await user.type(end, '07:00')
    await user.click(save(dialog))
    expect(second.getByText(/^Samstag: Die Zeiten sind unvollständig oder passen nicht zusammen\./)).toBeInTheDocument()
    expect(within(within(dialog).getByRole('table', { name: 'Woche 1' })).queryByText(/passen nicht zusammen/)).not.toBeInTheDocument()
    expect(backend.callsTo(at('templates'), 'POST')).toHaveLength(0)

    await user.clear(end)
    await user.type(end, '11:30')
    await user.click(save(dialog))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const day = { startsAt: '07:30', endsAt: '12:00', secondStartsAt: '13:00', secondEndsAt: '17:00' }
    expect(backend.callsTo(at('templates'), 'POST').map((call) => call.body)).toEqual([
      {
        name: 'Teilzeit',
        stamps: true,
        twoWeeks: true,
        isFullTime: true,
        days: [{ week: 1, weekday: 5, ...day }, { week: 2, weekday: 5, ...day }, { week: 2, weekday: 6, ...day, endsAt: '11:30' }],
      },
    ])
  })

  it('changes a template under its version and reads the list again, for the full week may have moved', async () => {
    const user = userEvent.setup()
    const backend = install({ extra: [{ method: 'PUT', match: at('templates/t-2'), handler: answered('t-2') }] })
    open('?list=templates')
    const dialog = await edit(user, 'Büro 80 %')
    await user.click(within(dialog).getByRole('button', { name: t('workingTime.week.clearNamed', { day: 'Montag' }) }))
    await user.click(save(dialog))
    await waitFor(() => expect(backend.callsTo(at('templates'), 'GET')).toHaveLength(2))
    const [put] = backend.callsTo(at('templates/t-2'), 'PUT')
    expect(put.headers.get('If-Match')).toBe('5')
    const body = put.body as { days: { weekday: number }[]; isFullTime: boolean; twoWeeks: boolean }
    expect([body.days.map((d) => d.weekday), body.isFullTime, body.twoWeeks]).toEqual([[2, 3, 4], false, false])
  })

  it('shows a refused name in the dialog, and says what deleting the full week means', async () => {
    const user = userEvent.setup()
    install({
      extra: [{
        method: 'PUT',
        match: at('templates/t-1'),
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'worktime_name_taken' } } }),
      }],
    })
    open('?list=templates')
    const dialog = await edit(user, 'Werkstatt Vollzeit')
    await user.click(save(dialog))
    expect(await within(dialog).findByText(t('apiRefusal.reasons.worktime_name_taken'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('common.cancel') }))
    await edit(user, 'Werkstatt Vollzeit', 'workingTime.delete')
    expect(await screen.findByText(t('workingTime.templates.deleteFullTimeBody', { name: 'Werkstatt Vollzeit' }))).toBeInTheDocument()
  })
})
