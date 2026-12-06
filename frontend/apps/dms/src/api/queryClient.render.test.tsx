// @vitest-environment jsdom
import { act, render, screen, waitFor } from '@testing-library/react'
import type { ReactElement } from 'react'
import userEvent from '@testing-library/user-event'
import { QueryClientProvider, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { createQueryClient } from './queryClient'

/**
 * KAN-993: with the app's own QueryClient (30 s fresh), a list the user just
 * edited shows the edit at once — the mutation invalidates the list, and an
 * invalidated list on screen refetches whatever its age. A second mount inside
 * the window answers from the cache without a request.
 */
function List({ load, save }: { load: () => Promise<string[]>; save: () => Promise<void> }) {
  const queryClient = useQueryClient()
  const rows = useQuery({ queryKey: ['kan993-rows'], queryFn: load })
  const rename = useMutation({
    mutationFn: save,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['kan993-rows'] }),
  })
  return (
    <div>
      <ul>{rows.data?.map((row) => <li key={row}>{row}</li>)}</ul>
      <button onClick={() => rename.mutate()}>rename</button>
    </div>
  )
}

// Plain React Query, no app shell: what is under test is the client's freshness.
const mount = (ui: ReactElement, queryClient: QueryClient) => render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)

describe('the app QueryClient (KAN-993)', () => {
  it('shows an edited row at once, inside the freshness window', async () => {
    let server = ['Golf GTI']
    const load = vi.fn(async () => [...server])
    const save = vi.fn(async () => {
      server = ['Golf R']
    })
    mount(<List load={load} save={save} />, createQueryClient())

    expect(await screen.findByText('Golf GTI')).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'rename' }))

    expect(await screen.findByText('Golf R')).toBeInTheDocument()
    expect(screen.queryByText('Golf GTI')).not.toBeInTheDocument()
    expect(load).toHaveBeenCalledTimes(2)
  })

  it('answers a second mount inside the window from the cache', async () => {
    const queryClient = createQueryClient()
    const load = vi.fn(async () => ['Golf GTI'])
    const first = mount(<List load={load} save={async () => {}} />, queryClient)
    await screen.findByText('Golf GTI')
    first.unmount()

    mount(<List load={load} save={async () => {}} />, queryClient)
    expect(await screen.findByText('Golf GTI')).toBeInTheDocument()
    await act(async () => {})
    await waitFor(() => expect(load).toHaveBeenCalledTimes(1))
  })
})
