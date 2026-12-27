// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DealershipRead } from '../../../../api/types'
import i18n from '../../../../i18n'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { AgeingAlertsSection } from './AgeingAlertsSection'
import { parseAgeingDays } from './ageingDays'

// KAN-1628 (FR-I-14, A-RULE-0): the ageing hints are read and set in Verwaltung — the default
// 30/60/90 when nothing is set, own days, or «Keine Hinweise» — and the API's refusal is said.

const PATCHED = /\/dealerships\/dealership-1$/
const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const dealership = (thresholds: number[] | null) =>
  ({ id: 'dealership-1', ageingAlertThresholds: thresholds, version: 4 }) as unknown as DealershipRead

function render(thresholds: number[] | null, handler?: (req: { body: unknown }) => unknown) {
  const backend = installFakeBackend([
    {
      method: 'PATCH',
      match: PATCHED,
      handler: handler ?? ((req) => ({ ...dealership(thresholds), ...(req.body as object), version: 5 })),
    },
  ])
  renderWithProviders(<AgeingAlertsSection dealership={dealership(thresholds)} />)
  const user = userEvent.setup()
  return {
    backend,
    user,
    save: () => user.click(screen.getByRole('button', { name: t('common.save') })),
    choice: (key: 'default' | 'own' | 'none') =>
      screen.getByRole('radio', { name: t(`business.ageingAlerts.${key}`, { list: '30, 60, 90' }) }),
    days: () => screen.getByRole('textbox', { name: (n) => n.startsWith(t('business.ageingAlerts.days')) }),
  }
}

describe('AgeingAlertsSection (KAN-1628)', () => {
  it('shows the default 30, 60 and 90 days when the Betrieb set none', () => {
    const { choice } = render(null)
    expect(choice('default')).toBeChecked()
    expect(screen.getByText(t('business.ageingAlerts.default', { list: '30, 60, 90' }))).toBeInTheDocument()
  })

  it('saves own days ascending', async () => {
    const { backend, user, save, choice, days } = render(null)
    await user.click(choice('own'))
    await user.clear(days())
    await user.type(days(), '45, 14 90')
    await save()
    await waitFor(() => expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(1))
    const call = backend.callsTo(PATCHED, 'PATCH')[0]
    expect(call.body).toEqual({ ageingAlertThresholds: [14, 45, 90] })
    expect(call.headers.get('If-Match')).toBe('4')
  })

  it('«Keine Hinweise» sends an empty list, and the default sends null', async () => {
    const own = render([20, 40])
    expect(own.choice('own')).toBeChecked()
    expect(own.days()).toHaveValue('20, 40')
    await own.user.click(own.choice('none'))
    expect(screen.getByText(t('business.ageingAlerts.noneNote'))).toBeInTheDocument()
    await own.save()
    await waitFor(() => expect(own.backend.callsTo(PATCHED, 'PATCH')).toHaveLength(1))
    expect(own.backend.callsTo(PATCHED, 'PATCH')[0].body).toEqual({ ageingAlertThresholds: [] })

    await own.user.click(own.choice('default'))
    await own.save()
    await waitFor(() => expect(own.backend.callsTo(PATCHED, 'PATCH')).toHaveLength(2))
    expect(own.backend.callsTo(PATCHED, 'PATCH')[1].body).toEqual({ ageingAlertThresholds: null })
  })

  it('a day below 1 or named twice is said at the field and nothing is sent', async () => {
    const { backend, user, save, choice, days } = render(null)
    await user.click(choice('own'))
    await user.clear(days())
    await user.type(days(), '30, 0')
    await save()
    expect(await screen.findAllByText(t('business.ageingAlerts.problems.invalid'))).not.toHaveLength(0)
    await user.clear(days())
    await user.type(days(), '30, 30')
    await save()
    expect(await screen.findAllByText(t('business.ageingAlerts.problems.repeated'))).not.toHaveLength(0)
    expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(0)
  })

  it('says the API refusal in the UI language', async () => {
    const { user, save, choice, days } = render(null, () =>
      status(422, {
        error: {
          code: 'unprocessable_entity',
          message: 'Each ageing alert threshold is named once.',
          details: { reason: 'ageing_alert_threshold_repeated', field: 'ageingAlertThresholds' },
        },
      }),
    )
    await user.click(choice('own'))
    await user.clear(days())
    await user.type(days(), '15')
    await save()
    expect(await screen.findByRole('alert')).toHaveTextContent(t('apiRefusal.reasons.ageing_alert_threshold_repeated'))
  })
})

describe('parseAgeingDays', () => {
  it('reads commas, semicolons and spaces, and names what is wrong', () => {
    expect(parseAgeingDays('90; 30 ,60')).toEqual({ days: [30, 60, 90] })
    expect(parseAgeingDays('  ')).toEqual({ problem: 'empty' })
    expect(parseAgeingDays('30, -1')).toEqual({ problem: 'invalid' })
    expect(parseAgeingDays('2.5')).toEqual({ problem: 'invalid' })
    expect(parseAgeingDays('7, 7')).toEqual({ problem: 'repeated' })
  })
})
