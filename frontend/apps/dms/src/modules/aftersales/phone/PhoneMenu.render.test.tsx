// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { PhoneLayout } from '../../../layout/PhoneLayout'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { WorkshopMyDayPage } from '../pages/WorkshopMyDayPage'
import { myDay, technicianSession } from '../test/workshopFixtures'

// KAN-1182 (Anto, 2026-12-24, option A) — FR-13: the UI language is the user's and switchable at any
// time. The technician's phone menu held only «Benachrichtigungen» and «Abmelden». «Sprache» offers
// DE, FR, IT and EN there and saves the choice as the user's own language, as on the desk.

const STORED = { schemaVersion: 1, sidebarCollapsed: true, uiLanguage: 'de', density: 'compact' }

function renderPhone() {
  const backend = installFakeBackend([
    { method: 'GET', match: /\/auth\/me$/, handler: () => technicianSession },
    { method: 'GET', match: /\/technician\/today$/, handler: () => myDay({ jobs: [] }) },
    { method: 'GET', match: /\/me\/preferences\/ui$/, handler: () => ({ payload: STORED }) },
    { method: 'PUT', match: /\/me\/preferences\/ui$/, handler: ({ body }) => ({ payload: body }) },
  ])
  renderWithProviders(
    <Routes>
      <Route element={<PhoneLayout />}>
        <Route path="/workshop" element={<WorkshopMyDayPage />} />
        <Route path="/my-time" element={<h1>Meine Zeit</h1>} />
      </Route>
    </Routes>,
    { route: '/workshop' },
  )
  return backend
}

async function openMenu(user: ReturnType<typeof userEvent.setup>, title: string, menu: string) {
  await screen.findByRole('heading', { level: 1, name: title })
  await user.click(screen.getByRole('button', { name: menu }))
  return screen.findByRole('menu')
}

const choices = (menu: HTMLElement, language: string) =>
  within(within(menu).getByRole('group', { name: language })).getAllByRole('menuitemradio')
const chosen = (menu: HTMLElement, language: string) =>
  choices(menu, language)
    .filter((item) => item.getAttribute('aria-checked') === 'true')
    .map((item) => item.textContent)

afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

describe('the language on the technician\'s phone (KAN-1182)', () => {
  it('offers DE, FR, IT and EN between the notifications and signing out, the current one marked', async () => {
    const user = userEvent.setup()
    renderPhone()
    const menu = await openMenu(user, 'Meine Arbeiten', 'Menü')

    expect(choices(menu, 'Sprache').map((item) => item.textContent)).toEqual(['DEDeutsch', 'FRFranzösisch', 'ITItalienisch', 'ENEnglisch'])
    expect(chosen(menu, 'Sprache')).toEqual(['DEDeutsch'])
    expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['Benachrichtigungen', 'Meine Absenzen', 'Abmelden'])
  })

  for (const [code, own, title, menuName, language] of [
    ['fr', 'FRFrançais', 'Mes travaux', 'Menu', 'Langue'],
    ['it', 'ITItaliano', 'I miei lavori', 'Menu', 'Lingua'],
    ['en', 'ENEnglish', 'My work', 'Menu', 'Language'],
  ] as const) {
    it(`choosing ${code.toUpperCase()} translates the screen at once and saves it as the user's language`, async () => {
      const user = userEvent.setup()
      const backend = renderPhone()
      const menu = await openMenu(user, 'Meine Arbeiten', 'Menü')
      await user.click(within(menu).getByRole('menuitemradio', { name: new RegExp(`^${code}`, 'i') }))

      const translated = await openMenu(user, title, menuName)
      expect(chosen(translated, language)).toEqual([own])

      // The desk's own scope, so it holds there too; what else the user stored in it stays.
      await waitFor(() => expect(backend.callsTo(/\/me\/preferences\/ui$/, 'PUT')).toHaveLength(1))
      expect(backend.callsTo(/\/me\/preferences\/ui$/, 'PUT')[0].body).toEqual({ ...STORED, uiLanguage: code })
    })
  }

  it('leads to his own absences (KAN-1873)', async () => {
    const user = userEvent.setup()
    renderPhone()
    await user.click(within(await openMenu(user, 'Meine Arbeiten', 'Menü')).getByRole('menuitem', { name: 'Meine Absenzen' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Meine Zeit' })).toBeInTheDocument()
  })

  it('is reached with the arrow keys, like every entry of the menu', async () => {
    const user = userEvent.setup()
    renderPhone()
    const menu = await openMenu(user, 'Meine Arbeiten', 'Menü')
    within(menu).getByRole('menuitem', { name: 'Meine Absenzen' }).focus()
    await user.keyboard('{ArrowDown}{ArrowDown}{Enter}')

    expect(await screen.findByRole('heading', { level: 1, name: 'Mes travaux' })).toBeInTheDocument()
  })
})
