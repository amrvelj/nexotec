// @vitest-environment jsdom
import { act, render, screen, waitFor } from '@testing-library/react'
import type { ReactElement } from 'react'
import userEvent from '@testing-library/user-event'
import { QueryClientProvider, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { createQueryClient } from './queryClient'
import { ApiError, api } from './client'
import { installFakeBackend } from '../test/fakeBackend'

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

  it('asks a list again on its next mount once any write was accepted, even one that named no key of it', async () => {
    // The screenshot of 2026-12-06: a contact's last name saved on its detail page
    // (which updates only ['contact', id]) and the Contacts list, opened again
    // inside the window, still showed the old name. Any accepted write now marks
    // the whole cache stale, so the list is asked again on its next mount.
    installFakeBackend([{ method: 'PATCH', match: /^\/contacts\/c1$/, handler: () => ({ id: 'c1', version: 2 }) }])
    const queryClient = createQueryClient()
    let server = ['Laura Brunner']
    const load = vi.fn(async () => [...server])
    const first = mount(<List load={load} save={async () => {}} />, queryClient)
    await screen.findByText('Laura Brunner')
    first.unmount()

    server = ['Laura Brunner-Zürcher']
    await api.patch('/contacts/c1', { lastName: 'Brunner-Zürcher' }, { 'If-Match': '1' })

    mount(<List load={load} save={async () => {}} />, queryClient)
    expect(await screen.findByText('Laura Brunner-Zürcher')).toBeInTheDocument()
    expect(load).toHaveBeenCalledTimes(2)
  })

  it('does not refetch what is on screen when a write is accepted', async () => {
    installFakeBackend([{ method: 'POST', match: /^\/elsewhere$/, handler: () => ({}) }])
    const load = vi.fn(async () => ['Golf GTI'])
    mount(<List load={load} save={async () => {}} />, createQueryClient())
    await screen.findByText('Golf GTI')

    await api.post('/elsewhere', {})
    await act(async () => {})

    expect(load).toHaveBeenCalledTimes(1)
  })

  it('leaves a query that chose a longer freshness alone on a write (no refetch on the next mount)', async () => {
    // A grid schema or an image fetched once as a blob: URL (staleTime Infinity)
    // must not be fetched again because some unrelated write was accepted.
    installFakeBackend([{ method: 'POST', match: /^\/elsewhere$/, handler: () => ({}) }])
    const queryClient = createQueryClient()
    const load = vi.fn(async () => ['blob:1'])
    function Once() {
      const q = useQuery({ queryKey: ['kan993-once'], queryFn: load, staleTime: Infinity })
      return <span>{q.data?.[0]}</span>
    }
    const first = mount(<Once />, queryClient)
    await screen.findByText('blob:1')
    first.unmount()

    await api.post('/elsewhere', {})
    mount(<Once />, queryClient)
    await screen.findByText('blob:1')
    await act(async () => {})

    expect(load).toHaveBeenCalledTimes(1)
  })

  describe('a read made over POST (KAN-1037)', () => {
    const remountAfter = async (post: () => Promise<unknown>) => {
      installFakeBackend([
        { method: 'POST', match: /^\/dealerships\/d1\/standard-text-previews$/, handler: () => ({ text: 'Guten Tag' }) },
      ])
      const queryClient = createQueryClient()
      const load = vi.fn(async () => ['Golf GTI'])
      const first = mount(<List load={load} save={async () => {}} />, queryClient)
      await screen.findByText('Golf GTI')
      first.unmount()

      await post()
      mount(<List load={load} save={async () => {}} />, queryClient)
      await screen.findByText('Golf GTI')
      await act(async () => {})
      return load
    }
    const preview = { category: 'offer_footer', appliesTo: 'offer', language: 'de', body: 'Guten Tag' }

    it('leaves a cached list fresh when the standard-text preview is asked', async () => {
      const load = await remountAfter(() =>
        api.post('/dealerships/d1/standard-text-previews', preview, undefined, { readOnly: true }),
      )
      expect(load).toHaveBeenCalledTimes(1)
    })

    it('still marks the list stale for the same POST sent as a write (the default)', async () => {
      const load = await remountAfter(() => api.post('/dealerships/d1/standard-text-previews', preview))
      expect(load).toHaveBeenCalledTimes(2)
    })
  })
})

/**
 * KAN-1084 (ADR-334): the app QueryClient retries no refusal. A 403 is said at
 * once — before, every list without its own `retry` tried it three times with
 * back-off (about seven seconds of loading rows) — while any other failure is
 * still tried again.
 */
describe('the app QueryClient and a refusal (KAN-1084)', () => {
  function Read({ load }: { load: () => Promise<string> }) {
    const query = useQuery({ queryKey: ['kan1084', load], queryFn: load })
    if (query.isError) return <p>failed</p>
    return <p>{query.data ?? 'loading'}</p>
  }

  it('asks a refused read once and says it at once', async () => {
    const load = vi.fn(async (): Promise<string> => {
      throw new ApiError(403, 'forbidden', 'no', null)
    })
    mount(<Read load={load} />, createQueryClient())

    expect(await screen.findByText('failed', undefined, { timeout: 500 })).toBeInTheDocument()
    expect(load).toHaveBeenCalledTimes(1)
  })

  it('still tries another failure again', async () => {
    let calls = 0
    const load = vi.fn(async (): Promise<string> => {
      calls += 1
      if (calls === 1) throw new ApiError(503, 'unavailable', 'later', null)
      return 'answered'
    })
    const client = createQueryClient()
    client.setDefaultOptions({ queries: { ...client.getDefaultOptions().queries, retryDelay: 0 } })
    mount(<Read load={load} />, client)

    expect(await screen.findByText('answered')).toBeInTheDocument()
    expect(load).toHaveBeenCalledTimes(2)
  })
})
