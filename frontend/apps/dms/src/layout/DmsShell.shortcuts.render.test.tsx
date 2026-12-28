// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend } from '../test/fakeBackend'
import { contactPage } from '../test/fixtures'
import { ContactsListPage } from '../modules/contact/pages/ContactsListPage'
import { DmsShell } from './DmsShell'

// KAN-946 (3) — E2E 2026-12-03 on Contacts: ⌘K and «[» worked; «/», «?» and «N» did nothing.
// Through the real shell and the real list: «/» lands in the list's search, «N» opens «Neuer
// Kontakt», «?» opens the sheet of every shortcut in the UI language.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

function renderContacts() {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
  installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'de', density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
          phone: null, role: 'sales', accessRoles: ['sales', 'inventory'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements: ALL_ENTITLEMENTS,
        // «Neuer Kontakt» is there for a user who may write contacts (KAN-1649).
        writableCapabilities: ALL_GATED_CAPABILITIES,
      }),
    },
    { match: /^\/contacts$/, handler: () => contactPage([]) },
  ])
  return renderWithProviders(
    <DmsShell>
      <ContactsListPage />
    </DmsShell>,
    { route: '/contacts' },
  )
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('the global shortcuts through the shell (KAN-946)', () => {
  it('«/» focuses the list search', async () => {
    renderContacts()
    const placeholder = i18n.t('contactsList.searchPlaceholder')
    await screen.findByRole('button', { name: i18n.t('contactsList.newContact') })
    // The search takes the focus on each mount of its action bar (§ Action Bar). The page mounts twice:
    // once before the session's user is known and again inside the shell (DmsShell), so a button found
    // early can belong to the first, discarded mount, and focusing it does nothing (KAN-1109). Wait for
    // the settled tree's search to hold the focus, then take the primary action from that tree.
    await waitFor(() => expect(document.activeElement).toBe(screen.getByPlaceholderText(placeholder)))
    const button = document.querySelector<HTMLElement>('[data-shortcut="primary"]')!
    expect(button.isConnected).toBe(true)
    button.focus()
    expect(document.activeElement).toBe(button)
    fireEvent.keyDown(button, { key: '/' })
    expect(document.activeElement).toBe(screen.getByPlaceholderText(placeholder))
  })

  it('«N» opens «Neuer Kontakt»', async () => {
    renderContacts()
    const button = await screen.findByRole('button', { name: i18n.t('contactsList.newContact') })
    await screen.findByPlaceholderText(i18n.t('contactsList.searchPlaceholder'))
    // The search holds the focus on load, where «n» is typed (§ Keyboard: suppressed in a text
    // input); the user has left it.
    const typedInSearch = fireEvent.keyDown(document.activeElement ?? document.body, { key: 'n' })
    expect(typedInSearch).toBe(true)
    expect(screen.queryByRole('dialog')).toBeNull()
    button.blur()
    fireEvent.keyDown(document.body, { key: 'n' })
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('«?» opens the sheet of every shortcut', async () => {
    renderContacts()
    await screen.findByPlaceholderText(i18n.t('contactsList.searchPlaceholder'))
    ;(document.activeElement as HTMLElement | null)?.blur()
    // The shell mounts again once the user's preferences arrive; press until the settled shell answers.
    await waitFor(() => {
      fireEvent.keyDown(document.body, { key: '?' })
      expect(screen.getByRole('dialog', { name: 'Tastenkürzel' })).toBeInTheDocument()
    })
    const sheet = screen.getByRole('dialog', { name: 'Tastenkürzel' })
    await waitFor(() => expect(sheet).toHaveTextContent(i18n.t('shell.shortcuts.primary')))
    expect(sheet).toHaveTextContent(i18n.t('shell.shortcuts.edit'))
    expect(sheet).toHaveTextContent('Strg+K')
    // KAN-1101: the grid's and the form's keys, once they work.
    for (const key of ['newTab', 'rowFocus', 'select', 'submit']) {
      expect(sheet).toHaveTextContent(i18n.t(`shell.shortcuts.${key}`))
    }
    expect(sheet).toHaveTextContent('Leertaste')
    // KAN-1101: the Esc chain in its order — an open popup, then the search, the grid's selection, the dialog.
    expect(sheet).toHaveTextContent(
      'Zuerst ein offenes Menü oder eine Auswahlliste schliessen (auch «Filter» und «Ansicht»), dann die Suche leeren, dann die Auswahl im Raster aufheben, dann den Dialog schliessen',
    )
    // KAN-1130: every form dialog answers ⌘↵ now (FormDialog and `submitShortcut`), so the sheet says so.
    expect(sheet).toHaveTextContent('Formular im Dialog absenden')
  })
})
