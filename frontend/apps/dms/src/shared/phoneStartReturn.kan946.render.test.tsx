// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Link, Route, Routes } from 'react-router-dom'
import { act, cleanup, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PhoneLayout } from '../layout/PhoneLayout'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { DESKTOP_QUERY, PHONE_QUERY, PhoneStart } from './PhoneStart'

// KAN-946 — a sign-in in a narrow window lands on «Meine Arbeiten» (KAN-814 part 4b) and stayed there when the
// window was made as wide as the desktop: no entry of the phone shell leads out.

/** One window for the test: what each query answers, and who listens for a change. */
let answers: Record<string, boolean>
let listeners: Map<(event: { matches: boolean }) => void, string>

function windowIs(kind: 'narrow' | 'desktop' | 'phoneOnItsSide') {
  answers = { [PHONE_QUERY]: kind === 'narrow', [DESKTOP_QUERY]: kind === 'desktop' }
  listeners.forEach((query, heard) => heard({ matches: answers[query] ?? false }))
}

function renderAt(route: string, writableCapabilities = ['workshop_clock', 'own_time'], accessRoles = ['service']) {
  installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'u-1', dealershipId: 'd-1', firstName: 'Lea', lastName: 'Meier', email: 'lea@example.ch', phone: null, role: 'technician',
          accessRoles, isDealerManager: false, employmentStatus: 'active', authIdentityId: 'a-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', hasPhoto: false,
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities,
      }),
    },
  ])
  return renderWithProviders(
    <Routes>
      <Route path="/" element={<PhoneStart><p>Dashboard</p></PhoneStart>} />
      <Route element={<PhoneLayout />}>
        <Route path="/workshop" element={<><Link to="/workshop/jobs/1">Meine Arbeiten</Link><Link to="/my-time">Zeit</Link></>} />
        <Route path="/my-time" element={<p>Meine Zeit</p>} />
        <Route path="/workshop/jobs/:jobId" element={<Link to="/workshop">Eine Arbeit</Link>} />
      </Route>
    </Routes>,
    { route },
  )
}

beforeEach(() => {
  listeners = new Map()
  windowIs('narrow')
  vi.spyOn(window, 'matchMedia').mockImplementation(
    (query: string) =>
      ({
        get matches() {
          return answers[query] ?? false
        },
        media: query,
        addEventListener: (_: string, heard: (event: { matches: boolean }) => void) => listeners.set(heard, query),
        removeEventListener: (_: string, heard: (event: { matches: boolean }) => void) => listeners.delete(heard),
        addListener: vi.fn(),
        removeListener: vi.fn(),
      }) as unknown as MediaQueryList,
  )
})

afterEach(() => {
  vi.restoreAllMocks()
  window.sessionStorage.clear()
})

describe('«Meine Arbeiten» opened by the start page in a narrow window (KAN-946)', () => {
  it('gives way to the start page once the window is a desktop’s', async () => {
    renderAt('/')
    expect(await screen.findByText('Meine Arbeiten')).toBeInTheDocument()
    act(() => windowIs('desktop'))
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })

  it('stays on a phone turned on its side', async () => {
    renderAt('/')
    expect(await screen.findByText('Meine Arbeiten')).toBeInTheDocument()
    act(() => windowIs('phoneOnItsSide'))
    expect(screen.getByText('Meine Arbeiten')).toBeInTheDocument()
  })

  it('leaves a job he opened alone, and gives way when he is back on his day', async () => {
    renderAt('/')
    await userEvent.click(await screen.findByText('Meine Arbeiten'))
    expect(await screen.findByText('Eine Arbeit')).toBeInTheDocument()
    act(() => windowIs('desktop'))
    expect(screen.getByText('Eine Arbeit')).toBeInTheDocument()
    await userEvent.click(screen.getByText('Eine Arbeit'))
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })

  it('stays for someone who opened /workshop himself on a desktop', async () => {
    windowIs('desktop')
    renderAt('/workshop')
    expect(await screen.findByText('Meine Arbeiten')).toBeInTheDocument()
    act(() => windowIs('narrow'))
    act(() => windowIs('desktop'))
    expect(screen.getByText('Meine Arbeiten')).toBeInTheDocument()
  })
})

describe('«Meine Zeit» as everybody else’s first screen on a phone (KAN-1876)', () => {
  it('is opened by the start page, and gives way to it once the window is a desktop’s', async () => {
    renderAt('/', ['own_time'])
    expect(await screen.findByText('Meine Zeit')).toBeInTheDocument()
    act(() => windowIs('phoneOnItsSide'))
    expect(screen.getByText('Meine Zeit')).toBeInTheDocument()
    act(() => windowIs('desktop'))
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })

  it('stays where the technician went himself from his day', async () => {
    renderAt('/')
    await userEvent.click(await screen.findByText('Zeit'))
    expect(await screen.findByText('Meine Zeit')).toBeInTheDocument()
    act(() => windowIs('desktop'))
    expect(screen.getByText('Meine Zeit')).toBeInTheDocument()
  })

  it('is not opened on a desktop, for who writes no time, or for a Nexotec account', async () => {
    windowIs('desktop')
    renderAt('/', ['own_time'])
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
    cleanup()
    windowIs('narrow')
    renderAt('/', [])
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
    cleanup()
    renderAt('/', ['own_time'], ['platform_admin'])
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })
})
