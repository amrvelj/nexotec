import { registryFromColumns, type ColumnRegistryEntry, type GridColumnDef } from '@nexotec/ui-kit'

/** The column chooser's registry for a grid's columns (ADR-060): each
 * column's id, its plain-string label, whether it shows by default, whether
 * it can be hidden and whether it appears by itself as the width allows
 * (`meta.auto`, ADR-377 (6)) — the kit's own reading, the same `DataGrid` makes. */
export function columnRegistryOf<T>(columns: GridColumnDef<T>[]): ColumnRegistryEntry[] {
  return registryFromColumns(columns)
}
