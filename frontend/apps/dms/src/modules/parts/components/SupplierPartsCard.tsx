import type { ReactNode } from 'react'
import { Anchor, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { OverviewCard, SpecGrid } from '@nexotec/ui-kit'
import type { PartsSupplierRead } from '../../../api/types'

const DASH = '–'

/**
 * What Parts keeps about a supplier (KAN-963, T15 «Teile»; section 3.2), as T15 draws it: our customer
 * number there, the shop's address (opened in a new tab, decision 112), the e-mail for orders, the
 * usual delivery times, «order by», the return period and the period for old parts; and the note
 * that the address and the people are the contact's (left out where the card stands on the contact
 * itself, which passes a link to T15 into the header instead).
 */
export function SupplierPartsCard({
  supplier,
  withNote = true,
  headerAction,
}: {
  supplier: PartsSupplierRead
  withNote?: boolean
  headerAction?: ReactNode
}) {
  const { t } = useTranslation()
  const days = (value: number | null) => (value === null ? DASH : t('parts.supplier.days', { count: value }))
  return (
    <OverviewCard title={t('parts.supplier.partsTitle')} badge={headerAction}>
      <SpecGrid
        columns={3}
        items={[
          { label: t('parts.supplier.accountNumber'), value: supplier.accountNumber ?? DASH },
          {
            label: t('parts.supplier.shopUrl'),
            value: supplier.shopUrl ? (
              <Anchor href={supplier.shopUrl} target="_blank" rel="noopener noreferrer">
                {supplier.shopUrl}
              </Anchor>
            ) : (
              DASH
            ),
          },
          {
            label: t('parts.supplier.orderEmail'),
            value: supplier.orderEmail ? <Anchor href={`mailto:${supplier.orderEmail}`}>{supplier.orderEmail}</Anchor> : DASH,
          },
          { label: t('parts.supplier.deliveryTimes'), value: supplier.deliveryTimes ?? DASH },
          { label: t('parts.supplier.orderCutoff'), value: supplier.orderCutoff ?? DASH },
          { label: t('parts.supplier.returnDays'), value: days(supplier.returnDays) },
          { label: t('parts.supplier.oldPartsReturnDays'), value: days(supplier.oldPartsReturnDays) },
        ]}
      />
      {withNote && (
        <Text c="dimmed" fz="xs" mt="sm">
          {t('parts.suppliers.note')}
        </Text>
      )}
    </OverviewCard>
  )
}
