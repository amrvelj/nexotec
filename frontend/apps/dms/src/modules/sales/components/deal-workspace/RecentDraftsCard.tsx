import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Anchor, Group, Text } from '@mantine/core'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { OverviewCard, slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { RecentDraftList } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDate, formatTime, todayLocalIsoDate } from '../../../../shared/format'

/** «geändert heute, 14:10», «geändert gestern, 17:32», «geändert am 22.12.2026». */
function changedText(t: TFunction, changedAt: string, locale: string, now: Date): string {
  const day = todayLocalIsoDate(new Date(changedAt))
  const time = formatTime(changedAt, locale)
  if (day === todayLocalIsoDate(now)) return t('offerWorkspace.recentDrafts.changedToday', { time })
  if (day === todayLocalIsoDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))) {
    return t('offerWorkspace.recentDrafts.changedYesterday', { time })
  }
  return t('offerWorkspace.recentDrafts.changedOn', { date: formatDate(changedAt, locale) })
}

/** KAN-1695 (Anto, 27.12.2026, option A) — «Zuletzt begonnen» above an empty new offer: the drafts the
 * user started or is responsible for (KAN-1842), the only place that shows a draft. Gone, for good on this
 * page, as soon as something is entered (`untouched` turns false); no draft, no card. A list that cannot be read is no card either:
 * the new offer does not need it. */
export function RecentDraftsCard({ offerId, untouched }: { offerId: string; untouched: boolean }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [entered, setEntered] = useState(!untouched)
  if (!untouched && !entered) setEntered(true)
  const drafts = useQuery({
    queryKey: ['sales-recent-drafts', offerId],
    queryFn: () => api.get<RecentDraftList>(`/sales/offers/recent-drafts?exceptOfferId=${offerId}`),
    enabled: !entered,
  })
  const items = drafts.data?.items ?? []
  if (entered || items.length === 0) return null

  const title = t('offerWorkspace.recentDrafts.title')
  const now = new Date()
  return (
    <OverviewCard title={title}>
      <Text size="sm" c="dimmed">
        {t('offerWorkspace.recentDrafts.body')}
      </Text>
      <ul aria-label={title} style={{ listStyle: 'none', margin: 0, padding: 0 }}>
        {items.map((draft, index) => {
          const contact = draft.contactLabel ?? t('offerWorkspace.recentDrafts.withoutContact')
          const vehicle = draft.vehicleLabel ?? t('offerWorkspace.recentDrafts.withoutVehicle')
          const action = t('offerWorkspace.recentDrafts.continue')
          return (
            <li
              key={draft.id}
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                gap: '4px 16px',
                padding: '10px 0',
                borderTop: index > 0 ? `1px solid ${slate[2]}` : undefined,
              }}
            >
              <Text size="sm" fw={600} c={draft.contactLabel ? undefined : 'dimmed'} style={{ flex: '0 1 240px', minWidth: 0, overflowWrap: 'anywhere' }}>
                {contact}
              </Text>
              <Text size="sm" c={draft.vehicleLabel ? undefined : 'dimmed'} style={{ flex: '1 1 200px', minWidth: 0, overflowWrap: 'anywhere' }}>
                {vehicle}
              </Text>
              <Group gap="md" wrap="nowrap">
                <Text fz={13} c="dimmed">
                  {changedText(t, draft.changedAt, locale, now)}
                </Text>
                {/* In place of the empty offer, so «back» and «Später weitermachen» lead to where the user came from. */}
                <Anchor component={Link} to={`/sales/offers/${draft.id}`} replace fz={13} fw={600} aria-label={`${action}: ${contact}, ${vehicle}`}>
                  {action}
                </Anchor>
              </Group>
            </li>
          )
        })}
      </ul>
    </OverviewCard>
  )
}
