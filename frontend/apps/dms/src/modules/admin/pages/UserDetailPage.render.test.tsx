// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { location } from '../../../test/fixtures'
import { UserDetailPage } from './UserDetailPage'

// KAN-1872 — Verwaltung › Betrieb › Benutzer › one user: «Zugriff» and «Arbeitszeit» (Z.10).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const D = '^/dealerships/dealership-1'
const PATTERNS = new RegExp(`${D}/worktime/people/u-1/patterns$`)
const oneOf = (id: string) => new RegExp(`${D}/worktime/people/u-1/patterns/${id}$`)

const SANDRA = {
  id: 'u-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Meier', email: 'sandra@example.ch', phone: '+41791112233',
  role: 'service_advisor', accessRoles: ['aftersales', 'parts'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'local:u-1',
  status: 'active', version: 4, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', createdBy: null, updatedBy: null,
  directDial: null, employeeNumber: '1007', department: 'Kundendienst', lineManagerUserId: 'u-2', salesAdvisorCode: null, commissionRelevant: false,
  validFrom: null, validTo: null, invitedAt: null, lastLoginAt: null, deactivatedAt: null, deactivationReason: null, hasSignatureImage: false,
  correspondenceLanguage: null, signatureBlock: null, invitationExpiresAt: null, primaryLocationId: 'loc-1', additionalLocationIds: [],
}
const PETER = { ...SANDRA, id: 'u-2', firstName: 'Peter', lastName: 'Keller', email: 'peter@example.ch', lineManagerUserId: null }

const hours = { startsAt: '07:30:00', endsAt: '12:00:00', secondStartsAt: '13:00:00', secondEndsAt: '17:00:00' }
const sent = { startsAt: '07:30', endsAt: '12:00', secondStartsAt: '13:00', secondEndsAt: '17:00' }
const daysOf = (...weekdays: number[]) => weekdays.map((weekday) => ({ week: 1, weekday, ...hours, targetMinutes: 490 }))
const pattern = (id: string, validFrom: string, extra: Record<string, unknown> = {}) => ({
  id, validFrom, validTo: null, stamps: true, twoWeeks: false, weekOneStartsOn: '2024-02-26', templateName: null, templateAdapted: false,
  days: daysOf(1, 2, 3, 4, 5), weekMinutes: 2450, percent: 100, breaksTakenOff: ['Znüni'], mayChange: false, ...extra,
})
const FULL = pattern('p-full', '2024-03-01')
const FOUR_DAYS = { days: daysOf(1, 2, 3, 4), weekMinutes: 1960, percent: 80, templateName: 'Büro und Kundendienst', templateAdapted: true }
const person = (extra: Record<string, unknown> = {}) => ({
  userId: 'u-1', userLabel: 'Sandra Meier', version: 7, fullWeekMinutes: 2450, current: null, upcoming: [], earlier: [], ...extra,
})
const TEMPLATES = [
  { id: 't-full', name: 'Werkstatt Vollzeit', stamps: true, twoWeeks: false, isFullTime: true, days: [1, 2, 3, 4, 5].map((weekday) => ({ week: 1, weekday, ...hours })), weekMinutes: 2450, version: 1 },
  { id: 't-office', name: 'Büro und Kundendienst', stamps: false, twoWeeks: false, isFullTime: false, days: [1, 2, 3, 4].map((weekday) => ({ week: 1, weekday, ...hours })), weekMinutes: 1960, version: 1 },
]

function install({ patterns = person(), user = SANDRA, canWrite = true, extra = [] }: {
  patterns?: unknown
  user?: unknown
  canWrite?: boolean
  extra?: FakeRoute[]
} = {}) {
  return installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch', accessRoles: ['sales'] },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: canWrite ? ALL_GATED_CAPABILITIES : ALL_GATED_CAPABILITIES.filter((name) => name !== 'working_patterns'),
      }),
    },
    { method: 'GET', match: new RegExp(`${D}/users/u-1$`), handler: () => user ?? status(404, { error: { code: 'not_found', message: 'The user was not found.' } }) },
    { method: 'GET', match: new RegExp(`${D}/users$`), handler: () => ({ items: [SANDRA, PETER], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`${D}/locations$`), handler: () => ({ items: [location()] }) },
    { method: 'GET', match: new RegExp(`${D}/worktime/templates$`), handler: () => ({ items: TEMPLATES }) },
    { method: 'GET', match: PATTERNS, handler: () => patterns ?? status(404, { error: { code: 'not_found', message: 'The user was not found.' } }) },
  ])
}

const open = (search = '?tab=worktime') =>
  renderWithProviders(
    <Routes>
      <Route path="/administration/business/users/:userId" element={<UserDetailPage />} />
    </Routes>,
    { route: `/administration/business/users/u-1${search}` },
  )
const region = (key: string, options?: Record<string, unknown>) => screen.findByRole('region', { name: t(key, options) })
const button = (key: string) => screen.findByRole('button', { name: t(key) })
const save = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: t('common.save') })
/** The day field of the dialog, as it is typed. */
const typeDay = async (user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement, text: string) => {
  const field = within(dialog).getByRole('textbox', { name: (name) => name.startsWith(t('workingTime.person.dialog.validFrom')) })
  await user.clear(field)
  await user.type(field, text)
}

beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-29T10:00:00Z'), toFake: ['Date'] })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe('what does not load', () => {
  it('says so for the working time and asks again', async () => {
    let broken = true
    const user = userEvent.setup()
    install({ extra: [{ method: 'GET', match: PATTERNS, handler: () => (broken ? status(500, { error: { code: 'internal', message: 'boom', details: null } }) : person()) }] })
    open()
    expect(await screen.findByText(t('workingTime.person.loadError'))).toBeInTheDocument()
    broken = false
    await user.click(await screen.findByRole('button', { name: 'Erneut versuchen' }))
    await waitFor(() => expect(screen.queryByText(t('workingTime.person.loadError'))).not.toBeInTheDocument())
  })

  it('says so for the user, and not that there is none', async () => {
    install({ extra: [{ method: 'GET', match: /\/users\/u-1$/, handler: () => status(500, { error: { code: 'internal', message: 'boom', details: null } }) }] })
    open()
    expect(await screen.findByText(t('usersAdmin.detail.loadError'))).toBeInTheDocument()
    expect(screen.queryByText(t('usersAdmin.detail.notFound'))).not.toBeInTheDocument()
  })
})

describe('a user’s own page', () => {
  it('names the person, their role, state and superior, and what they may do', async () => {
    install()
    open('')
    expect(await screen.findByRole('heading', { level: 1, name: 'Sandra Meier' })).toBeInTheDocument()
    expect(await screen.findByText(t('usersAdmin.detail.superior', { name: 'Peter Keller' }))).toBeInTheDocument()
    expect(screen.getByText(t('usersAdmin.status.active'))).toBeInTheDocument()
    const access = await region('usersAdmin.form.sections.access')
    expect(within(access).getByText(t('usersAdmin.accessRole.aftersales'))).toBeInTheDocument()
    expect(within(access).getByText(t('usersAdmin.accessRoleSummary.parts'))).toBeInTheDocument()
    expect(within(await region('usersAdmin.form.sections.organisation')).getByText('Zürich Nord')).toBeInTheDocument()
    expect(screen.queryByText(t('workingTime.person.stamping'))).not.toBeInTheDocument()
  })

  it('changes the person through «Bearbeiten» and keeps the list’s whole row menu', async () => {
    const user = userEvent.setup()
    install()
    open('')
    await user.click(await button('common.moreActions'))
    const names = (await screen.findAllByRole('menuitem')).map((item) => item.textContent)
    for (const key of ['open', 'edit', 'suspend', 'handOver', 'deactivate']) {
      expect(names.some((name) => name?.startsWith(t(`usersAdmin.rowMenu.${key}`)))).toBe(true)
    }
    await user.keyboard('{Escape}')
    await user.click(await button('usersAdmin.rowMenu.edit'))
    expect(await screen.findByRole('dialog', { name: t('usersAdmin.form.editTitle', { name: 'Sandra Meier' }) })).toBeInTheDocument()
  })

  it('shows somebody of a sister Betrieb with their working time alone', async () => {
    install({ user: null, patterns: person({ userLabel: 'Remo Gast', current: FULL }) })
    open('')
    expect(await screen.findByRole('heading', { level: 1, name: 'Remo Gast' })).toBeInTheDocument()
    expect(screen.getByText(t('usersAdmin.detail.elsewhere'))).toBeInTheDocument()
    expect(screen.getAllByRole('tab')).toHaveLength(1)
    expect(screen.queryByRole('button', { name: t('usersAdmin.rowMenu.edit') })).not.toBeInTheDocument()
    expect(await button('workingTime.person.add')).toBeEnabled()
  })

  it('says that nobody is there when worktime knows nobody either', async () => {
    install({ user: null, patterns: null })
    open()
    expect(await screen.findByText(t('usersAdmin.detail.notFound'))).toBeInTheDocument()
  })
})

describe('the tab «Arbeitszeit»', () => {
  it('shows the pattern in force with 80 % and 32:40, and the earlier ones', async () => {
    install({
      patterns: person({
        current: pattern('p-4', '2026-12-01', FOUR_DAYS),
        earlier: [{ ...FULL, validTo: '2026-11-30' }],
      }),
    })
    open()
    const current = await region('workingTime.person.title', { date: '01.12.2026' })
    expect(within(current).getByText('80 %')).toBeInTheDocument()
    expect(within(current).getByText(t('workingTime.person.templateAdapted', { name: 'Büro und Kundendienst' }))).toBeInTheDocument()
    expect(within(current).getByRole('columnheader', { name: 'Soll, ohne Znüni' })).toBeInTheDocument()
    const cells = within(current).getAllByRole('row').map((row) => within(row).queryAllByRole('cell').map((cell) => cell.textContent))
    expect(cells[1]).toEqual(['Mo', '07:30 – 12:00', '13:00 – 17:00', '8:10'])
    expect(cells[5]).toEqual(['Fr', 'arbeitet nicht', '0:00'])
    expect(cells.at(-1)).toEqual(['Woche · 80 % von 40:50', '32:40'])
    expect(within(current).queryByText('So')).not.toBeInTheDocument()
    // It started before today: nothing to change it with.
    expect(within(current).queryByRole('button', { name: (name) => name.startsWith('Aktionen') })).not.toBeInTheDocument()
    expect(within(await region('workingTime.person.earlier')).getByText('01.03.2024 bis 30.11.2026')).toBeInTheDocument()
    expect(screen.getByText('100 % · 40:50 pro Woche · Mo–Fr')).toBeInTheDocument()
  })

  it('shows both weeks of a two-week rhythm, which one runs, and measures the average', async () => {
    install({
      patterns: person({
        current: pattern('p-2w', '2026-12-14', {
          twoWeeks: true, weekOneStartsOn: '2026-12-14', percent: 90, weekMinutes: 2205, breaksTakenOff: [],
          days: [...daysOf(1, 2, 3, 4), ...daysOf(1, 2, 3, 4, 7).map((day) => ({ ...day, week: 2 }))],
        }),
      }),
    })
    open()
    // 29.12.2026 lies in the third week from 14.12.: week 1 again.
    expect(await screen.findByText((_, node) => node?.tagName === 'P' && node.textContent === 'Woche 1 · diese Woche')).toBeInTheDocument()
    const second = screen.getByRole('table', { name: 'Woche 2' })
    expect(within(second).getByText('40:50')).toBeInTheDocument()
    expect(within(second).getByText('So')).toBeInTheDocument()
    expect(screen.getByText('Woche im Schnitt · 90 % von 40:50').parentElement).toHaveTextContent('36:45')
    expect(within(second).getByRole('columnheader', { name: 'Soll' })).toBeInTheDocument()
  })

  it('leaves the percent out and says why when no pattern counts as full time', async () => {
    install({ patterns: person({ fullWeekMinutes: null, current: { ...FULL, percent: null } }) })
    open()
    expect(await screen.findByText(new RegExp(t('workingTime.person.noFullTime')))).toBeInTheDocument()
    expect(screen.getByRole('link', { name: t('workingTime.person.toTemplates') })).toHaveAttribute('href', '/administration/business/working-time?list=templates')
    expect(screen.queryByText(/%/)).not.toBeInTheDocument()
  })

  it('gives the first pattern from a template with the version 0', async () => {
    const user = userEvent.setup()
    const backend = install({
      patterns: person({ version: 0 }),
      extra: [{ method: 'POST', match: PATTERNS, handler: () => status(201, person({ version: 1, current: pattern('p-1', '2026-12-29', { ...FOUR_DAYS, mayChange: true }) })) }],
    })
    open()
    expect(await screen.findByText(t('workingTime.person.empty'))).toBeInTheDocument()
    await user.click(await button('workingTime.person.first'))
    const dialog = await screen.findByRole('dialog')
    await user.click(await within(dialog).findByRole('textbox', { name: (name) => name.startsWith(t('workingTime.person.dialog.template')) }))
    await user.click(await screen.findByRole('option', { name: 'Büro und Kundendienst' }))
    await user.click(save(dialog))
    await region('workingTime.person.title', { date: '29.12.2026' })
    const [post] = backend.callsTo(PATTERNS, 'POST')
    expect(post.headers.get('If-Match')).toBe('0')
    expect(post.body).toEqual({
      validFrom: '2026-12-29', stamps: false, twoWeeks: false, templateId: 't-office',
      days: [1, 2, 3, 4].map((weekday) => ({ week: 1, weekday, ...sent })),
    })
  })

  it('starts a further pattern from the latest one, and wants a day from today that is free', async () => {
    const user = userEvent.setup()
    const backend = install({
      patterns: person({
        current: { ...FULL, templateName: 'Werkstatt Vollzeit', validTo: '2027-05-31' },
        upcoming: [pattern('p-june', '2027-06-01', { ...FOUR_DAYS, mayChange: true })],
      }),
      extra: [{ method: 'POST', match: PATTERNS, handler: () => status(201, person({ version: 8, current: FULL })) }],
    })
    open()
    await user.click(await button('workingTime.person.add'))
    const dialog = await screen.findByRole('dialog')
    await user.click(save(dialog))
    expect(await within(dialog).findByText(t('workingTime.missing.validFrom'))).toBeInTheDocument()
    await typeDay(user, dialog, '28.12.2026')
    expect(await within(dialog).findByText(t('apiRefusal.reasons.worktime_pattern_starts_before_today'))).toBeInTheDocument()
    await typeDay(user, dialog, '01.06.2027')
    expect(await within(dialog).findByText(t('apiRefusal.reasons.worktime_pattern_date_taken'))).toBeInTheDocument()
    expect(backend.callsTo(PATTERNS, 'POST')).toHaveLength(0)
    await typeDay(user, dialog, '01.01.2027')
    expect(within(dialog).getByText(t('workingTime.person.dialog.untilNext', { date: '31.05.2027' }))).toBeInTheDocument()
    // Every other Friday: week 1 starts on the Monday before the first day.
    await user.click(within(dialog).getByRole('switch', { name: t('workingTime.week.second') }))
    expect(within(dialog).getByText(t('workingTime.person.dialog.weekOne', { date: '28.12.2026' }))).toBeInTheDocument()
    await user.click(within(within(dialog).getByRole('table', { name: 'Woche 2' })).getByRole('button', { name: t('workingTime.week.enterNamed', { day: 'Freitag' }) }))
    await user.click(save(dialog))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const [post] = backend.callsTo(PATTERNS, 'POST')
    expect(post.headers.get('If-Match')).toBe('7')
    expect(post.body).toEqual({
      validFrom: '2027-01-01', stamps: true, twoWeeks: true, templateId: 't-office',
      days: [...[1, 2, 3, 4].map((weekday) => ({ week: 1, weekday, ...sent })), ...[1, 2, 3, 4, 5].map((weekday) => ({ week: 2, weekday, ...sent }))],
    })
  })

  it('changes and deletes one that has not started, with the version of the person', async () => {
    const user = userEvent.setup()
    const upcoming = pattern('p-june', '2027-06-01', { ...FOUR_DAYS, templateName: 'Gibt es nicht mehr', mayChange: true })
    const backend = install({
      patterns: person({ current: { ...FULL, validTo: '2027-05-31' }, upcoming: [upcoming] }),
      extra: [
        { method: 'PUT', match: oneOf('p-june'), handler: () => person({ version: 8, current: FULL, upcoming: [upcoming] }) },
        { method: 'DELETE', match: oneOf('p-june'), handler: () => person({ version: 9, current: FULL }) },
      ],
    })
    open()
    const act = async (key: string) => {
      await user.click(within(await region('workingTime.person.upcoming')).getByRole('button', { name: (name) => name.startsWith('Aktionen') }))
      await user.click(await screen.findByRole('menuitem', { name: t(key) }))
      return screen.findByRole('dialog')
    }
    const dialog = await act('workingTime.edit')
    await user.click(within(dialog).getByRole('switch', { name: (name) => name.startsWith(t('workingTime.stamps')) }))
    await user.click(save(dialog))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const [put] = backend.callsTo(oneOf('p-june'), 'PUT')
    expect(put.headers.get('If-Match')).toBe('7')
    expect(put.body).toMatchObject({ validFrom: '2027-06-01', stamps: false, templateId: null })

    const question = await act('workingTime.delete')
    expect(within(question).getByText(t('workingTime.person.deleteBody', { date: '01.06.2027' }))).toBeInTheDocument()
    await user.click(within(question).getByRole('button', { name: t('workingTime.delete') }))
    await waitFor(() => expect(screen.queryByText(t('workingTime.person.upcoming'))).not.toBeInTheDocument())
    expect(backend.callsTo(oneOf('p-june'), 'DELETE')[0].headers.get('If-Match')).toBe('8')
  })

  it('says a stale version in the dialog and reads the patterns again on «Neu laden»', async () => {
    const user = userEvent.setup()
    const backend = install({
      patterns: person({ current: pattern('p-1', '2026-12-29', { mayChange: true }) }),
      extra: [
        { method: 'PUT', match: oneOf('p-1'), handler: () => status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 8 } } }) },
      ],
    })
    open()
    await user.click(await screen.findByRole('button', { name: (name) => name.startsWith('Aktionen') }))
    await user.click(await screen.findByRole('menuitem', { name: t('workingTime.edit') }))
    const dialog = await screen.findByRole('dialog')
    await user.click(save(dialog))
    const alert = await within(dialog).findByRole('alert')
    await user.click(within(alert).getByRole('button'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(backend.callsTo(PATTERNS, 'GET')).toHaveLength(2))
  })

  it('enters nothing for who has left, and offers no write without the right', async () => {
    install({ user: { ...SANDRA, status: 'deactivated' }, patterns: person({ current: FULL }) })
    open()
    expect(await button('workingTime.person.add')).toBeDisabled()
    cleanup()
    install({ canWrite: false, patterns: person({ current: pattern('p-1', '2026-12-29', { mayChange: true }) }) })
    open()
    await region('workingTime.person.title', { date: '29.12.2026' })
    expect(screen.queryByRole('button', { name: t('workingTime.person.add') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: (name) => name.startsWith('Aktionen') })).not.toBeInTheDocument()
  })
})
