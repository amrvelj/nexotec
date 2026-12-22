// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { useDealSaveQueue } from './useSaveQueue'

type Row = { id: string | null; version: number }

// KAN-1285: a car's publishing row is read before it exists (id null, version 1) and created by
// its first save. A refetch that left before that save landed can put the unwritten copy back in
// the cache; the next save must still send the version the server last returned.
describe('useDealSaveQueue — a record read before its first write', () => {
  it('sends the saved version when the cache falls back to the copy without an id', async () => {
    let cache: Row = { id: null, version: 1 }
    const { result } = renderHook(() => useDealSaveQueue<Row>(() => cache, (row) => { cache = row }))
    const sent: number[] = []
    const send = async (current: Row) => {
      sent.push(current.version)
      return { id: 'row-1', version: current.version + 1 }
    }

    await act(() => result.current.save(send))
    cache = { id: null, version: 1 } // the stale refetch
    await act(() => result.current.save(send))

    expect(sent).toEqual([1, 2])
  })

  it('still sends the cached copy of another record', async () => {
    let cache: Row = { id: 'a', version: 1 }
    const { result } = renderHook(() => useDealSaveQueue<Row>(() => cache, (row) => { cache = row }))
    const sent: Row[] = []
    const send = async (current: Row) => {
      sent.push(current)
      return { id: current.id, version: current.version + 1 }
    }

    await act(() => result.current.save(send))
    cache = { id: 'b', version: 1 }
    await act(() => result.current.save(send))

    expect(sent).toEqual([{ id: 'a', version: 1 }, { id: 'b', version: 1 }])
  })
})
