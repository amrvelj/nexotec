// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReferenceValueRead } from '../../../../api/types'

// KAN-980: the Options tab orders its groups by the option_group list's own
// order («Pakete» first). The API pages a list by id, not by sortOrder, so the
// hook must order each list itself — here the rows arrive out of order.

const row = (valueCode: string, sortOrder: number): ReferenceValueRead =>
  ({
    id: `option_group-${valueCode}`,
    listCode: 'option_group',
    valueCode,
    labelDe: valueCode,
    labelFr: valueCode,
    labelIt: valueCode,
    labelEn: valueCode,
    sortOrder,
    active: true,
    version: 1,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    createdBy: null,
    updatedBy: null,
  }) as ReferenceValueRead

vi.mock('../../../../shared/useReferenceValueOptions', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../../shared/useReferenceValueOptions')>()
  return {
    ...actual,
    fetchAllReferenceValues: vi.fn(async (code: string) =>
      code === 'option_group'
        ? [row('exterior', 1), row('safety', 4), row('packages', 0), row('comfort', 2), row('interior', 2)]
        : [],
    ),
  }
})

const { useReferenceLabels } = await import('./useConfiguratorReferenceData')

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

describe('useReferenceLabels — each list in its own order (KAN-980)', () => {
  it('orders a list by sortOrder, then by code, whatever order the API answered in', async () => {
    const { result } = renderHook(() => useReferenceLabels(), { wrapper })
    await waitFor(() => expect(result.current.data).toBeDefined())
    expect(result.current.data?.option_group?.map((r) => r.valueCode)).toEqual([
      'packages',
      'exterior',
      'comfort',
      'interior',
      'safety',
    ])
  })
})
