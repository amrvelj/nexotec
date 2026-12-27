// KAN-1265 PR 14b (Anto, 27.12.2026, ruling ww): «Übersicht»'s «Fahrzeugdaten» — the board's rows, two to a
// line as drawn, then the rows the board does not draw. The rows are the caller's: the working page's
// (`DetailsTab`, some edited in place) or the customer's (`CarCustomerOverview`, the car's facts only, ruling aaa).
import type { ReactNode } from 'react'
import { SimpleGrid } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { KeyValueRow, OverviewCard } from '@nexotec/ui-kit'

export interface VehicleDataRow {
  id: string
  label: NonNullable<ReactNode>
  value: ReactNode
}

export function CarVehicleDataCard({ rows, children }: { rows: VehicleDataRow[]; children?: ReactNode }) {
  const { t } = useTranslation()
  return (
    <section data-testid="car-vehicle-data" aria-label={t('stockDetail.overview.vehicleData.title')}>
      <OverviewCard title={t('stockDetail.overview.vehicleData.title')}>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing={28} verticalSpacing={0}>
          {rows.map((row) => (
            <div key={row.id} data-testid={`vehicle-data-${row.id}`} style={{ minWidth: 0 }}>
              <KeyValueRow label={row.label}>{row.value}</KeyValueRow>
            </div>
          ))}
        </SimpleGrid>
        {children}
      </OverviewCard>
    </section>
  )
}
