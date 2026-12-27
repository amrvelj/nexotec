import type { GridColumnDef } from '@nexotec/ui-kit'
import type { StockItemRead } from '../../../api/types'
import { formatNumber } from '../../../shared/format'
import type { CarFactValues } from './useCarFactValues'

type Translate = (key: string) => string

/** KAN-1321 (Anto, 22.12.2026, KAN-1205): «Treibstoff», «Getriebe» and «PS», the Stock list's
 * columns after «Kilometerstand» — Vehicle's facts as the server reads them, the two codes labelled
 * from the reference data (`useCarFactValues`); a car Vehicle knows none for shows «—». */
export function carFactColumns(t: Translate, carFacts: CarFactValues): GridColumnDef<StockItemRead>[] {
  return [
    {
      id: 'fuelType',
      header: t('stockList.columns.fuelType'),
      cell: ({ row }) => (row.original.fuelType ? carFacts.label('fuelType', row.original.fuelType) : '—'),
      // Wide enough for «Plug-in-Hybrid» and «Wasserstoff», the list's longest labels.
      meta: { width: 140 },
    },
    {
      id: 'transmission',
      header: t('stockList.columns.transmission'),
      cell: ({ row }) =>
        row.original.transmission ? carFacts.label('transmission', row.original.transmission) : '—',
      // Wide enough for «Automatikgetriebe»; a longer label ends in «…» and names itself on hover.
      meta: { width: 176 },
    },
    {
      // The power of the whole car: the system's where it has one, else the engine's (Anto, 24.12.2026).
      id: 'powerPs',
      header: t('stockList.columns.powerPs'),
      cell: ({ row }) => (row.original.powerPs != null ? formatNumber(row.original.powerPs) : '—'),
      meta: { width: 72, align: 'right' },
    },
  ]
}
