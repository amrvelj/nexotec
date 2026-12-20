// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Link, Route, Routes, useLocation } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../test/renderWithProviders'
import { installFakeBackend } from '../test/fakeBackend'
import { CREATE_REQUEST_STATE, isCreateRequest, useOpenOnCreateRequest } from './createRequest'

// KAN-1259: a list reached through «+ Neu» opens its own create flow once and drops the request,
// so a reload or «Zurück» does not open it again; of two instances, only the one answering does.

function Answerer({ open, enabled = true }: { open: () => void; enabled?: boolean }) {
  useOpenOnCreateRequest(open, enabled)
  const location = useLocation()
  return <output data-testid="state">{isCreateRequest(location.state) ? 'requested' : 'none'}</output>
}

function list(open: () => void, other: () => void = () => {}) {
  installFakeBackend([])
  return renderWithProviders(
    <Routes>
      <Route path="/start" element={<Link to="/stock" state={CREATE_REQUEST_STATE}>neu</Link>} />
      <Route path="/plain" element={<Link to="/stock">liste</Link>} />
      <Route
        path="/stock"
        element={
          <>
            <Answerer open={open} />
            <Answerer open={other} enabled={false} />
          </>
        }
      />
    </Routes>,
    { route: '/start' },
  )
}

afterEach(() => cleanup())

describe('useOpenOnCreateRequest (KAN-1259)', () => {
  it('opens once on a create request and drops it; the other instance stays quiet', async () => {
    const user = userEvent.setup()
    const open = vi.fn()
    const other = vi.fn()
    list(open, other)

    await user.click(screen.getByRole('link', { name: 'neu' }))

    await waitFor(() => expect(open).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getAllByTestId('state').map((n) => n.textContent)).toEqual(['none', 'none']))
    expect(open).toHaveBeenCalledTimes(1)
    expect(other).not.toHaveBeenCalled()
  })

  it('opens again when «+ Neu» asks again on the same list', async () => {
    const user = userEvent.setup()
    const open = vi.fn()
    installFakeBackend([])
    renderWithProviders(
      <Routes>
        <Route
          path="/stock"
          element={
            <>
              <Link to="/stock" state={CREATE_REQUEST_STATE}>
                neu
              </Link>
              <Answerer open={open} />
            </>
          }
        />
      </Routes>,
      { route: '/stock' },
    )
    await user.click(screen.getByRole('link', { name: 'neu' }))
    await waitFor(() => expect(open).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByTestId('state').textContent).toBe('none'))
    await user.click(screen.getByRole('link', { name: 'neu' }))
    await waitFor(() => expect(open).toHaveBeenCalledTimes(2))
  })

  it('does nothing when the list is opened the ordinary way', async () => {
    const open = vi.fn()
    installFakeBackend([])
    renderWithProviders(
      <Routes>
        <Route path="/stock" element={<Answerer open={open} />} />
      </Routes>,
      { route: '/stock' },
    )
    await waitFor(() => expect(screen.getByTestId('state').textContent).toBe('none'))
    expect(open).not.toHaveBeenCalled()
  })
})
