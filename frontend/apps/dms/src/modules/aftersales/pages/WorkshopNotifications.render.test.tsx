// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { NotificationRead } from '../../../api/types'
import { WorkshopMyDayPage } from './WorkshopMyDayPage'
import { WorkshopNotificationsPage } from './WorkshopNotificationsPage'
import { myDay, technicianSession } from '../test/workshopFixtures'

// KAN-1179: on the technician's phone, ☰ → «Benachrichtigungen» opened the desk inbox
// (`/notifications`, the desk shell squeezed to 390 px) with nothing leading back to
// «Meine Arbeiten». It now opens the same inbox inside the phone shell, with the back control.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const NOTE: NotificationRead = {
  id: 'n-1',
  eventCode: 'security.new_device_login',
  family: 'security',
  titleKey: 'notifications.events.newDeviceLogin.title',
  bodyKey: 'notifications.events.newDeviceLogin.body',
  params: {},
  subjectType: 'user',
  subjectId: 'user-1',
  link: '/account/security',
  createdAt: '2026-12-15T08:00:00Z',
  deliveredAt: '2026-12-15T08:00:00Z',
  readAt: null,
}

const routes: FakeRoute[] = [
  { method: 'GET', match: /\/auth\/me$/, handler: () => technicianSession },
  { method: 'GET', match: /\/technician\/today$/, handler: () => myDay({ jobs: [] }) },
  { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [NOTE], nextCursor: null }) },
]

function renderPhone(route: string) {
  installFakeBackend(routes)
  return renderWithProviders(
    <Routes>
      <Route path="/workshop" element={<WorkshopMyDayPage />} />
      <Route path="/workshop/notifications" element={<WorkshopNotificationsPage />} />
      {/* The desk inbox: the phone menu must never land here. */}
      <Route path="/notifications" element={<p data-testid="desk-inbox">desk</p>} />
    </Routes>,
    { route },
  )
}

describe('the technician\'s notifications on the phone (KAN-1179)', () => {
  it('opens from the phone menu inside the phone shell, not the desk inbox', async () => {
    const user = userEvent.setup()
    renderPhone('/workshop')
    await screen.findByRole('heading', { level: 1, name: t('workshop.title') })

    await user.click(screen.getByRole('button', { name: t('shell.phoneMenu.open') }))
    await user.click(await screen.findByRole('menuitem', { name: t('workshop.menu.notifications') }))

    expect(await screen.findByRole('heading', { level: 1, name: t('notifications.title') })).toBeInTheDocument()
    expect(screen.queryByTestId('desk-inbox')).not.toBeInTheDocument()
    const shell = screen.getByTestId('phone-shell')
    expect(within(shell).getByText(t('notifications.events.newDeviceLogin.title'))).toBeInTheDocument()
  })

  it('leads back to «Meine Arbeiten»', async () => {
    const user = userEvent.setup()
    renderPhone('/workshop/notifications')
    await screen.findByText(t('notifications.events.newDeviceLogin.title'))

    await user.click(screen.getByRole('button', { name: t('workshop.back') }))

    expect(await screen.findByRole('heading', { level: 1, name: t('workshop.title') })).toBeInTheDocument()
  })

  it('puts an entry\'s actions under its text, so the body is not squeezed beside them', async () => {
    renderPhone('/workshop/notifications')
    await screen.findByText(t('notifications.events.newDeviceLogin.title'))

    const entry = screen.getByTestId('notification-entry')
    expect(entry.style.getPropertyValue('--group-wrap')).toBe('wrap')
    // The desk's own heading is not drawn twice: the shell's title is the one heading.
    expect(screen.getAllByRole('heading', { name: t('notifications.title') })).toHaveLength(1)
  })
})
