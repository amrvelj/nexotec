// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen } from '@testing-library/react'
import i18n from '../i18n'
import { ApiError } from '../api/client'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_READABLE_MODULES, BETRIEBS_ADMIN_SESSION, installFakeBackend } from '../test/fakeBackend'
import { ReservedCarRefusal } from './ReservedCarRefusal'

// KAN-1588 (Anto, 24.12.2026): a contract on a car another contract holds is refused with that
// contract's number, a link for a role that reads contracts.

const HOLDER = { reservedByContractId: 'k7', reservedByContractNumber: 'V-000007' }
const refusal = (details: Record<string, unknown>) => new ApiError(409, 'conflict', 'x', details)
const REOPEN = 'contractDetail.errors.reopenReserved'

function show(details: Record<string, unknown>, { reads = true, reservedKey }: { reads?: boolean; reservedKey?: string } = {}) {
  installFakeBackend([
    {
      ...BETRIEBS_ADMIN_SESSION,
      handler: (req) => ({
        ...(BETRIEBS_ADMIN_SESSION.handler(req) as object),
        readableModules: ALL_READABLE_MODULES.filter(({ module }) => reads || module !== 'sales'),
      }),
    },
  ])
  renderWithProviders(
    <p data-testid="refusal">
      <ReservedCarRefusal error={refusal(details)} fallbackKey="offerDetail.errors.createContractFailed" reservedKey={reservedKey} />
    </p>,
  )
  return screen.findByTestId('refusal')
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('ReservedCarRefusal', () => {
  it('names the contract that holds the car, as a link to it', async () => {
    const said = await show({ reason: 'vehicle_reserved', ...HOLDER })
    const link = await screen.findByRole('link', { name: 'V-000007' })
    expect(link).toHaveAttribute('href', '/sales/contracts/k7')
    expect(said).toHaveTextContent('Dieses Fahrzeug ist reserviert (Vertrag V-000007). Ein zweiter Vertrag ist nicht möglich.')
  })

  it('names it without a link for a role that reads no contracts', async () => {
    const said = await show({ reason: 'vehicle_reserved', ...HOLDER }, { reads: false })
    expect(said).toHaveTextContent('(Vertrag V-000007)')
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('says it without a number where none is known', async () => {
    const said = await show({ reason: 'vehicle_reserved', reservedByContractId: 'k7', reservedByContractNumber: null })
    expect(said).toHaveTextContent(i18n.t('apiRefusal.reasons.vehicle_reserved_unnamed'))
    expect(said).not.toHaveTextContent('Vertrag V-')
  })

  it.each(['de', 'fr', 'it', 'en'])('says for a contract that cannot be reopened what cannot be done (%s)', async (language) => {
    await i18n.changeLanguage(language)
    const said = await show({ reason: 'vehicle_reserved', ...HOLDER }, { reservedKey: REOPEN })
    expect(await screen.findByRole('link', { name: 'V-000007' })).toBeInTheDocument()
    expect(said).toHaveTextContent(i18n.t(REOPEN, { contractNumber: 'V-000007' }))
    cleanup()
    const unnamed = await show({ reason: 'vehicle_reserved' }, { reservedKey: REOPEN })
    expect(unnamed).toHaveTextContent(i18n.t(`${REOPEN}_unnamed`))
  })

  it('says every other refusal as anywhere else', async () => {
    expect(await show({ reason: 'offer_already_contracted', ...HOLDER })).toHaveTextContent(
      i18n.t('apiRefusal.reasons.offer_already_contracted'),
    )
    cleanup()
    expect(await show({ reason: 'something_new' })).toHaveTextContent(i18n.t('offerDetail.errors.createContractFailed'))
  })
})
