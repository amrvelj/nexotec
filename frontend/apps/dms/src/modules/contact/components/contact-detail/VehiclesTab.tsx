import { useCallback, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group } from '@mantine/core'
import { CalendarX, Car, ExternalLink, FileText, Plus, Warehouse } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, DataGrid, DG_CELL_LINK_CLASS, GridFilterPanel, offeredPredicates, sortRowsInBrowser, type FilterPredicate, type GridColumnDef } from '@nexotec/ui-kit'
import { useReadsScreen } from '../../../../auth/useReadsScreen'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { noAnswerText } from '../../../../shared/apiRefusal'
import { formatDate } from '../../../../shared/format'
import { VIN_LENGTH } from '../../../../shared/vin'
import { buildContactVehicleFilterFields, filterContactVehicles, translatedVehiclePartyRoleLabel } from '../../contactOptions'
import type { ContactVehicleRead } from '../../../../api/types'
import { vehicleLabel } from './vehicleLabel'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../../shared/grid/useRowMenuLinkLabels'
import { useGridSortedByLabel } from '../../../../shared/grid/useGridFilterLabels'
import { tabEmptyFiltered } from './tabEmptyFiltered'
import { useBrowserTabGrid } from './useBrowserTabGrid'
import { holdsNowOrLater, isPlannedNeverStarted, isUpcoming } from '../../../../shared/partyPeriod'

// FR-06 Vehicles tab: "use the same data grid component as the overview
// screens." Per-contact relationship lists are small (no server-side
// pagination endpoint here), so this is a single fully-loaded page —
// hasNextPage is always false rather than wiring infinite scroll for a
// handful of rows.
// KAN-1106: read whole (include_closed), so every column sorts and filters in the browser (the two
// dates «ab» / «bis» a day, ADR-389) (ADR-338, ADR-158); filters and sort in the URL as `vehiclesFilters` and
// `vehiclesSort`, saved views on the toolbar line (ADR-058; KAN-1207: «Alle», own views, «Filter», «Ansicht», refresh).
// KAN-947 (FR-UI-05): a row opens the car's Vehicle 360 — the record it lives on now when a vehicle
// merge kept this row as history (KAN-680) — and its row menu leads with «Fahrzeug öffnen», then
// «In neuem Tab öffnen» and «Link kopieren». Every link inside a cell carries the kit's
// `DG_CELL_LINK_CLASS`, so it wins over the row link (§ The Data Grid).
function vehicleRowHref(row: Pick<ContactVehicleRead, 'vehicle' | 'mergedIntoVehicleId'>): string {
  return `/vehicles/${row.mergedIntoVehicleId ?? row.vehicle.id}`
}

export function VehiclesTab({
  vehicles,
  loading,
  error,
  locale,
  onAdd,
  canEndEntry = false,
  onEndEntry,
  onRefresh,
  refreshing,
}: {
  vehicles: ContactVehicleRead[]
  loading: boolean
  error: string | null
  locale: string
  // KAN-31: the tab had no way to add a vehicle at all — the only path
  // was the detail header's overflow, easy to miss. Opens the same
  // LinkVehicleModal that overflow action already uses; never a second
  // implementation of "link a vehicle". Absent for a session that may not
  // write vehicle links: neither button is drawn (KAN-1649).
  onAdd?: () => void
  /** KAN-583 (ruling 2A): «Eintrag beenden» — ends a current entry now, or
   * cancels a planned one (it stays as «planned, never started»). Offered
   * only when the session may write vehicle links (KAN-430). */
  canEndEntry?: boolean
  onEndEntry?: (row: ContactVehicleRead) => Promise<void>
  /** The toolbar's refresh: the host reads the tab's rows again. */
  onRefresh?: () => void
  refreshing?: boolean
}) {
  const { t } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const navigate = useNavigate()
  const { density } = useUiPreferencesContext()
  const [endingId, setEndingId] = useState<string | null>(null)
  const [endError, setEndError] = useState<string | null>(null)
  const sortedBy = useGridSortedByLabel()
  const filterFields = useMemo(() => buildContactVehicleFilterFields(t), [t])
  const grid = useBrowserTabGrid(
    { gridKey: 'contact.vehicles', filtersParam: 'vehiclesFilters', sortParam: 'vehiclesSort' },
    filterFields,
    useCallback((stored: FilterPredicate[]) => offeredPredicates(stored, filterFields), [filterFields]),
  )

  const endEntry = async (row: ContactVehicleRead) => {
    if (!onEndEntry || endingId) return
    setEndingId(row.id)
    setEndError(null)
    try {
      await onEndEntry(row)
    } catch (err) {
      setEndError(noAnswerText(t, err) ?? t('contactDetail.vehicles.endEntryError'))
    } finally {
      setEndingId(null)
    }
  }

  const readsStock = useReadsScreen('/stock')
  const hasVehicleMergeCopy = vehicles.some((row) => row.mergedIntoVehicleId)
  const columns: GridColumnDef<ContactVehicleRead>[] = useMemo(
    () => [
      { id: 'vin', header: t('contactDetail.vehicles.columns.vin'), cell: ({ row }) => row.original.vehicle.vin ?? '—', meta: { mono: true, fitChars: VIN_LENGTH, sortField: 'vin', sortValue: (row) => row.vehicle.vin ?? '' } },
      {
        id: 'vehicle',
        header: t('contactDetail.vehicles.columns.vehicle'),
        // KAN-49 / FR-19 amendment — a vehicle currently in the group's
        // own stock carries a link to its stock item, beside the vehicle
        // label (not its own column: it's a fact ABOUT this vehicle, same
        // idea as the roles, not another row-level attribute).
        cell: ({ row }) => {
          const { stockItem } = row.original
          return (
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              {vehicleLabel(row.original.vehicle, t('contactDetail.vehicles.unknownVehicle'))}
              {/* C-F (KAN-10, FR-C-15) — Contact 360 reaches a configuration
                  THROUGH THE VEHICLE: its Specification tab. A configuration
                  has no contact; a contact-keyed route would be a second
                  ownership link competing with VehicleParty. */}
              <Link
                className={DG_CELL_LINK_CLASS}
                to={`/vehicles/${row.original.vehicle.id}?tab=specification`}
                title={t('contactDetail.vehicles.specification')}
                aria-label={t('contactDetail.vehicles.specification')}
                style={{ display: 'inline-flex', color: 'inherit' }}
              >
                <FileText size={14} />
              </Link>
              {/* KAN-872: a user who does not read Lager sees that the car stands there, without the link. */}
              {stockItem &&
                (readsStock ? (
                  <Link
                    className={DG_CELL_LINK_CLASS}
                    to={`/stock/${stockItem.id}`}
                    title={t('contactDetail.vehicles.inStockTitle', { stockNumber: stockItem.stockNumber })}
                    style={{ display: 'inline-flex', color: 'inherit' }}
                  >
                    <Warehouse size={14} />
                  </Link>
                ) : (
                  <span
                    role="img"
                    aria-label={t('contactDetail.vehicles.inStockTitle', { stockNumber: stockItem.stockNumber })}
                    title={t('contactDetail.vehicles.inStockTitle', { stockNumber: stockItem.stockNumber })}
                    style={{ display: 'inline-flex' }}
                  >
                    <Warehouse size={14} aria-hidden />
                  </span>
                ))}
            </span>
          )
        },
        // KAN-347: fixed like the role column beside it, so the label and its two icons are never clipped.
        meta: { width: 260, sortField: 'vehicle', sortValue: (row) => vehicleLabel(row.vehicle, '') },
      },
      {
        id: 'role',
        header: t('contactDetail.vehicles.columns.role'),
        // KAN-347 (ADR-064): a row a contact merge kept closed at its own
        // start (KAN-177) is not an ordinary ended role — it says so beside
        // the role, and links to the contact it was merged into.
        cell: ({ row }) => {
          const { role, mergedIntoContactId, mergedIntoVehicleId, mergedIntoVehicleVin } = row.original
          const label = translatedVehiclePartyRoleLabel(t, role)
          // KAN-680 (Anto, 2026-11-13, A): a row a vehicle merge kept as
          // history (KAN-672) says which record the car lives on now, and
          // links it.
          if (mergedIntoVehicleId) {
            return (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                {label}
                <Link
                  className={DG_CELL_LINK_CLASS}
                  to={`/vehicles/${mergedIntoVehicleId}`}
                  title={t('contactDetail.vehicles.mergedIntoVehicleTitle')}
                  style={{ display: 'inline-flex', textDecoration: 'none' }}
                >
                  <Badge tone="slate">
                    {t('contactDetail.vehicles.mergedIntoVehicle', { vin: mergedIntoVehicleVin ?? '—' })}
                  </Badge>
                </Link>
              </span>
            )
          }
          // KAN-644 (Anto, 2026-11-12, A): a holder whose start is still to
          // come is upcoming, not current — «ab <date>» beside the role.
          // KAN-583 (1A): a planned entry cancelled before it began says so.
          if (!mergedIntoContactId && isUpcoming(row.original)) {
            return (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                {label}
                <Badge tone="informational">{t('contactDetail.vehicles.upcoming', { date: formatDate(row.original.effectiveFrom, locale) })}</Badge>
              </span>
            )
          }
          if (!mergedIntoContactId && isPlannedNeverStarted(row.original)) {
            return (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                {label}
                <Badge tone="slate">{t('contactDetail.vehicles.plannedNeverStarted')}</Badge>
              </span>
            )
          }
          if (!mergedIntoContactId) return label
          return (
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              {label}
              <Link className={DG_CELL_LINK_CLASS} to={`/contacts/${mergedIntoContactId}`} title={t('contactDetail.vehicles.mergedIntoTitle')} style={{ display: 'inline-flex', textDecoration: 'none' }}>
                <Badge tone="slate">{t('contactDetail.vehicles.mergedInto')}</Badge>
              </Link>
            </span>
          )
        },
        // Wide enough for the longest role beside the merge badge (FR «Fusionné», DE «Zusammengeführt»);
        // KAN-680: wider while a vehicle-merge copy is on the page, whose mark names a VIN.
        meta: { width: hasVehicleMergeCopy ? 460 : 240, sortField: 'role', sortValue: (row) => translatedVehiclePartyRoleLabel(t, row.role) },
      },
      {
        id: 'effectiveFrom',
        header: t('contactDetail.vehicles.columns.since'),
        cell: ({ row }) => formatDate(row.original.effectiveFrom, locale),
        meta: { align: 'right', sortField: 'effectiveFrom', sortValue: (row) => row.effectiveFrom },
      },
      {
        id: 'effectiveTo',
        header: t('contactDetail.vehicles.columns.until'),
        cell: ({ row }) => (row.original.effectiveTo ? formatDate(row.original.effectiveTo, locale) : '—'),
        meta: { align: 'right', sortField: 'effectiveTo', sortValue: (row) => row.effectiveTo },
      },
      {
        // KAN-49 / FR-19 — the OTHER parties on this same car (owner=
        // leasing co, keeper=employer, driver=employee can all be true
        // at once). Renders nothing — not "—", not "null" — when there
        // are none (exit criterion 6), each name linking to that
        // contact's own record.
        id: 'otherParties',
        header: t('contactDetail.vehicles.columns.otherParties'),
        cell: ({ row }) => {
          const others = row.original.otherParties ?? []
          if (others.length === 0) return null
          return (
            <span style={{ display: 'inline-flex', flexWrap: 'wrap', gap: '4px 6px' }}>
              {others.map((party, index) => (
                // Keyed by contactId + role, not contactId alone: one
                // contact can legitimately hold two open roles at once
                // on the same vehicle (e.g. owner and keeper), which
                // would otherwise collide.
                <span key={`${party.contactId}-${party.role}`}>
                  {translatedVehiclePartyRoleLabel(t, party.role)}:{' '}
                  <Link className={DG_CELL_LINK_CLASS} to={`/contacts/${party.contactId}`}>{party.displayName}</Link>
                  {party.effectiveFrom && isUpcoming({ effectiveFrom: party.effectiveFrom })
                    ? ` (${t('contactDetail.vehicles.upcoming', { date: formatDate(party.effectiveFrom, locale) })})`
                    : ''}
                  {index < others.length - 1 ? ' ·' : ''}
                </span>
              ))}
            </span>
          )
        },
        // KAN-644: wide enough for a name with its «ab <date>».
        meta: {
          width: 420,
          sortField: 'otherParties',
          sortValue: (row) => (row.otherParties ?? []).map((party) => party.displayName).join(' · '),
        },
      },
    ],
    [t, locale, hasVehicleMergeCopy, readsStock]
  )
  const { sort, predicates } = grid
  const sortableIds = useMemo(() => new Set(columns.map((c) => c.id as string)), [columns])
  const rows = useMemo(
    () => sortRowsInBrowser(filterContactVehicles(vehicles, predicates, filterFields, locale), sort, columns, locale),
    [vehicles, predicates, filterFields, sort, columns, locale],
  )

  return (
    <>
      {endError && (
        <Alert color="red" role="alert" mb="xs">
          {endError}
        </Alert>
      )}
      {onAdd && (
        <Group justify="flex-end" mb="xs">
          <Button size="xs" variant="default" leftSection={<Plus size={14} />} onClick={onAdd}>
            {t('contactDetail.vehicles.addAction')}
          </Button>
        </Group>
      )}
      <DataGrid<ContactVehicleRead>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        rowHref={vehicleRowHref}
        linkComponent={Link}
        rowMenuLinkLabels={rowMenuLinkLabels}
        rowActions={(row) => ({
          navigate: [
            {
              label: t('contactDetail.vehicles.openVehicle'),
              icon: <ExternalLink size={16} />,
              onClick: () => navigate(vehicleRowHref(row)),
            },
          ],
          // KAN-583: «Eintrag beenden» only for a holding row the session may end.
          ...(canEndEntry && onEndEntry && !row.mergedIntoContactId && !row.mergedIntoVehicleId && holdsNowOrLater(row)
            ? {
                destructive: [
                  {
                    label: t('contactDetail.vehicles.endEntry'),
                    icon: <CalendarX size={16} />,
                    onClick: () => void endEntry(row),
                    disabled: endingId === row.id,
                  },
                ],
              }
            : {}),
        })}
        sort={sort}
        onSortChange={grid.setSort}
        density={density}
        loading={loading}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        error={error}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={predicates.length > 0}
        labels={{ ...dataGridLabels, sortedBy }}
        toolbar={grid.toolbar({ count: loading ? null : vehicles.length, onRefresh, refreshing, sortableIds, panel: (close, fieldId) => <GridFilterPanel fields={filterFields} onClose={close} initialFieldId={fieldId} {...grid.panelProps(sortableIds)} /> })}
        headingFilters={grid.headingFilters(sortableIds)}
        emptyFilteredState={tabEmptyFiltered(t, { icon: <Car size={24} />, onClear: grid.clearFilters })}
        emptyState={{
          icon: <Car size={24} />,
          title: t('contactDetail.vehicles.emptyState.title'),
          description: t('contactDetail.vehicles.emptyState.description'),
          action: onAdd && (
            <Button size="xs" onClick={onAdd}>
              {t('contactDetail.vehicles.addAction')}
            </Button>
          ),
        }}
      />
    </>
  )
}
