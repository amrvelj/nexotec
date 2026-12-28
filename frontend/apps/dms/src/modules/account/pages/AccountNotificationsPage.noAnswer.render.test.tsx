// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NoAnswerError } from '../../../api/client'
import i18n from '../../../i18n'
import { installFakeBackend } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { AccountNotificationsPage } from './AccountNotificationsPage'

// KAN-1719: a change nobody answered may be saved, so the page never says that it failed.

const { enable } = vi.hoisted(() => ({ enable: vi.fn() }))
vi.mock('../../../shared/webPush', async (original) => ({
  ...(await original<typeof import('../../../shared/webPush')>()),
  pushSupported: () => true,
  deviceSubscribed: () => Promise.resolve(false),
  enablePushOnThisDevice: enable,
}))

describe('push on this device', () => {
  it('says that it may be on when the server did not answer', async () => {
    const user = userEvent.setup()
    vi.stubGlobal('Notification', { permission: 'granted' })
    enable.mockRejectedValue(new NoAnswerError(true))
    installFakeBackend([
      { method: 'GET', match: /\/me\/notification-preferences$/, handler: () => ({ items: [] }) },
      { method: 'GET', match: /\/me\/push\/config$/, handler: () => ({ available: true, vapidPublicKey: 'BKey' }) },
    ])
    renderWithProviders(<AccountNotificationsPage />)

    await user.click(await screen.findByRole('button', { name: i18n.t('notifications.device.enable') }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('common.noAnswer.write'))
    expect(alert).not.toHaveTextContent(i18n.t('notifications.device.failed'))
    vi.unstubAllGlobals()
  })
})
