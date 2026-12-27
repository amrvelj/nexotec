// KAN-1169 (Anto, 24.12.2026): the Betrieb's own plate lookups under the field where a plate is
// typed — plate, car, date; newest first; one line per plate and car, as far back as the server
// keeps the answers. A click looks the plate up as if it had been typed; the kept answer serves
// it. Never exported, never another Betrieb's (the server reads the Betrieb from the session).
import { useId, useState } from 'react'
import { Button, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { radius, slate, spacing, typography, white } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { fetchEveryPage } from '../../../../api/fetchEveryPage'
import type { PlateLookupPage, PlateLookupRead } from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatPlate } from '../../../../shared/plate'
import { formatDate } from '../../../../shared/format'
import { vehicleLabel } from '../../vehicleLabels'

/** Every read of the list; a plate just looked up makes them stale (`IdentificationPanel`). */
export const PLATE_LOOKUPS_KEY = ['plate-lookups']
const PATH = '/vehicle-identification/plate-lookups'
/** The lines shown before «Alle anzeigen». */
const NEWEST = 5

/** Nothing without a lookup, and nothing when the list cannot be read: the field above works
 * without it, so its absence is no error of the page. */
export function PlateLookupList({ onPick }: { onPick: (plate: string) => void }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const titleId = useId()
  // In the key: after a switch, another Betrieb's lines must not stand here even for the moment
  // until this one's answer is in.
  const betrieb = useAuth().activeDealership?.id
  const [showAll, setShowAll] = useState(false)
  const newest = useQuery({
    queryKey: [...PLATE_LOOKUPS_KEY, betrieb, 'newest'],
    queryFn: () => api.get<PlateLookupPage>(`${PATH}?limit=${NEWEST}`),
    enabled: betrieb !== undefined,
  })
  const all = useQuery({
    queryKey: [...PLATE_LOOKUPS_KEY, betrieb, 'all'],
    queryFn: () => fetchEveryPage<PlateLookupRead>(PATH),
    enabled: betrieb !== undefined && showAll,
  })
  const everyLine = showAll ? all.data?.items : undefined
  const lines = everyLine ?? newest.data?.items ?? []
  if (lines.length === 0) return null

  return (
    <Stack gap="xs" maw={640} data-testid="plate-lookups">
      <Text id={titleId} size="xs" fw={600} c="dimmed">
        {t('configurator.identify.plateLookups.title')}
      </Text>
      <div
        role="list"
        aria-labelledby={titleId}
        style={{ maxHeight: 280, overflowY: 'auto', background: white, border: `1px solid ${slate[2]}`, borderRadius: radius.sm }}
      >
        {lines.map((line, index) => (
          // One answer's cars share plate and moment, so a line has no key of its own but its place.
          <div key={index} role="listitem" style={index > 0 ? { borderTop: `1px solid ${slate[1]}` } : undefined}>
            <button
              type="button"
              onClick={() => onPick(formatPlate(line.plate))}
              style={{
                display: 'grid',
                gridTemplateColumns: '96px minmax(0, 1fr) auto',
                gap: spacing.md,
                alignItems: 'baseline',
                width: '100%',
                padding: `${spacing.sm} ${spacing.md}`,
                border: 'none',
                background: 'none',
                font: 'inherit',
                fontSize: typography.secondary.size,
                textAlign: 'left',
                color: slate[9],
                cursor: 'pointer',
              }}
            >
              <span style={{ fontWeight: 600 }}>{formatPlate(line.plate)}</span>{' '}
              <span>{vehicleLabel([line.brandName, line.modelDescription])}</span>{' '}
              <span style={{ fontSize: typography.meta.size, color: slate[5] }}>{formatDate(line.lookedUpAt, locale)}</span>
            </button>
          </div>
        ))}
      </div>
      {newest.data?.nextCursor && !everyLine && (
        <Button
          size="xs"
          variant="subtle"
          style={{ alignSelf: 'flex-start' }}
          loading={all.isFetching}
          onClick={() => (showAll ? void all.refetch() : setShowAll(true))}
        >
          {t('configurator.identify.plateLookups.showAll')}
        </Button>
      )}
      {showAll && all.isError && !all.isFetching && (
        <Text role="status" size="sm" c="dimmed">
          {t('configurator.identify.plateLookups.allFailed')}
        </Text>
      )}
    </Stack>
  )
}
