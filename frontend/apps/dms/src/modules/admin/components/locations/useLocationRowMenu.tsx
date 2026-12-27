import { useCallback, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { ExternalLink, Power, PowerOff } from 'lucide-react'
import type { RowMenuGroups } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { LocationRead } from '../../../../api/types'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { locationKey, locationsKey } from './locationOptions'

/**
 * ADR-061 — the one definition of what can be done to a location: the list's
 * row menu and the detail screen's overflow both render from it. Open;
 * deactivate (never delete — A-RULE-1) or activate again. The last active
 * location's deactivation is shown disabled with its reason (FR-A-03); a
 * role without the write sees the open entry only.
 */
export function useLocationRowMenu(dealershipId: string, activeCount: number) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('locations')
  const [pending, setPending] = useState<LocationRead | null>(null)
  const [error, setError] = useState<string | null>(null)

  const toggle = useMutation({
    mutationFn: ({ location, isActive }: { location: LocationRead; isActive: boolean }) =>
      api.patch<LocationRead>(`/dealerships/${dealershipId}/locations/${location.id}`, { isActive }, { 'If-Match': String(location.version) }),
    onSuccess: (updated) => {
      setError(null)
      setPending(null)
      queryClient.setQueryData(locationKey(dealershipId, updated.id), updated)
      void queryClient.invalidateQueries({ queryKey: locationsKey(dealershipId), exact: true })
    },
    onError: (err) => setError(apiRefusalText(t, err, 'locations.saveError')),
  })

  // The one toggle the menu offers: an active location asks for the
  // deactivation's confirmation, an inactive one is activated. The entries
  // below and the detail screen's primary both run it, so the choice lives
  // here alone (ADR-061; KAN-512's guard follows a `use…RowMenu` hook's
  // returned actions).
  const toggleActive = useCallback(
    (location: LocationRead) => {
      if (location.isActive) {
        setError(null)
        setPending(location)
      } else {
        toggle.mutate({ location, isActive: true })
      }
    },
    [toggle],
  )

  const groups = useCallback(
    (location: LocationRead): RowMenuGroups => {
      const out: RowMenuGroups = {
        navigate: [
          { label: t('locations.actions.open'), icon: <ExternalLink size={16} />, onClick: () => navigate(`/administration/business/locations/${location.id}`) },
        ],
      }
      if (!canWrite) return out
      if (location.isActive) {
        const last = activeCount <= 1
        out.edit = [
          {
            label: t('locations.actions.deactivate'),
            icon: <PowerOff size={16} />,
            onClick: () => toggleActive(location),
            disabled: last,
            disabledReason: last ? t('locations.actions.lastActive') : undefined,
          },
        ]
      } else {
        out.edit = [
          {
            label: t('locations.actions.activate'),
            icon: <Power size={16} />,
            onClick: () => toggleActive(location),
          },
        ]
      }
      return out
    },
    [t, navigate, canWrite, activeCount, toggleActive],
  )

  return {
    groups,
    /** The deactivate / activate entry's action: an active location asks for confirmation (`pending`), an inactive one is activated. */
    toggleActive,
    /** The location waiting for the deactivation's confirmation. */
    pending,
    cancel: () => {
      setPending(null)
      setError(null)
    },
    confirm: () => pending && toggle.mutate({ location: pending, isActive: false }),
    saving: toggle.isPending,
    error,
    clearError: () => setError(null),
  }
}
