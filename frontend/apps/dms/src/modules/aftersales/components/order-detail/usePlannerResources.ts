import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { ResourceList } from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'

export interface ResourceOption {
  value: string
  label: string
}

/**
 * KAN-812 — the planner's resources at the order's location, as the order's
 * dialogs offer them: the active people and workplaces, a name for each
 * resource the order's bookings hold, and the signed-in user's own person
 * resource there (a slot's default). Read through planning's API, under the
 * page's own query key so a change on the planner page reaches this read too.
 */
export function usePlannerResources(locationId: string, enabled = true) {
  const { activeDealership, user } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const planningPath = `/dealerships/${dealershipId}/planning`
  const query = useQuery({
    queryKey: ['planner', dealershipId, 'resources', locationId],
    queryFn: () => api.get<ResourceList>(`${planningPath}/resources?locationId=${locationId}&includeInactive=true`),
    enabled: enabled && dealershipId !== '' && locationId !== '',
  })
  return useMemo(() => {
    const items = query.data?.items ?? []
    const labels = new Map<string, string>(items.map((r) => [r.id, r.name ?? r.userLabel ?? '']))
    const active = items.filter((r) => r.isActive)
    const people: ResourceOption[] = active
      .filter((r) => r.kind === 'person')
      .map((r) => ({ value: r.id, label: r.userLabel ?? '' }))
    const workplaces: ResourceOption[] = active
      .filter((r) => r.kind === 'workplace')
      .map((r) => ({ value: r.id, label: r.name ?? '' }))
    const mine = active.find((r) => r.kind === 'person' && user?.id && r.userId === user.id)?.id ?? null
    return { loading: query.isLoading, failed: query.isError, people, workplaces, labels, mine, dealershipId }
  }, [query.data, query.isLoading, query.isError, user?.id, dealershipId])
}
