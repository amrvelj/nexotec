// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { enterDate, enterTime } from '../../../test/enterDate'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import { personDays } from '../test/dayFixtures'
import { TimePage } from './TimePage'

// KAN-1873 — «Zeit» (Z.04), «Absenz beantragen» (Z.05) and one absence with its decisions.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const at = (path: string) => new RegExp(`^/dealerships/dealership-1/worktime/${path}$`)

const HOLIDAY = { id: 'c-1', name: 'Vacances', nameTranslations: { de: 'Ferien' }, colour: 'green', isActive: true }
const CHOICES = [
  { ...HOLIDAY, needsApproval: true, takesHolidayDays: true },
  ...['Kompensation', 'Krankheit', 'Unfall', 'Arzt', 'Schule', 'Militär'].map((name, index) => ({
    id: `c-${index + 2}`,
    name,
    nameTranslations: {},
    colour: 'red',
    needsApproval: false,
    takesHolidayDays: false,
  })),
]
const NOTHING = { change: false, withdraw: false, askChange: false, askCancellation: false, withdrawChange: false, decide: false, decideChange: false }
const WHOLE = { weekdays: null, excludedDays: [], part: 'whole', startsAt: null, endsAt: null }
const AUFFAHRT = { firstDay: '2027-05-06', lastDay: '2027-05-07', ...WHOLE }

const absence = (extra: Record<string, unknown> = {}) => ({
  ...AUFFAHRT,
  id: 'a-1',
  userId: 'marco',
  userLabel: 'Marco Bianchi',
  category: HOLIDAY,
  state: 'requested',
  days: '1.0',
  hint: null,
  note: null,
  enteredByName: 'Marco Bianchi',
  enteredAt: '2027-01-05T08:00:00Z',
  decidedByName: null,
  decidedAt: null,
  refusalReason: null,
  openChange: null,
  history: [event('requested', 'Marco Bianchi')],
  may: { ...NOTHING, change: true, withdraw: true },
  version: 3,
  ...extra,
})
function event(occasion: string, actorName: string, details: Record<string, unknown> = {}) {
  return {
    occasion,
    happenedAt: '2027-01-07T08:00:00Z',
    actorName,
    details: { category: { name: 'Vacances', nameTranslations: { de: 'Ferien' } }, categoryChanged: false, state: 'requested', period: AUFFAHRT, noteChanged: false, change: null, refusalReason: null, ...details },
  }
}
const APPROVED = { state: 'approved', decidedByName: 'Urs Brunner', decidedAt: '2027-01-07T08:00:00Z' }

const preview = (extra: Record<string, unknown> = {}) => ({
  days: '1.0',
  hint: null,
  takesHolidayDays: true,
  skipped: [{ day: '2027-05-06', part: 'whole', cause: 'public_holiday', name: 'Ascension', nameTranslations: { de: 'Auffahrt' } }],
  department: 'Werkstatt',
  awayColleagues: [
    { userLabel: 'Stefan Huber', label: { name: 'Vacances', nameTranslations: { de: 'Ferien' }, colour: 'green' } },
    { userLabel: 'Lea Frei', label: { name: null, nameTranslations: null, colour: null } },
  ],
  resultingState: 'requested',
  goesTo: ['Urs Brunner'],
  overlaps: null,
  ...extra,
})

function install({ extra = [], mine = [], led = [], writable = ALL_GATED_CAPABILITIES, staff = false, answer = preview() }: {
  extra?: FakeRoute[]
  mine?: unknown[]
  led?: { userId: string; userLabel: string }[]
  writable?: string[]
  staff?: boolean
  answer?: unknown
} = {}) {
  return installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'marco', firstName: 'Marco', lastName: 'Bianchi', email: 'marco@example.ch', ...(staff ? { accessRoles: ['platform_admin'] } : {}) },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: writable,
      }),
    },
    { method: 'GET', match: at('absence-choices'), handler: () => ({ items: CHOICES }) },
    { method: 'GET', match: at('people-i-lead'), handler: () => ({ items: led, all: false }) },
    { method: 'GET', match: at('people/marco/absences'), handler: () => ({ items: mine }) },
    { method: 'GET', match: /\/worktime\/people\/marco\/days/, handler: () => personDays([]) },
    { method: 'GET', match: /\/worktime\/people\/[^/]+\/absence-preview/, handler: () => answer },
  ])
}

const Address = () => <output data-testid="address">{useLocation().search}</output>
const open = (search = '') =>
  renderWithProviders(
    <>
      <TimePage />
      <Address />
    </>,
    { route: `/time${search}` },
  )
const button = (key: string, within_: HTMLElement = document.body) => within(within_).findByRole('button', { name: t(key) })
/** The dialog that is open: one that closes is still drawn for a moment. */
const dialogNamed = (key: string, options?: Record<string, unknown>) => screen.findByRole('dialog', { name: t(key, options) })
const enterDays = (dialog: HTMLElement, from: string, to: string) => {
  enterDate(within(dialog).getByLabelText(new RegExp(`^${t('worktime.dialog.firstDay')}`)), from)
  enterDate(within(dialog).getByLabelText(new RegExp(`^${t('worktime.dialog.lastDay')}`)), to)
}
const answered = (extra: Record<string, unknown> = {}) => (req: FakeRequest) => absence({ ...(req.body as object), ...extra })

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('«Meine Absenzen»', () => {
  it('shows each absence with its days and what became of it', async () => {
    install({
      mine: [
        absence(),
        absence({ id: 'a-2', firstDay: '2027-02-15', lastDay: '2027-02-19', days: '4.5', ...APPROVED, may: { ...NOTHING, askChange: true } }),
        absence({ id: 'a-3', firstDay: '2027-07-16', lastDay: '2027-07-16', part: 'morning', days: '0.5', state: 'refused', refusalReason: 'Zu wenig Leute', may: NOTHING }),
        absence({ id: 'a-4', weekdays: [1, 2], excludedDays: ['2027-04-12'], part: 'hours', startsAt: '08:00:00', endsAt: '10:00:00', days: null, ...APPROVED, openChange: { period: null, days: null, askedByName: 'Marco Bianchi', askedAt: '2027-01-08T08:00:00Z' }, may: NOTHING }),
      ],
    })
    open()
    const table = await screen.findByRole('table', { name: t('worktime.mine.title') })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows[0]).toHaveTextContent('Ferien')
    expect(rows[0]).toHaveTextContent('Do 06.05. bis Fr 07.05.2027')
    expect(rows[0]).toHaveTextContent('Beantragt')
    expect(rows[1]).toHaveTextContent('Mo 15.02. bis Fr 19.02.2027')
    expect(rows[1]).toHaveTextContent('4.5')
    expect(rows[1]).toHaveTextContent(/Bewilligt.*Urs Brunner, 07\.01\.2027/)
    expect(rows[2]).toHaveTextContent('Fr 16.07.2027, Vormittag')
    expect(rows[2]).toHaveTextContent('Abgelehnt')
    expect(rows[3]).toHaveTextContent('jede Woche Mo, Di: Do 06.05. bis Fr 07.05.2027, 08:00 bis 10:00 Uhr, ohne Mo 12.04.2027')
    expect(rows[3]).toHaveTextContent('Absage beantragt')
    // Only a request is taken back from the list.
    expect(within(table).getAllByRole('button')).toHaveLength(1)
  })

  it('takes a request back after asking', async () => {
    const backend = install({
      mine: [absence()],
      extra: [{ method: 'POST', match: at('absences/a-1/withdrawal'), handler: () => absence({ state: 'withdrawn' }) }],
    })
    const user = userEvent.setup()
    open()
    await user.click(await screen.findByRole('button', { name: /^Zurückziehen: Do 06\.05\./ }))
    const dialog = await dialogNamed('worktime.confirm.withdraw.title')
    expect(dialog).toHaveTextContent('Do 06.05. bis Fr 07.05.2027')
    await user.click(await button('worktime.act.withdraw', dialog))
    await waitFor(() => expect(backend.callsTo(/withdrawal$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/withdrawal$/, 'POST')[0].headers.get('If-Match')).toBe('3')
    await waitFor(() => expect(backend.callsTo(/people\/marco\/absences$/, 'GET').length).toBeGreaterThan(1))
  })

  it('says that there is none yet, and that a list could not be read', async () => {
    install()
    open()
    expect(await screen.findByText(t('worktime.mine.empty'))).toBeInTheDocument()
    cleanup()
    install({ extra: [{ method: 'GET', match: at('people/marco/absences'), handler: () => status(500, { error: { code: 'internal_error', message: 'x', details: {} } }) }] })
    open()
    expect(await screen.findByText(t('worktime.loadError'))).toBeInTheDocument()
  })
})

describe('«Absenz beantragen»', () => {
  it("Marco's Thursday and Friday are one day of holiday, because Thursday is Auffahrt", async () => {
    const backend = install({ extra: [{ method: 'POST', match: at('people/marco/absences'), handler: answered() }] })
    const user = userEvent.setup()
    open()
    await user.click(await button('worktime.request'))
    const dialog = await dialogNamed('worktime.dialog.title.request')
    expect(await within(dialog).findByRole('radio', { name: 'Ferien' })).toBeChecked()
    enterDays(dialog, '2027-05-06', '2027-05-07')

    expect(await within(dialog).findByText('1 Ferientag.')).toBeInTheDocument()
    expect(dialog).toHaveTextContent('Do 06.05. ist Auffahrt und zählt nicht.')
    expect(dialog).toHaveTextContent('Aus «Werkstatt» fehlt in diesen Tagen schon: Stefan Huber (Ferien), Lea Frei (Abwesend)')
    expect(dialog).toHaveTextContent('Geht an Urs Brunner zur Bewilligung.')
    expect(dialog).toHaveTextContent('Bitte keine Angaben zur Gesundheit.')

    await user.click(within(dialog).getByRole('button', { name: 'Beantragen' }))
    await waitFor(() => expect(backend.callsTo(/people\/marco\/absences$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/people\/marco\/absences$/, 'POST')[0].body).toEqual({ ...AUFFAHRT, categoryId: 'c-1', note: null })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('enters a sickness at once, and offers the rest of the kinds under «Weitere»', async () => {
    install({ answer: preview({ days: '2', takesHolidayDays: false, skipped: [], department: null, awayColleagues: [], resultingState: 'approved', goesTo: [] }) })
    const user = userEvent.setup()
    open()
    await user.click(await button('worktime.request'))
    const dialog = await dialogNamed('worktime.dialog.title.request')
    await user.click(await within(dialog).findByRole('radio', { name: 'Krankheit' }))
    enterDays(dialog, '2027-05-10', '2027-05-11')
    expect(await within(dialog).findByText('2 Tage.')).toBeInTheDocument()
    expect(dialog).toHaveTextContent(t('worktime.dialog.enteredAtOnce'))
    expect(dialog).not.toHaveTextContent('fehlt in diesen Tagen')
    expect(within(dialog).getByRole('button', { name: 'Eintragen' })).toBeEnabled()

    expect(within(dialog).queryByRole('radio', { name: 'Militär' })).not.toBeInTheDocument()
    await user.click(await button('worktime.dialog.more', dialog))
    expect(within(dialog).getByRole('radio', { name: 'Militär' })).toBeInTheDocument()
  })

  it.each([
    ['fr', 'La demande est soumise à Urs Brunner, Sandra Meier pour approbation.'],
    ['it', "La richiesta va a Urs Brunner, Sandra Meier per l'approvazione."],
  ])('names everybody who can decide in one sentence (%s)', async (language, sentence) => {
    install({ answer: preview({ goesTo: ['Urs Brunner', 'Sandra Meier'] }) })
    const user = userEvent.setup()
    open()
    await user.click(await button('worktime.request'))
    const dialog = await dialogNamed('worktime.dialog.title.request')
    enterDays(dialog, '2027-05-06', '2027-05-07')
    await act(async () => {
      await i18n.changeLanguage(language)
    })
    await waitFor(() => expect(dialog).toHaveTextContent(sentence))
  })

  it('sends hours of a weekly series without the days left out', async () => {
    const backend = install({ extra: [{ method: 'POST', match: at('people/marco/absences'), handler: answered() }] })
    const user = userEvent.setup()
    open()
    await user.click(await button('worktime.request'))
    const dialog = await dialogNamed('worktime.dialog.title.request')
    await user.click(await within(dialog).findByRole('switch', { name: t('worktime.dialog.weekly') }))
    enterDays(dialog, '2027-04-05', '2027-04-30')
    await user.click(within(dialog).getByRole('radio', { name: t('worktime.dialog.lengths.hours') }))
    enterTime(within(dialog).getByLabelText(new RegExp('^Von \\(Uhrzeit\\)')), '08:00')
    enterTime(within(dialog).getByLabelText(new RegExp('^Bis \\(Uhrzeit\\)')), '10:00')
    // No weekday yet: refused at the field, nothing sent.
    await user.click(within(dialog).getByRole('button', { name: 'Beantragen' }))
    expect(await within(dialog).findByText(t('worktime.missing.weekdays'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('checkbox', { name: 'Montag' }))

    const leaveOut = within(dialog).getByLabelText(new RegExp(`^${t('worktime.dialog.leaveOut')}`))
    enterDate(leaveOut, '2027-04-13')
    await user.click(await button('worktime.dialog.leaveOutAdd', dialog))
    expect(within(dialog).getByText(t('worktime.missing.leaveOut'))).toBeInTheDocument()
    enterDate(leaveOut, '2027-04-12')
    await user.click(await button('worktime.dialog.leaveOutAdd', dialog))
    expect(within(dialog).getByText('ohne Mo 12.04.2027')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Beantragen' }))
    await waitFor(() => expect(backend.callsTo(/people\/marco\/absences$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/people\/marco\/absences$/, 'POST')[0].body).toEqual({
      firstDay: '2027-04-05',
      lastDay: '2027-04-30',
      weekdays: [1],
      excludedDays: ['2027-04-12'],
      part: 'hours',
      startsAt: '08:00',
      endsAt: '10:00',
      categoryId: 'c-1',
      note: null,
    })
  })

  it('says what is missing, that the hours are unknown, and what stands in the way', async () => {
    const backend = install({
      answer: preview({ days: null, hint: 'hours_unknown', skipped: [], overlaps: { firstDay: '2027-05-07', lastDay: '2027-05-07' } }),
      extra: [{ method: 'POST', match: at('people/marco/absences'), handler: () => status(500, { error: { code: 'internal_error', message: 'x', details: {} } }) }],
    })
    const user = userEvent.setup()
    open()
    await user.click(await button('worktime.request'))
    const dialog = await dialogNamed('worktime.dialog.title.request')
    await user.click(await within(dialog).findByRole('button', { name: 'Beantragen' }))
    expect(within(dialog).getByText(t('worktime.missing.firstDay'))).toBeInTheDocument()
    expect(backend.callsTo(/absences$/, 'POST')).toHaveLength(0)
    enterDays(dialog, '2027-05-06', '2027-05-07')
    expect(await within(dialog).findByText(/Die Arbeitszeit ist noch nicht erfasst/)).toBeInTheDocument()
    expect(dialog).toHaveTextContent('In dieser Zeit gibt es bereits eine Absenz: Fr 07.05.2027.')
    await user.click(within(dialog).getByRole('button', { name: 'Beantragen' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(t('worktime.saveError'))
  })
})

describe('for a person one leads', () => {
  it('enters a past absence for them and shows it', async () => {
    const entered = absence({ id: 'a-9', userId: 'stefan', userLabel: 'Stefan Huber', ...APPROVED, may: { ...NOTHING, change: true, withdraw: true } })
    const backend = install({
      led: [{ userId: 'stefan', userLabel: 'Stefan Huber' }],
      answer: preview({ days: '1', skipped: [], department: null, awayColleagues: [], resultingState: 'approved', goesTo: [] }),
      extra: [
        { method: 'POST', match: at('people/stefan/absences'), handler: () => entered },
        { method: 'GET', match: at('absences/a-9'), handler: () => entered },
      ],
    })
    const user = userEvent.setup()
    open()
    await user.click(await button('worktime.enterForSomebody'))
    const dialog = await dialogNamed('worktime.dialog.title.enter')
    enterDays(dialog, '2026-05-04', '2026-05-04')
    // Whose it is has to be said first.
    await user.click(within(dialog).getByRole('button', { name: 'Eintragen' }))
    expect(within(dialog).getByText(t('worktime.missing.person'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('textbox', { name: /^Person/ }))
    await user.click(await screen.findByRole('option', { name: 'Stefan Huber' }))
    expect(await within(dialog).findByText(t('worktime.dialog.enteredForSomebody'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Eintragen' }))
    expect(await dialogNamed('worktime.detail.titleOf', { name: 'Stefan Huber' })).toBeInTheDocument()
    expect(backend.callsTo(/people\/stefan\/absences$/, 'POST')[0].body).toMatchObject({ firstDay: '2026-05-04', lastDay: '2026-05-04' })
    expect(screen.getByTestId('address')).toHaveTextContent('?absence=a-9')
  })

  it('is offered only to who leads somebody and may write', async () => {
    install()
    open()
    expect(await button('worktime.request')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('worktime.enterForSomebody') })).not.toBeInTheDocument()
    cleanup()
    const backend = install({ led: [{ userId: 'stefan', userLabel: 'Stefan Huber' }], writable: [] })
    open()
    expect(await screen.findByText(t('worktime.mine.empty'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('worktime.request') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('worktime.enterForSomebody') })).not.toBeInTheDocument()
    expect(backend.callsTo(/people-i-lead$/, 'GET')).toHaveLength(0)
  })
})

describe('one absence, by its address', () => {
  const stefans = (extra: Record<string, unknown> = {}) => absence({ userId: 'stefan', userLabel: 'Stefan Huber', ...extra })
  /** What a write answers is what is read from then on. */
  const showing = (value: unknown, writes: FakeRoute[] = []) => {
    let stored = value
    const keep = (route: FakeRoute): FakeRoute => ({
      ...route,
      handler: async (req) => {
        const answer = await route.handler(req)
        if (typeof answer === 'object' && answer !== null && 'version' in answer) stored = answer
        return answer
      },
    })
    return install({ extra: [...writes.map(keep), { method: 'GET', match: at('absences/a-1'), handler: () => stored }] })
  }

  it('the superior approves, with the version they saw', async () => {
    const backend = showing(stefans({ note: 'Brückentag', may: { ...NOTHING, decide: true } }), [
      { method: 'POST', match: at('absences/a-1/approval'), handler: () => stefans({ ...APPROVED, may: NOTHING, version: 4 }) },
    ])
    const user = userEvent.setup()
    open('?absence=a-1')
    const dialog = await dialogNamed('worktime.detail.titleOf', { name: 'Stefan Huber' })
    expect(dialog).toHaveTextContent('Do 06.05. bis Fr 07.05.2027')
    expect(dialog).toHaveTextContent('Brückentag')
    // Only what the server allows.
    expect(within(dialog).queryByRole('button', { name: t('worktime.act.change') })).not.toBeInTheDocument()
    await user.click(await button('worktime.act.approve', dialog))
    expect(await within(dialog).findByText('Bewilligt')).toBeInTheDocument()
    expect(backend.callsTo(/approval$/, 'POST')[0].headers.get('If-Match')).toBe('3')
  })

  it('a refusal needs its reason', async () => {
    const backend = showing(stefans({ may: { ...NOTHING, decide: true } }), [
      { method: 'POST', match: at('absences/a-1/refusal'), handler: () => stefans({ state: 'refused', refusalReason: 'Zu wenig Leute', may: NOTHING }) },
    ])
    const user = userEvent.setup()
    open('?absence=a-1')
    await user.click(await button('worktime.act.refuse'))
    const dialog = await dialogNamed('worktime.refuse.title')
    await user.click(await button('worktime.act.refuse', dialog))
    expect(within(dialog).getByText(t('worktime.missing.reason'))).toBeInTheDocument()
    expect(backend.callsTo(/refusal$/, 'POST')).toHaveLength(0)
    await user.type(within(dialog).getByRole('textbox'), 'Zu wenig Leute')
    await user.click(await button('worktime.act.refuse', dialog))
    await waitFor(() => expect(backend.callsTo(/refusal$/, 'POST')[0]?.body).toEqual({ reason: 'Zu wenig Leute' }))
  })

  it('an open change shows old and new, and is decided on its own', async () => {
    const change = { period: { ...AUFFAHRT, lastDay: '2027-05-10' }, days: '2.0', askedByName: 'Stefan Huber', askedAt: '2027-01-08T08:00:00Z' }
    const backend = showing(stefans({ ...APPROVED, openChange: change, may: { ...NOTHING, decideChange: true } }), [
      { method: 'POST', match: at('absences/a-1/change-request/approval'), handler: () => stefans({ ...APPROVED, lastDay: '2027-05-10', may: NOTHING }) },
    ])
    const user = userEvent.setup()
    open('?absence=a-1')
    const dialog = await dialogNamed('worktime.detail.titleOf', { name: 'Stefan Huber' })
    expect(dialog).toHaveTextContent('Neu: Do 06.05. bis Mo 10.05.2027. Tage: 2.')
    await user.click(await button('worktime.act.approveChange', dialog))
    await waitFor(() => expect(backend.callsTo(/change-request\/approval$/, 'POST')).toHaveLength(1))
  })

  it('of an approved one the person asks for another period, or to cancel it', async () => {
    const mine = absence({ ...APPROVED, may: { ...NOTHING, askChange: true, askCancellation: true } })
    const backend = showing(mine, [
      { method: 'POST', match: at('absences/a-1/change-request'), handler: () => absence({ ...APPROVED, may: { ...NOTHING, withdrawChange: true } }) },
    ])
    const user = userEvent.setup()
    open('?absence=a-1')
    await user.click(await button('worktime.act.askChange'))
    const dialog = await dialogNamed('worktime.dialog.title.askChange')
    expect(within(dialog).queryByRole('radio', { name: 'Krankheit' })).not.toBeInTheDocument()
    enterDate(within(dialog).getByLabelText(/^Bis/), '2027-05-10')
    await user.click(await button('worktime.dialog.request', dialog))
    await waitFor(() =>
      expect(backend.callsTo(/change-request$/, 'POST')[0]?.body).toEqual({ period: { ...AUFFAHRT, lastDay: '2027-05-10' } }),
    )
    expect(await button('worktime.act.withdrawChange')).toBeInTheDocument()
    cleanup()

    const again = showing(mine, [{ method: 'POST', match: at('absences/a-1/change-request'), handler: () => mine }])
    open('?absence=a-1')
    await user.click(await button('worktime.act.askCancellation'))
    await user.click(await button('worktime.act.askCancellation', await dialogNamed('worktime.confirm.askCancellation.title')))
    await waitFor(() => expect(again.callsTo(/change-request$/, 'POST')[0]?.body).toEqual({ period: null }))
  })

  it('a change sends the whole absence, its kind kept for the person', async () => {
    const backend = showing(absence({ note: 'Brückentag' }), [{ method: 'PUT', match: at('absences/a-1'), handler: answered({ version: 4 }) }])
    const user = userEvent.setup()
    open('?absence=a-1')
    await user.click(await button('worktime.act.change'))
    const dialog = await dialogNamed('worktime.dialog.title.change')
    expect(within(dialog).queryByRole('radio', { name: 'Krankheit' })).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('radio', { name: t('worktime.dialog.lengths.half') }))
    await user.click(within(dialog).getByRole('radio', { name: t('worktime.period.afternoon') }))
    await user.click(await button('common.save', dialog))
    await waitFor(() => expect(backend.callsTo(/absences\/a-1$/, 'PUT')).toHaveLength(1))
    const [call] = backend.callsTo(/absences\/a-1$/, 'PUT')
    expect(call.headers.get('If-Match')).toBe('3')
    expect(call.body).toEqual({ ...AUFFAHRT, lastDay: '2027-05-06', part: 'afternoon', categoryId: 'c-1', note: 'Brückentag' })
  })

  it('a change of a kind that is no longer offered still counts days of holiday', async () => {
    showing(absence({ category: { ...HOLIDAY, id: 'c-old', name: 'Congé ancien', nameTranslations: { de: 'Alte Ferien' }, isActive: false } }))
    const user = userEvent.setup()
    open('?absence=a-1')
    await user.click(await button('worktime.act.change'))
    const dialog = await dialogNamed('worktime.dialog.title.change')
    expect(within(dialog).getByText('Alte Ferien')).toBeInTheDocument()
    expect(await within(dialog).findByText('1 Ferientag.')).toBeInTheDocument()
  })

  it('names a new kind in the language of the reader, and a renamed one not as new', async () => {
    const sick = { name: 'Krankheit', nameTranslations: { fr: 'Maladie' } }
    await i18n.changeLanguage('fr')
    showing(
      absence({
        history: [
          event('requested', 'Marco Bianchi'),
          event('changed', 'Urs Brunner', { category: sick, categoryChanged: true }),
          event('approved', 'Urs Brunner', { category: { ...sick, name: 'Krank' } }),
        ],
      }),
    )
    open('?absence=a-1')
    const history = await screen.findByRole('region', { name: t('worktime.history.title') })
    expect(history).toHaveTextContent('Nouveau type : Maladie.')
    expect(within(history).getAllByText(/Nouveau type/)).toHaveLength(1)
  })

  it('tells what happened to it', async () => {
    showing(
      absence({
        ...APPROVED,
        may: NOTHING,
        history: [
          event('requested', 'Marco Bianchi'),
          event('approved', 'Urs Brunner', { state: 'approved' }),
          event('change_requested', 'Marco Bianchi', { change: { state: 'open', cancels: true, period: null } }),
          event('change_refused', 'Urs Brunner', { refusalReason: 'Bitte nochmals reden' }),
          event('changed', 'Urs Brunner', { period: { ...AUFFAHRT, lastDay: '2027-05-10' } }),
        ],
      }),
    )
    open('?absence=a-1')
    const history = await screen.findByRole('region', { name: t('worktime.history.title') })
    for (const line of [
      'Beantragt von Marco Bianchi.',
      'Bewilligt von Urs Brunner.',
      'Änderung beantragt von Marco Bianchi. Die Absenz soll wegfallen.',
      'Änderung abgelehnt von Urs Brunner. Begründung: Bitte nochmals reden',
      'Geändert von Urs Brunner. Neu: Do 06.05. bis Mo 10.05.2027.',
    ])
      expect(within(history).getByText(line)).toBeInTheDocument()
  })

  it('says that somebody else was faster, and reads it anew', async () => {
    const backend = showing(stefans({ may: { ...NOTHING, decide: true } }), [
      { method: 'POST', match: at('absences/a-1/approval'), handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { currentVersion: 5, expectedVersion: 3 } } }) },
    ])
    const user = userEvent.setup()
    open('?absence=a-1')
    await user.click(await button('worktime.act.approve'))
    const alert = await screen.findByRole('alert')
    await user.click(within(alert).getByRole('button'))
    await waitFor(() => expect(backend.callsTo(/absences\/a-1$/, 'GET').length).toBeGreaterThan(1))
  })

  it('an absence the reader may not see is not there, and closing leaves the address', async () => {
    install({ extra: [{ method: 'GET', match: at('absences/a-1'), handler: () => status(404, { error: { code: 'not_found', message: 'Not found', details: {} } }) }] })
    const user = userEvent.setup()
    open('?absence=a-1')
    const dialog = await dialogNamed('worktime.detail.title')
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
    await user.click(within(dialog).getAllByRole('button', { name: t('common.overlay.close') }).at(-1)!)
    await waitFor(() => expect(screen.getByTestId('address')).toBeEmptyDOMElement())
  })
})

it('tells a Nexotec account that there is nothing here, and asks the API nothing', async () => {
  const backend = install({ staff: true })
  open()
  expect(await screen.findByText(t('worktime.notForStaff'))).toBeInTheDocument()
  expect(backend.callsTo(/worktime/, 'GET')).toHaveLength(0)
})
