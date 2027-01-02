// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { NotificationPreferenceRead, NotificationRead } from '../../../api/types'
import { NotificationsPage } from './NotificationsPage'
import { AccountLayout } from './AccountLayout'
import { AccountNotificationsPage } from './AccountNotificationsPage'
import { notificationBody, useUnreadNotificationCount } from '../../../shared/useNotifications'
import i18n from '../../../i18n'

// KAN-216 — the inbox (FR-A-50: every notification, read/unread, a link to
// its subject) and the preferences in My account (FR-A-48: the user decides,
// security is locked), rendered from the bundles in the UI language.

function notification(overrides: Partial<NotificationRead>): NotificationRead {
  return {
    id: 'n-1',
    eventCode: 'security.new_device_login',
    family: 'security',
    titleKey: 'notifications.events.newDeviceLogin.title',
    bodyKey: 'notifications.events.newDeviceLogin.body',
    params: {},
    subjectType: 'user',
    subjectId: 'user-1',
    link: '/account/security',
    createdAt: '2026-10-31T08:00:00Z',
    deliveredAt: '2026-10-31T08:00:00Z',
    readAt: null,
    ...overrides,
  }
}

const UNREAD = notification({ id: 'n-1' })
const RECOVERY = notification({
  id: 'n-2',
  eventCode: 'security.platform_recovery_action',
  titleKey: 'notifications.events.platformRecoveryAction.title',
  bodyKey: 'notifications.events.platformRecoveryAction.body',
  params: { action: 'mfaReset' },
  readAt: '2026-10-31T09:00:00Z',
})

function Location() {
  return <div data-testid="location">{useLocation().pathname}</div>
}

function renderInbox(routes: FakeRoute[], route = '/notifications') {
  const backend = installFakeBackend(routes)
  renderWithProviders(
    <Routes>
      <Route path="/notifications" element={<NotificationsPage />} />
      <Route path="/account/security" element={<Location />} />
    </Routes>,
    { route },
  )
  return backend
}

describe('the inbox (KAN-216)', () => {
  it('lists each notification in the UI language, the unread one marked', async () => {
    renderInbox([
      { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [UNREAD, RECOVERY], nextCursor: null }) },
    ])
    const unread = await screen.findByRole('listitem', { name: 'Anmeldung von einem neuen Gerät' })
    expect(within(unread).getByText('Ungelesen')).toBeInTheDocument()
    expect(within(unread).getByRole('button', { name: 'Als gelesen markieren' })).toBeInTheDocument()
    const recovery = screen.getByRole('listitem', { name: 'Wiederherstellung durch den Nexotec-Support' })
    // The recovery action is a code the bundle names — never the stated reason.
    expect(
      within(recovery).getByText(
        'Der Nexotec-Support hat an Ihrem Konto eine Wiederherstellung vorgenommen: zweiter Faktor zurückgesetzt.',
      ),
    ).toBeInTheDocument()
    expect(within(recovery).queryByText('Ungelesen')).not.toBeInTheDocument()
    expect(within(recovery).getByRole('button', { name: 'Als ungelesen markieren' })).toBeInTheDocument()
    expect(screen.getByText('Benachrichtigungen bleiben 90 Tage erhalten.')).toBeInTheDocument()
  })

  it('names the regressed checklist item and the expiring provider (KAN-214, KAN-222)', async () => {
    const regressed = notification({
      id: 'n-3',
      eventCode: 'administration.checklist_item_regressed',
      family: 'administration',
      titleKey: 'notifications.events.checklistItemRegressed.title',
      bodyKey: 'notifications.events.checklistItemRegressed.body',
      params: { item: 'bank_account' },
      link: '/administration/bank-accounts',
    })
    const expiring = notification({
      id: 'n-4',
      eventCode: 'administration.integration_expiring',
      family: 'administration',
      titleKey: 'notifications.events.integrationExpiring.title',
      bodyKey: 'notifications.events.integrationExpiring.body',
      params: { days: 14, provider: 'AutoScout24' },
      link: '/administration/advanced/integrations',
    })
    renderInbox([
      { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [regressed, expiring], nextCursor: null }) },
    ])
    expect(
      await screen.findByText('Der Punkt «Bankkonto» der Einrichtungs-Checkliste ist nicht erfüllt.'),
    ).toBeInTheDocument()
    expect(screen.getByText(/Der Zugang für AutoScout24 läuft in 14 Tagen ab\./)).toBeInTheDocument()
  })

  it('names the car that stands long, its days and the threshold, in every language (KAN-926)', async () => {
    const ageing = notification({
      id: 'n-926',
      eventCode: 'administration.stock_ageing',
      family: 'administration',
      titleKey: 'notifications.events.stockAgeing.title',
      bodyKey: 'notifications.events.stockAgeing.body',
      params: { vehicle: 'VW Golf VIII «R»', stockNumber: 'S-000123', days: 61, threshold: 60 },
      link: '/stock/item-1',
    })
    const expected: Record<string, [string, string]> = {
      de: [
        'Ein Fahrzeug steht lange an Lager',
        'VW Golf VIII «R» (Lagernummer S-000123) steht seit 61 Tagen an Lager und hat damit die Schwelle von 60 Tagen erreicht. Prüfen Sie, ob der Preis noch stimmt.',
      ],
      fr: [
        'Un véhicule est en stock depuis longtemps',
        'VW Golf VIII «R» (numéro de stock S-000123) est en stock depuis 61 jours et a ainsi atteint le seuil de 60 jours. Vérifiez si le prix est toujours adapté.',
      ],
      it: [
        'Un veicolo è a magazzino da molto tempo',
        'VW Golf VIII «R» (numero di magazzino S-000123) è a magazzino da 61 giorni e ha così raggiunto la soglia di 60 giorni. Verifichi se il prezzo è ancora adeguato.',
      ],
      en: [
        'A vehicle has been in stock for a long time',
        'VW Golf VIII «R» (stock number S-000123) has been in stock for 61 days and has reached the threshold of 60 days. Check whether the price is still right.',
      ],
    }
    renderInbox([
      { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [ageing], nextCursor: null }) },
    ])
    try {
      for (const [language, [title, body]] of Object.entries(expected)) {
        await act(() => i18n.changeLanguage(language))
        expect(await screen.findByText(title)).toBeInTheDocument()
        expect(screen.getByText(body)).toBeInTheDocument()
      }
    } finally {
      await act(() => i18n.changeLanguage('de'))
    }
  })

  it('says an action is blocked only when the item blocks one, and names a setting by its label (KAN-805)', async () => {
    i18n.addResource('de', 'translation', 'settings.keys.testarea.wait_minutes.label', 'Wartezeit')
    const blocked = notification({
      id: 'n-5',
      eventCode: 'administration.checklist_item_regressed',
      family: 'administration',
      titleKey: 'notifications.events.checklistItemRegressed.title',
      bodyKey: 'notifications.events.checklistItemRegressed.body',
      params: { item: 'bank_account', blocks: 'invoice_issue' },
      link: '/administration/bank-accounts',
    })
    const setting = notification({
      id: 'n-6',
      eventCode: 'administration.checklist_item_regressed',
      family: 'administration',
      titleKey: 'notifications.events.checklistItemRegressed.title',
      bodyKey: 'notifications.events.checklistItemRegressed.body',
      params: { item: 'testarea.wait_minutes' },
      link: '/administration/settings/testarea',
    })
    renderInbox([
      { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [blocked, setting], nextCursor: null }) },
    ])
    expect(
      await screen.findByText(
        'Der Punkt «Bankkonto» der Einrichtungs-Checkliste ist nicht erfüllt. Bis er erledigt ist, sind Rechnungen gesperrt.',
      ),
    ).toBeInTheDocument()
    // Anto, 2026-11-24: a setting item blocking nothing only tells.
    expect(screen.getByText('Der Punkt «Wartezeit» der Einrichtungs-Checkliste ist nicht erfüllt.')).toBeInTheDocument()
    expect(screen.getAllByText('Ein Punkt der Einrichtung ist offen')).toHaveLength(2)
  })

  it('names the blocked action in the UI language, and says it in general words for a code it does not know (KAN-830)', async () => {
    await i18n.changeLanguage('fr')
    const publishing = notification({
      id: 'n-7',
      eventCode: 'administration.checklist_item_regressed',
      family: 'administration',
      titleKey: 'notifications.events.checklistItemRegressed.title',
      bodyKey: 'notifications.events.checklistItemRegressed.body',
      params: { item: 'bank_account', blocks: 'marketplace_publishing' },
      link: '/administration/bank-accounts',
    })
    const unknown = notification({
      id: 'n-8',
      eventCode: 'administration.checklist_item_regressed',
      family: 'administration',
      titleKey: 'notifications.events.checklistItemRegressed.title',
      bodyKey: 'notifications.events.checklistItemRegressed.body',
      params: { item: 'bank_account', blocks: 'a_code_from_a_newer_server' },
      link: '/administration/bank-accounts',
    })
    try {
      renderInbox([
        { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [publishing, unknown], nextCursor: null }) },
      ])
      const item = i18n.t('setup.items.bank_account.title')
      expect(
        await screen.findByText(
          i18n.t('notifications.events.checklistItemRegressed.body_blocked', {
            item,
            blocked: i18n.t('notifications.events.checklistItemRegressed.blockedSentence.marketplace_publishing'),
          }),
        ),
      ).toBeInTheDocument()
      expect(
        screen.getByText(
          i18n.t('notifications.events.checklistItemRegressed.body_blocked', {
            item,
            blocked: i18n.t('notifications.events.checklistItemRegressed.blockedSentence.other'),
          }),
        ),
      ).toBeInTheDocument()
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  it('KAN-866: the advisor reads why the planner bookings went, worded per cause', async () => {
    const released = (id: string, cause: string) =>
      notification({
        id,
        eventCode: 'assignment.workshop_bookings_released',
        family: 'assignment',
        titleKey: 'notifications.events.workshopBookingsReleased.title',
        bodyKey: 'notifications.events.workshopBookingsReleased.body',
        params: { orderNumber: 'WA-2026-0406', jobName: 'Bremsen vorne', cause, count: 2 },
        link: '/aftersales/orders/order-1',
      })
    renderInbox([
      {
        method: 'GET',
        match: /\/me\/notifications$/,
        handler: () => ({ items: [released('n-7', 'job_declined'), released('n-8', 'job_stopped')], nextCursor: null }),
      },
    ])

    expect(
      await screen.findByText(
        'Auf Ihrem Auftrag WA-2026-0406 wurde die Gruppe «Bremsen vorne» abgelehnt. Die Planeinträge der Gruppe, die noch nicht begonnen hatten, wurden freigegeben (2).',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/wurde die Gruppe «Bremsen vorne» gestoppt\./)).toBeInTheDocument()
    expect(screen.getAllByText('Planeinträge freigegeben')).toHaveLength(2)
  })

  it('KAN-1873: an absence is worded per occasion, with its days, and never says which kind', async () => {
    const about = (id: string, key: string, params: Record<string, string | boolean>) =>
      notification({
        id,
        eventCode: `assignment.absence_${key.toLowerCase()}`,
        family: 'assignment',
        titleKey: `notifications.events.absence${key}.title`,
        bodyKey: `notifications.events.absence${key}.body`,
        params: { firstDay: '06.05.2027', lastDay: '07.05.2027', weekly: false, ...params },
        link: '/time?absence=absence-1',
      })
    const marco = { personLabel: 'Marco Rossi' }
    const sandra = { actorName: 'Sandra Meier' }
    renderInbox([
      {
        method: 'GET',
        match: /\/me\/notifications$/,
        handler: () => ({
          items: [
            about('a-1', 'Requested', { ...marco, occasion: 'requested' }),
            about('a-2', 'Requested', { ...marco, occasion: 'cancellation_requested' }),
            about('a-3', 'Reported', { ...marco, occasion: 'reported', lastDay: '06.05.2027' }),
            about('a-4', 'Approved', { ...sandra, occasion: 'approved' }),
            about('a-5', 'Refused', { ...sandra, occasion: 'change_refused' }),
            about('a-6', 'Changed', { ...sandra, occasion: 'entered', weekly: true }),
          ],
          nextCursor: null,
        }),
      },
    ])

    for (const text of [
      'Marco Rossi beantragt eine Absenz vom 06.05.2027 bis 07.05.2027. Bewilligen Sie sie oder lehnen Sie sie ab.',
      'Marco Rossi möchte die bewilligte Absenz vom 06.05.2027 bis 07.05.2027 absagen. Bewilligen Sie die Absage oder lehnen Sie sie ab.',
      'Marco Rossi hat eine Absenz am 06.05.2027 gemeldet. Sie braucht keine Bewilligung.',
      'Sandra Meier hat Ihre Absenz vom 06.05.2027 bis 07.05.2027 bewilligt.',
      'Sandra Meier hat Ihre Änderung abgelehnt. Ihre Absenz vom 06.05.2027 bis 07.05.2027 bleibt, wie sie ist. Den Grund sehen Sie bei der Absenz.',
      'Sandra Meier hat für Sie eine Absenz jede Woche vom 06.05.2027 bis 07.05.2027 eingetragen.',
    ]) {
      expect(await screen.findByText(text)).toBeInTheDocument()
    }
    expect(screen.getByText('Ihr Absenzantrag ist bewilligt')).toBeInTheDocument()
  })

  it.each(['de', 'fr', 'it', 'en'])('KAN-1873: every occasion of an absence has its own sentence in %s', async (language) => {
    await i18n.changeLanguage(language)
    const t = i18n.getFixedT(language)
    expect(i18n.exists('notifications.absencePeriod.day', { lng: language, fallbackLng: [] })).toBe(true)
    const occasions = {
      Requested: ['requested', 'change_requested', 'cancellation_requested'],
      Reported: ['reported'],
      Approved: ['approved', 'change_approved', 'cancellation_approved'],
      Refused: ['refused', 'change_refused', 'cancellation_refused'],
      Changed: ['entered', 'changed', 'cancelled'],
    }
    const said = Object.entries(occasions).flatMap(([key, words]) =>
      words.map((occasion) =>
        notificationBody(
          t,
          notification({
            eventCode: `assignment.absence_${key.toLowerCase()}`,
            bodyKey: `notifications.events.absence${key}.body`,
            params: {
              occasion,
              firstDay: '06.05.2027',
              lastDay: '07.05.2027',
              weekly: false,
              ...(key === 'Requested' || key === 'Reported' ? { personLabel: 'WHO' } : { actorName: 'WHO' }),
            },
          }),
        ),
      ),
    )
    expect(new Set(said).size).toBe(13)
    await i18n.changeLanguage('de')
    for (const text of said) {
      expect(text).toMatch(/WHO.*06\.05\.2027.*07\.05\.2027/)
      expect(text).not.toContain('{{')
    }
  })

  it.each([
    ['de', 'Sandra Meier hat Ihre Arbeitszeit vom 04.01.2027 korrigiert.', 'Sandra Meier hat für den 04.01.2027 Arbeitszeit für Sie nachgetragen.', 'Sandra Meier hat bei Ihrer Arbeitszeit vom 04.01.2027 eine Pause geändert.'],
    ['fr', 'Sandra Meier a corrigé votre temps de travail du 04.01.2027.', 'Sandra Meier a ajouté pour vous du temps de travail pour le 04.01.2027.', 'Sandra Meier a modifié une pause dans votre temps de travail du 04.01.2027.'],
    ['it', 'Sandra Meier ha corretto il suo tempo di lavoro del 04.01.2027.', 'Sandra Meier ha aggiunto per lei tempo di lavoro per il 04.01.2027.', 'Sandra Meier ha modificato una pausa nel suo tempo di lavoro del 04.01.2027.'],
    ['en', 'Sandra Meier corrected your working time of 04.01.2027.', 'Sandra Meier added working time for you for 04.01.2027.', 'Sandra Meier changed a break in your working time of 04.01.2027.'],
  ])('KAN-1876, KAN-1878: a corrected, an added working time and a marked break are worded apart in %s', async (language, corrected, added, marked) => {
    await i18n.changeLanguage(language)
    const said = (kind: string) =>
      notificationBody(
        i18n.getFixedT(language),
        notification({
          eventCode: 'assignment.worktime_corrected',
          bodyKey: 'notifications.events.worktimeCorrected.body',
          params: { kind, day: '04.01.2027', actorName: 'Sandra Meier' },
        }),
      )
    const texts = [said('times'), said('added'), said('a_kind_from_a_newer_server'), said('break')]
    await i18n.changeLanguage('de')
    expect(texts[0].startsWith(corrected)).toBe(true)
    expect(texts[1].startsWith(added)).toBe(true)
    expect(texts[2]).toBe(texts[0])
    expect(texts[3].startsWith(marked)).toBe(true)
  })

  it('KAN-1121: a technician told about an addition job reads «Ergänzung n: <name>», the accepted job its name', async () => {
    const stopped = (id: string, params: Record<string, string | number>) =>
      notification({
        id,
        eventCode: 'assignment.workshop_job_stopped',
        family: 'assignment',
        titleKey: 'notifications.events.workshopJobStopped.title',
        bodyKey: 'notifications.events.workshopJobStopped.body',
        params: { orderNumber: 'WA-2026-0406', jobName: 'Bremsen vorne', ...params },
        link: '/workshop/jobs/job-1',
      })
    const done = notification({
      id: 'n-11',
      eventCode: 'assignment.workshop_position_done',
      family: 'assignment',
      titleKey: 'notifications.events.workshopPositionDone.title',
      bodyKey: 'notifications.events.workshopPositionDone.body',
      params: { orderNumber: 'WA-2026-0406', jobName: 'Bremsen vorne', jobAdditionNumber: 1, positionText: 'Scheiben' },
      link: '/workshop/jobs/job-2',
    })
    renderInbox([
      {
        method: 'GET',
        match: /\/me\/notifications$/,
        // n-9: the addition; n-10: the accepted job (no number, as one stored before KAN-1121 reads).
        handler: () => ({ items: [stopped('n-9', { jobAdditionNumber: 2 }), stopped('n-10', {}), done], nextCursor: null }),
      },
    ])

    expect(
      await screen.findByText(
        'Die Gruppe «Ergänzung 2: Bremsen vorne» auf dem Auftrag WA-2026-0406 wurde gestoppt. Sie sind nicht mehr darauf gestempelt – arbeiten Sie nicht weiter an dieser Gruppe.',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        'Die Gruppe «Bremsen vorne» auf dem Auftrag WA-2026-0406 wurde gestoppt. Sie sind nicht mehr darauf gestempelt – arbeiten Sie nicht weiter an dieser Gruppe.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/der Gruppe «Ergänzung 1: Bremsen vorne» auf dem Auftrag WA-2026-0406/)).toBeInTheDocument()
  })

  it('marks one read, one unread again, and all read', async () => {
    const user = userEvent.setup()
    const backend = renderInbox([
      { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [UNREAD, RECOVERY], nextCursor: null }) },
      { method: 'PATCH', match: /\/me\/notifications\/n-\d$/, handler: (req) => ({ ...UNREAD, ...(req.body as object) }) },
      { method: 'POST', match: /\/me\/notifications\/read-all$/, handler: () => ({ marked: 1 }) },
    ])
    const unread = await screen.findByRole('listitem', { name: 'Anmeldung von einem neuen Gerät' })
    await user.click(within(unread).getByRole('button', { name: 'Als gelesen markieren' }))
    await waitFor(() => expect(backend.callsTo(/\/me\/notifications\/n-1$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/me\/notifications\/n-1$/, 'PATCH')[0].body).toEqual({ read: true })

    const recovery = screen.getByRole('listitem', { name: 'Wiederherstellung durch den Nexotec-Support' })
    await user.click(within(recovery).getByRole('button', { name: 'Als ungelesen markieren' }))
    await waitFor(() => expect(backend.callsTo(/\/me\/notifications\/n-2$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/me\/notifications\/n-2$/, 'PATCH')[0].body).toEqual({ read: false })

    await user.click(screen.getByRole('button', { name: 'Alle als gelesen markieren' }))
    await waitFor(() => expect(backend.callsTo(/\/me\/notifications\/read-all$/, 'POST')).toHaveLength(1))
  })

  it('opening one marks it read and goes to its subject', async () => {
    const user = userEvent.setup()
    const backend = renderInbox([
      { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [UNREAD], nextCursor: null }) },
      { method: 'PATCH', match: /\/me\/notifications\/n-1$/, handler: () => ({ ...UNREAD, readAt: '2026-10-31T10:00:00Z' }) },
    ])
    const item = await screen.findByRole('listitem', { name: 'Anmeldung von einem neuen Gerät' })
    await user.click(within(item).getByRole('button', { name: 'Öffnen' }))
    expect(await screen.findByTestId('location')).toHaveTextContent('/account/security')
    await waitFor(() => expect(backend.callsTo(/\/me\/notifications\/n-1$/, 'PATCH')).toHaveLength(1))
  })

  it('the unread filter is in the URL and asks the API for unread ones only', async () => {
    const backend = renderInbox(
      [{ method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [], nextCursor: null }) }],
      '/notifications?filter=unread',
    )
    expect(await screen.findByText('Keine ungelesenen Benachrichtigungen.')).toBeInTheDocument()
    expect(backend.callsTo(/\/me\/notifications$/)[0].params.get('unread')).toBe('true')
  })

  it('says what will appear when the inbox is empty', async () => {
    renderInbox([{ method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [], nextCursor: null }) }])
    expect(await screen.findByText('Keine Benachrichtigungen')).toBeInTheDocument()
  })

  it('loads the next page with the cursor', async () => {
    const user = userEvent.setup()
    const backend = renderInbox([
      {
        method: 'GET',
        match: /\/me\/notifications$/,
        handler: (req) =>
          req.params.get('cursor')
            ? { items: [RECOVERY], nextCursor: null }
            : { items: [UNREAD], nextCursor: 'c-1' },
      },
    ])
    await user.click(await screen.findByRole('button', { name: 'Weitere laden' }))
    expect(await screen.findByRole('listitem', { name: 'Wiederherstellung durch den Nexotec-Support' })).toBeInTheDocument()
    expect(backend.callsTo(/\/me\/notifications$/)[1].params.get('cursor')).toBe('c-1')
  })
})

const PREFERENCES: NotificationPreferenceRead[] = [
  { family: 'security', timing: 'immediate', inApp: true, push: true, switchable: false, hasEvents: true, version: 0 },
  { family: 'administration', timing: 'immediate', inApp: true, push: true, switchable: true, hasEvents: true, version: 0 },
  { family: 'assignment', timing: 'immediate', inApp: true, push: true, switchable: true, hasEvents: true, version: 0 },
]

function renderPreferences(routes: FakeRoute[]) {
  // The test's own routes first: the first match wins.
  const backend = installFakeBackend([
    ...routes,
    { method: 'GET', match: /\/me\/notification-preferences$/, handler: () => ({ items: PREFERENCES }) },
    { method: 'GET', match: /\/me\/push\/config$/, handler: () => ({ available: false, vapidPublicKey: null }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/account" element={<AccountLayout />}>
        <Route path="notifications" element={<AccountNotificationsPage />} />
      </Route>
    </Routes>,
    { route: '/account/notifications' },
  )
  return backend
}

describe('notification preferences in My account (KAN-216)', () => {
  it('is its own tab of My account', async () => {
    renderPreferences([])
    expect(await screen.findByRole('tab', { name: 'Benachrichtigungen' })).toHaveAttribute('aria-selected', 'true')
  })

  it('locks the security family: always immediate, push on, not switchable', async () => {
    renderPreferences([])
    const timing = await screen.findByRole('textbox', { name: 'Zustellung – Sicherheit' })
    expect(timing).toBeDisabled()
    expect(timing).toHaveValue('Sofort')
    expect(screen.getByRole('switch', { name: 'Push – Sicherheit' })).toBeDisabled()
    expect(
      screen.getByText(
        'Sicherheitsmeldungen kommen immer sofort, im Posteingang und als Push, und lassen sich nicht abschalten.',
      ),
    ).toBeInTheDocument()
    // KAN-864: every family has an event since KAN-861, so no «nothing raised yet» hint is left to show.
    expect(screen.queryByText('Noch keine Meldungen dieser Art.')).not.toBeInTheDocument()
  })

  it('saves a family with If-Match on the version it read', async () => {
    const user = userEvent.setup()
    const backend = renderPreferences([
      {
        method: 'PUT',
        match: /\/me\/notification-preferences\/administration$/,
        handler: (req) => ({ ...PREFERENCES[1], ...(req.body as object), version: 1 }),
      },
    ])
    await user.click(await screen.findByRole('switch', { name: 'Push – Verwaltung' }))
    await waitFor(() => expect(backend.callsTo(/administration$/, 'PUT')).toHaveLength(1))
    const call = backend.callsTo(/administration$/, 'PUT')[0]
    expect(call.headers.get('If-Match')).toBe('0')
    expect(call.body).toEqual({ timing: 'immediate', inApp: true, push: false })
  })

  it('says when push is not set up on this installation', async () => {
    renderPreferences([])
    expect(await screen.findByText('Push ist auf dieser Installation noch nicht eingerichtet.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Push auf diesem Gerät aktivieren' })).not.toBeInTheDocument()
  })

  it('says when this browser cannot push, once the platform can', async () => {
    renderPreferences([
      { method: 'GET', match: /\/me\/push\/config$/, handler: () => ({ available: true, vapidPublicKey: 'BKey' }) },
    ])
    // jsdom has no service worker or PushManager.
    expect(await screen.findByText('Dieser Browser unterstützt keine Push-Benachrichtigungen.')).toBeInTheDocument()
  })
})

function BellCount() {
  const unread = useUnreadNotificationCount(true)
  return <div data-testid="count">{unread.data?.count ?? '-'}</div>
}

describe('the bell (KAN-216)', () => {
  it('polls as a background request, so an unattended tab still idles out (FR-AU-19)', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/me\/notifications\/unread-count$/, handler: () => ({ count: 2 }) },
    ])
    renderWithProviders(<BellCount />)
    await waitFor(() => expect(screen.getByTestId('count')).toHaveTextContent('2'))
    expect(backend.callsTo(/unread-count$/)[0].headers.get('X-DMS-Background')).toBe('poll')
  })
})
