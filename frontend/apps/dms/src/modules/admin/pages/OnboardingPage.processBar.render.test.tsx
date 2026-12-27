// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import { OnboardingPage } from './OnboardingPage'

// KAN-1208 (UIR-05 PR 5; ADR-378) — staff onboarding is a process: its actions sit in the kit's bar.
// Anto, 21.12.2026: «Zurück» beside «Weiter»; «Betrieb aufnehmen» on every step at the far right,
// pale until every step is complete; pressed early it names the steps still open and goes to the first.

const LEGAL_FORMS: FakeRoute = {
  method: 'GET',
  match: /\/reference-data\/legal_form$/,
  handler: () => ({ items: [], nextCursor: null }),
}

const bar = () => document.querySelector<HTMLElement>('[data-process-bar]')!
const main = () => within(bar()).getByRole('button', { name: 'Betrieb aufnehmen' })
const barButtons = () => Array.from(bar().querySelectorAll('button')).map((b) => b.textContent)

async function fillLegal(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByRole('textbox', { name: /Firma/ }), 'Garage Muster AG')
  await user.click(screen.getByRole('textbox', { name: /Markenbindung/ }))
  await user.click(await screen.findByRole('option', { name: 'Freier Händler' }))
  await user.type(screen.getByRole('textbox', { name: /^UID/ }), 'CHE-123.456.788')
  await user.type(screen.getByRole('textbox', { name: /Telefon/ }), '+41 44 123 45 67')
  await user.type(screen.getByRole('textbox', { name: /Strasse/ }), 'Bahnhofstrasse')
  await user.type(screen.getByRole('textbox', { name: /^Nr\./ }), '1')
  await user.type(screen.getByRole('textbox', { name: /PLZ/ }), '8001')
  await user.type(screen.getByRole('textbox', { name: /^Ort/ }), 'Zürich')
  await user.click(screen.getByRole('textbox', { name: /Kanton/ }))
  await user.click(await screen.findByRole('option', { name: /Zürich/ }))
}

describe('OnboardingPage — the process bar (KAN-1208)', () => {
  it('lays out the way out, the words, «Weiter» and the pale main action; pressed early it says what is open, in red', async () => {
    installFakeBackend([LEGAL_FORMS])
    const user = userEvent.setup()
    renderWithProviders(<OnboardingPage />, { route: '/platform/dealerships/onboarding' })
    await screen.findByRole('textbox', { name: /Name der Gruppe/ })

    // First step: no «Zurück»; the main action on every step, pale but enabled.
    expect(barButtons()).toEqual(['Neu beginnen', 'Weiter', 'Betrieb aufnehmen'])
    expect(bar()).toHaveTextContent('Noch offen: Gruppe, Rechtsträger, Erster Betriebs-Admin')
    expect(main()).toBeEnabled()
    expect(main()).toHaveAttribute('data-ready', 'false')

    await user.click(main())
    expect(within(bar()).getByRole('alert')).toHaveTextContent('Es fehlt noch: Gruppe, Rechtsträger, Erster Betriebs-Admin')
    // It went to the first open step, and that step says beside its field what it needs.
    expect(await screen.findByText('Geben Sie den Namen der Gruppe ein.')).toBeInTheDocument()
  })

  it('pressed early on a later step, goes back to the first step still open; «Zurück» sits beside «Weiter»', async () => {
    installFakeBackend([LEGAL_FORMS])
    const user = userEvent.setup()
    renderWithProviders(<OnboardingPage />, { route: '/platform/dealerships/onboarding' })
    await user.type(await screen.findByRole('textbox', { name: /Name der Gruppe/ }), 'Garage Muster Gruppe')
    await user.click(within(bar()).getByRole('button', { name: 'Weiter' }))
    await fillLegal(user)
    await user.click(within(bar()).getByRole('button', { name: 'Weiter' }))
    await screen.findByRole('checkbox', { name: 'Verkauf' })

    expect(barButtons()).toEqual(['Neu beginnen', 'Zurück', 'Weiter', 'Betrieb aufnehmen'])
    expect(within(bar()).getByRole('button', { name: 'Zurück' })).toHaveAttribute('data-variant', 'subtle')
    expect(bar()).toHaveTextContent('Noch offen: Erster Betriebs-Admin')

    await user.click(main())
    expect(await screen.findByText('Geben Sie den Vornamen ein.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: /Vorname/ })).toBeInTheDocument()
  })

  it('once every step is complete the main action is ready; the last step has no «Weiter»', async () => {
    installFakeBackend([LEGAL_FORMS])
    const user = userEvent.setup()
    renderWithProviders(<OnboardingPage />, { route: '/platform/dealerships/onboarding' })
    await user.type(await screen.findByRole('textbox', { name: /Name der Gruppe/ }), 'Garage Muster Gruppe')
    await user.click(within(bar()).getByRole('button', { name: 'Weiter' }))
    await fillLegal(user)
    await user.click(within(bar()).getByRole('button', { name: 'Weiter' }))
    await user.click(await within(bar()).findByRole('button', { name: 'Weiter' }))
    await user.type(await screen.findByRole('textbox', { name: /Vorname/ }), 'Martina')
    await user.type(screen.getByRole('textbox', { name: /Nachname/ }), 'Muster')
    await user.type(screen.getByRole('textbox', { name: /E-Mail/ }), 'martina@example.ch')
    await user.click(screen.getByRole('textbox', { name: /Funktion/ }))
    await user.click(await screen.findByRole('option', { name: 'Geschäftsführer' }))
    await user.click(screen.getByRole('textbox', { name: /Hauptrolle/ }))
    await user.click(await screen.findByRole('option', { name: 'Verkauf' }))

    await waitFor(() => expect(main()).toHaveAttribute('data-ready', 'true'))
    await user.click(within(bar()).getByRole('button', { name: 'Weiter' }))
    await screen.findByText('Garage Muster Gruppe')
    expect(barButtons()).toEqual(['Neu beginnen', 'Zurück', 'Betrieb aufnehmen'])
    // The bar's main action is the only filled button on the screen.
    const filled = Array.from(document.querySelectorAll('.mantine-Button-root')).filter(
      (b) => (b.getAttribute('data-variant') ?? 'filled') === 'filled',
    )
    expect(filled).toEqual([main()])
  })
})
