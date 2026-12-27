// @vitest-environment jsdom
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, screen, waitFor } from '@testing-library/react'
import { Outlet, Route, Routes } from 'react-router-dom'
import { useSetBreadcrumb } from '@nexotec/ui-kit'
import i18n from '../i18n'
import { ProtectedRoute } from '../shared/routes/ProtectedRoute'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_READABLE_MODULES, installFakeBackend } from '../test/fakeBackend'
import { DmsShell } from './DmsShell'
import { lazyPage } from './lazyPage'
import { RouteSuspense } from './RouteSuspense'

// KAN-946 — a module opened by its address: an empty window with a spinner while the session was read, then the
// shell saying «Dashboard» until the page's code was there. Now the window has the shell's shape from the start
// (UI/UX Specification, § Feedback: «Skeleton … shaped like the real content») and the breadcrumb, with it the
// browser tab, names the module at once.

const RECORD = '0199b0a0-0000-7000-8000-000000000001'

const session = {
  user: {
    id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
    phone: null, role: 'sales', accessRoles: ['sales', 'inventory'], isDealerManager: true, employmentStatus: 'active',
    authIdentityId: 'auth-1', status: 'active', version: 1,
    createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
  },
  activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
  memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
  entitlements: ALL_ENTITLEMENTS,
  readableModules: ALL_READABLE_MODULES,
  isActiveDealershipManager: true,
}

function open(route: string) {
  let answerSession: () => void = () => {}
  const sessionRead = new Promise<typeof session>((resolve) => (answerSession = () => resolve(session)))
  let bringPage: () => void = () => {}
  const chunk = new Promise<{ Page: () => ReactNode }>((resolve) => {
    bringPage = () =>
      resolve({
        Page: function Page() {
          useSetBreadcrumb(['Vom Bildschirm'])
          return <p>the page</p>
        },
      })
  })
  installFakeBackend([{ method: 'GET', match: /\/auth\/me$/, handler: () => sessionRead }])
  const Page = lazyPage(() => chunk, 'Page', [])
  renderWithProviders(
    <Routes>
      <Route
        element={
          <ProtectedRoute>
            <DmsShell>
              <RouteSuspense fill={false}>
                <Outlet />
              </RouteSuspense>
            </DmsShell>
          </ProtectedRoute>
        }
      >
        <Route path="*" element={<Page />} />
      </Route>
    </Routes>,
    { route },
  )
  return { answerSession, bringPage }
}

const spinner = () => document.querySelector('.mantine-Loader-root')
const trail = () =>
  Array.from(document.querySelectorAll('[data-breadcrumb-segment]'))
    .map((segment) => segment.textContent?.replace(/^\//, '').trim())
    .filter(Boolean)

afterEach(async () => {
  vi.restoreAllMocks()
  document.title = ''
  await i18n.changeLanguage('de')
})

describe('a screen opened by its address (KAN-946)', () => {
  it('has the shell’s shape while the session is read, never a spinner on an empty window', async () => {
    const { answerSession } = open('/contacts')
    const waiting = screen.getByRole('status')
    expect(waiting).toHaveTextContent('Lädt…')
    expect(waiting).toHaveAttribute('data-loading-skeleton')
    expect(spinner()).toBeNull()
    await act(async () => answerSession())
    expect(await screen.findByRole('navigation', { name: i18n.t('shell.sidebar.mainNavigation') })).toBeInTheDocument()
  })

  it.each([
    ['/contacts', ['Stammdaten', 'Kontakte']],
    ['/stock', ['Lager']],
    [`/vehicles/${RECORD}`, ['Stammdaten', 'Fahrzeuge']],
    ['/administration/business/users', ['Verwaltung', 'Betrieb']],
    ['/account/profile', ['Mein Konto']],
    ['/status', ['Status']],
    ['/setup-in-progress', ['Lädt…']],
  ])('%s is named by the sidebar until the page is there, then by the page', async (route, expected) => {
    const { answerSession, bringPage } = open(route)
    answerSession()
    await waitFor(() => expect(trail()).toEqual(expected))
    expect(document.title).toBe(`${expected.at(-1)} · Nexotec`)
    expect(spinner()).toBeNull()
    expect(document.querySelector('main [data-loading-skeleton]')).not.toBeNull()

    bringPage()
    expect(await screen.findByText('the page')).toBeInTheDocument()
    expect(trail()).toEqual(['Vom Bildschirm'])
    expect(document.querySelector('[data-loading-skeleton]')).toBeNull()
  })

  it.each(['fr', 'it', 'en'] as const)('says it in the user’s language (%s)', async (lng) => {
    await i18n.changeLanguage(lng)
    open('/contacts')
    expect(screen.getByRole('status')).toHaveTextContent(i18n.t('common.loading'))
    expect(i18n.t('common.loading')).not.toBe('Lädt…')
  })
})
