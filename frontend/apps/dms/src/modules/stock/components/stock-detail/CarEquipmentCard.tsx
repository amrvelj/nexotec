import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { OverviewCard, PresentModeHidden, semantic, slate, spacing } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { EquipmentRead } from '../../../../api/types'

/**
 * KAN-1265 PR 14 (Anto, 21.12.2026): the car's equipment summary on «Technik & Ausstattung», read-only and
 * sourced from app.vehicle (equipment is a fact about the car, ADR-062's three-concepts rule). It was the
 * Publikation tab's last card (KAN-152), moved unchanged.
 */
export function CarEquipmentCard({ stockItemId }: { stockItemId: string }) {
  const { t } = useTranslation()
  const equipmentQuery = useQuery({
    queryKey: ['stock-item', stockItemId, 'equipment'],
    queryFn: () => api.get<EquipmentRead>(`/inventory/stock-items/${stockItemId}/equipment`),
  })
  const equipment = equipmentQuery.data
  if (!equipment) return null
  return (
    <OverviewCard title={t('stockDetail.publishing.equipment.title')}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: spacing.md }}>
        <EquipmentList label={t('stockDetail.publishing.equipment.ausstattung')} items={equipment.ausstattungCodes} />
        <EquipmentList label={t('stockDetail.publishing.equipment.extras')} items={equipment.extras} />
        <EquipmentList label={t('stockDetail.publishing.equipment.eigenschaften')} items={equipment.eigenschaften} />
      </div>
      {/* KAN-1265 PR 14b: the marketplace's terms are the staff's, not the customer's. */}
      <PresentModeHidden>
        <p style={{ fontSize: 12, color: slate[5], marginTop: spacing.sm }}>{t('stockDetail.publishing.equipment.hint')}</p>
      </PresentModeHidden>
    </OverviewCard>
  )
}

function EquipmentList({ label, items }: { label: string; items: string[] }) {
  return (
    <div>
      <div style={{ fontSize: 12, fontWeight: 600, color: slate[6], textTransform: 'uppercase', marginBottom: 4 }}>
        {label}
      </div>
      {items.length === 0 ? (
        <span style={{ fontSize: 13, color: slate[4] }}>—</span>
      ) : (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {items.map((item) => (
            <span
              key={item}
              style={{
                fontSize: 12,
                padding: '2px 8px',
                borderRadius: 9999,
                backgroundColor: semantic.informational.surface,
                color: semantic.informational.text,
              }}
            >
              {item}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
