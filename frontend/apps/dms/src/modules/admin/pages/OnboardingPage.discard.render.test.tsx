// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import { OnboardingPage } from './OnboardingPage'

// KAN-1286 (Anto, 21.12.2026) — «Neu beginnen» asks «Eingaben verwerfen?» once something is
// typed; confirmed, it still only clears the form and goes back to the first step. Nothing typed →
// it asks nothing.

const LEGAL_FORMS: FakeRoute = {
  method: 'GET',
  match: /\/reference-data\/legal_form$/,
  handler: () => ({ items: [], nextCursor: null }),
}

const bar = () => document.querySelector<HTMLElement>('[data-process-bar]')!
const restart = () => within(bar()).getByRole('button', { name: 'Neu beginnen' })
const question = () => screen.queryByRole('dialog', { name: 'Eingaben verwerfen?' })
const groupName = () => screen.getByRole('textbox', { name: /Name der Gruppe/ })

describe('OnboardingPage — «Neu beginnen» asks first (KAN-1286)', () => {
  it('nothing typed: asks nothing', async () => {
    installFakeBackend([LEGAL_FORMS])
    const user = userEvent.setup()
    renderWithProviders(<OnboardingPage />, { route: '/platform/dealerships/onboarding' })
    await screen.findByRole('textbox', { name: /Name der Gruppe/ })
    await user.click(restart())
    expect(question()).toBeNull()
  })

  it('typed: asks; «Weiter bearbeiten» keeps the entries, «Verwerfen» clears them and returns to the first step', async () => {
    installFakeBackend([LEGAL_FORMS])
    const user = userEvent.setup()
    renderWithProviders(<OnboardingPage />, { route: '/platform/dealerships/onboarding' })
    await user.type(await screen.findByRole('textbox', { name: /Name der Gruppe/ }), 'Garage Muster Gruppe')
    await user.click(within(bar()).getByRole('button', { name: 'Weiter' }))
    await screen.findByRole('textbox', { name: /Firma/ })

    await user.click(restart())
    expect(await screen.findByRole('dialog', { name: 'Eingaben verwerfen?' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Weiter bearbeiten' }))
    await waitFor(() => expect(question()).toBeNull())
    expect(screen.getByRole('textbox', { name: /Firma/ })).toBeInTheDocument()

    await user.click(restart())
    await user.click(await screen.findByRole('button', { name: 'Verwerfen' }))
    await waitFor(() => expect(question()).toBeNull())
    expect(await screen.findByRole('textbox', { name: /Name der Gruppe/ })).toHaveValue('')
    expect(groupName()).toBeInTheDocument()
  })
})
