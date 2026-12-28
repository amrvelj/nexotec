import { useCallback, useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert } from '@mantine/core'
import { Car } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  Badge,
  CatalogueMatchBadge,
  DetailHeader,
  DetailTabs,
  useSetBreadcrumb,
  VehicleStatusBadge,
  type DetailTab,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useReadsScreen } from '../../../auth/useReadsScreen'
import { closeOnly } from '../../../shared/closeOnly'
import { holdsNowOrLater } from '../../../shared/partyPeriod'
import { buildVehicleRowMenu, readVehicleOpenAction, type VehicleOpenAction } from '../components/vehicleRowMenu'
import { IdentityTab } from '../components/vehicle-detail/IdentityTab'
import { PlatesTab } from '../components/vehicle-detail/PlatesTab'
import { EndPlateDialog, RecordPlateDialog, type RecordPlateRequest } from '../components/vehicle-detail/PlateDialogs'
import { SpecificationTab } from '../components/vehicle-detail/SpecificationTab'
import { OdometerTab } from '../components/vehicle-detail/OdometerTab'
import { AccessoriesTab } from '../components/vehicle-detail/AccessoriesTab'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { vehicleLabel } from '../vehicleLabels'
import type {
  ContactPage,
  OdometerSource,
  VehicleAccessoryRead,
  VehicleMdmDetailRead,
  VehicleOdometerReadingRead,
  VehiclePartyAllocationRead,
  VehiclePartyRole,
  VehiclePlateRead,
} from '../../../api/types'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { stockOpenState } from '../../stock'
import { useCanCreateValuation } from '../../valuation'
import { MergeVehicleDialog } from '../components/vehicle-detail/MergeVehicleDialog'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { PageLoading } from '../../../shared/PageLoading'

const DEFAULT_TAB = 'identity'

/**
 * FR-V-16 Vehicle 360 — the same DetailHeader/DetailTabs shell
 * ContactDetailPage already uses, with the vehicle's own field set and
 * tabs (Identity/Plates/Odometer/Accessories, and C-F's read-only
 * Specification). The header renders from `buildVehicleRowMenu` (ADR-061;
 * FR-V-16 as amended by KAN-468): primary «Allocate to contact», which
 * opens the Identity tab's contact picker; alternative «Request
 * valuation», a new valuation of this car (Sales only). There is no Edit:
 * the identity fields are inline.
 */
export function VehicleDetailPage() {
  const { id } = useParams<{ id: string }>()
  const { t } = useTranslation()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const queryClient = useQueryClient()
  const activeTab = searchParams.get('tab') ?? DEFAULT_TAB
  const [contactSearch, setContactSearch] = useState('')
  // The Identity tab's contact picker, opened from the header's primary too.
  const [allocating, setAllocating] = useState(false)
  // «Record odometer» / «Record accessory» open their tab with the form focused.
  const [formToFocus, setFormToFocus] = useState<'odometer' | 'accessories' | null>(null)
  const formFocusHandled = useCallback(() => setFormToFocus(null), [])
  // KAN-467 — «Kontrollschild erfassen» and «beenden» (Plates tab, overflow).
  const [recordingPlate, setRecordingPlate] = useState(false)
  const [endingPlate, setEndingPlate] = useState<VehiclePlateRead | null>(null)
  const navigate = useNavigate()
  // KAN-198 (D-A-04), KAN-872: valuations and the stock car only for a user who reads them.
  const readsValuations = useReadsScreen('/valuations')
  const canCreateValuation = useCanCreateValuation()
  const readsStock = useReadsScreen('/stock')

  const setActiveTab = (tab: string) => {
    patchSearchParams({ tab: tab === DEFAULT_TAB ? null : tab })
  }

  const vehicleQuery = useQuery({
    queryKey: ['vehicle-mdm', id],
    queryFn: () => api.get<VehicleMdmDetailRead>(`/vehicle-mdm/${id}`),
    enabled: Boolean(id),
  })
  const platesQuery = useQuery({
    queryKey: ['vehicle-mdm', id, 'plates'],
    queryFn: () => api.get<VehiclePlateRead[]>(`/vehicle-mdm/${id}/plates`),
    enabled: Boolean(id),
  })
  const odometerQuery = useQuery({
    queryKey: ['vehicle-mdm', id, 'odometer-readings'],
    queryFn: () => api.get<VehicleOdometerReadingRead[]>(`/vehicle-mdm/${id}/odometer-readings`),
    enabled: Boolean(id),
  })
  const accessoriesQuery = useQuery({
    queryKey: ['vehicle-mdm', id, 'accessories'],
    queryFn: () => api.get<VehicleAccessoryRead[]>(`/vehicle-mdm/${id}/accessories`),
    enabled: Boolean(id),
  })
  const partiesQuery = useQuery({
    queryKey: ['vehicle-mdm', id, 'party-roles'],
    queryFn: () => api.get<VehiclePartyAllocationRead[]>(`/vehicle-mdm/${id}/party-roles`),
    enabled: Boolean(id),
  })
  const formerPartiesQuery = useQuery({
    queryKey: ['vehicle-mdm', id, 'party-roles', 'closed'],
    queryFn: () => api.get<VehiclePartyAllocationRead[]>(`/vehicle-mdm/${id}/party-roles?include_closed=true`),
    enabled: Boolean(id),
  })
  const contactsQuery = useQuery({
    queryKey: ['contacts', 'picker', contactSearch],
    queryFn: () => api.get<ContactPage>(`/contacts?q=${encodeURIComponent(contactSearch)}&limit=10`),
    enabled: contactSearch.length > 0,
  })

  const vehicle = vehicleQuery.data
  // KAN-949: the car is named by its make and model (the record's catalogue match); the
  // vehicle number stays the business key beside the VIN, and names a record not yet matched.
  const carName = vehicle ? vehicleLabel([vehicle.make, vehicle.model]) : ''
  const title = vehicle ? carName || vehicle.vehicleNumber : null

  // KAN-63 — the breadcrumb must show the same human-readable label the
  // header's own <DetailHeader title> already renders, never the raw route
  // param — that used to leak the UUIDv7 primary key into the most
  // prominent chrome on the page.
  useSetBreadcrumb([
    t('shell.nav.masterData'),
    { label: t('shell.nav.vehicles'), href: '/vehicles' },
    title ?? t('vehicleDetail.header.vehicleFallback'),
  ])

  // KAN-266: one Idempotency-Key per submission of each create — a retry
  // after a failed save reuses it, so the server replays instead of writing
  // twice; a different request (another value, another vehicle: this screen
  // stays mounted when :id changes) gets a new one. Every successful write
  // of a kind renews that kind's key, so a key left by a create whose
  // response was lost never replays, creating nothing, for a later identical
  // value.
  const allocateKey = useIdempotencyKey()
  const odometerKey = useIdempotencyKey()
  const accessoryKey = useIdempotencyKey()
  const plateKey = useIdempotencyKey()

  const invalidatePartyRoles = () => {
    allocateKey.renew()
    void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', id, 'party-roles'] })
  }

  const saveField = async (patch: Record<string, unknown>) => {
    if (!vehicle || !id) return
    const updated = await api.patch<VehicleMdmDetailRead>(`/vehicle-mdm/${id}`, patch, { 'If-Match': String(vehicle.version) })
    queryClient.setQueryData(['vehicle-mdm', id], updated)
  }

  const reload = () => void vehicleQuery.refetch()

  const allocate = async (contactId: string, role: VehiclePartyRole) => {
    const path = `/vehicle-mdm/${id}/allocate`
    const body = { contactId, role }
    await api.post(path, body, allocateKey.headers([path, body]))
    invalidatePartyRoles()
  }

  // KAN-583 (ruling 2A): «Eintrag beenden» — the contact's Disconnect,
  // which ends a current entry now and cancels a planned one.
  const canEndPartyEntry = useCanWrite('contact_vehicle_links')
  // KAN-667: «VIN korrigieren» is the dealer manager's (KAN-557); a link anyone else could
  // only follow to a stock car that offers it nothing is not shown (KAN-430).
  const canCorrectVin = useCanWrite('stock_vin_correction')
  // KAN-1649: what changes the car — its fields, readings, accessories, plates, «Kontakt zuordnen»
  // and the merge (KAN-524: any user who may edit vehicles may merge; Anto, Q1 B).
  const canWriteVehicle = useCanWrite('vehicle_mdm')
  const [merging, setMerging] = useState(false)
  const afterMerge = (survivorId: string) => {
    setMerging(false)
    void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm'] })
    navigate(`/vehicles/${survivorId}`)
  }
  const endPartyEntry = async (party: VehiclePartyAllocationRead) => {
    await api.delete(`/contacts/${party.contactId}/vehicles/${party.id}`)
    invalidatePartyRoles()
  }

  const addOdometerReading = async (value: number, readingDate: string, source: OdometerSource) => {
    const path = `/vehicle-mdm/${id}/odometer-readings`
    const body = { value, readingDate, source }
    await api.post(path, body, odometerKey.headers([path, body]))
    odometerKey.renew()
    void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', id, 'odometer-readings'] })
  }

  const addAccessory = async (accessoryType: string, description: string, validFrom: string) => {
    const path = `/vehicle-mdm/${id}/accessories`
    const body = { accessoryType, description: description || null, validFrom }
    await api.post(path, body, accessoryKey.headers([path, body]))
    accessoryKey.renew()
    void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', id, 'accessories'] })
  }

  // The header's current plate (KAN-1129) is part of the car's own read: a plate recorded or
  // ended refreshes the list and that read, nothing else of the car.
  const invalidatePlates = () => {
    void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', id, 'plates'] })
    void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', id], exact: true })
  }

  const recordPlate = async (request: RecordPlateRequest) => {
    const path = `/vehicle-mdm/${id}/plates`
    await api.post(path, request, plateKey.headers([path, request]))
    plateKey.renew()
    invalidatePlates()
  }

  const endPlate = async (plate: VehiclePlateRead, validTo: string) => {
    await api.post(`/vehicle-mdm/${id}/plates/${plate.id}/end`, { validTo }, { 'If-Match': String(plate.version) })
    invalidatePlates()
  }

  const removeAccessory = async (accessoryId: string) => {
    await api.delete(`/vehicle-mdm/${id}/accessories/${accessoryId}`)
    accessoryKey.renew()
    void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', id, 'accessories'] })
  }

  const contactCandidates = useMemo(
    () =>
      (contactsQuery.data?.items ?? []).map((c) => ({
        id: c.id,
        label: c.contactType === 'business' ? (c.companyName ?? '') : `${c.firstName ?? ''} ${c.lastName ?? ''}`.trim(),
        sublabel: c.contactNumber,
      })),
    [contactsQuery.data],
  )

  const tabs: DetailTab[] = useMemo(
    () => [
      { id: 'identity', label: t('vehicleDetail.tabs.identity') },
      { id: 'plates', label: t('vehicleDetail.tabs.plates'), count: platesQuery.data?.length },
      { id: 'odometer', label: t('vehicleDetail.tabs.odometer'), count: odometerQuery.data?.length },
      { id: 'accessories', label: t('vehicleDetail.tabs.accessories'), count: accessoriesQuery.data?.length },
      { id: 'specification', label: t('vehicleDetail.tabs.specification') },
    ],
    [t, platesQuery.data, odometerQuery.data, accessoriesQuery.data],
  )

  const startAllocating = () => {
    setActiveTab('identity')
    setAllocating(true)
  }
  const startRecordingOdometer = () => {
    setActiveTab('odometer')
    setFormToFocus('odometer')
  }
  const startRecordingAccessory = () => {
    setActiveTab('accessories')
    setFormToFocus('accessories')
  }
  // The dialog opens once the Plates tab shows: opened in the same render as
  // the tab change, the router's navigation to the tab was lost (the list's
  // row menu → «Kontrollschild erfassen» landed on Identity with the dialog).
  const [plateDialogRequested, setPlateDialogRequested] = useState(false)
  const startRecordingPlate = () => {
    plateKey.renew()
    if (activeTab === 'plates') setRecordingPlate(true)
    else {
      setActiveTab('plates')
      setPlateDialogRequested(true)
    }
  }
  useEffect(() => {
    if (!plateDialogRequested || activeTab !== 'plates') return
    setPlateDialogRequested(false)
    setRecordingPlate(true)
  }, [plateDialogRequested, activeTab])
  const startAction: Record<VehicleOpenAction, () => void> = {
    allocate: startAllocating,
    recordOdometer: startRecordingOdometer,
    recordAccessory: startRecordingAccessory,
    recordPlate: startRecordingPlate,
    merge: () => setMerging(true),
  }

  // KAN-503 — the Vehicles list's row menu opens the car at the action
  // picked there (router state, never the URL). It runs once the vehicle has
  // loaded, exactly as the header's would, and the state is dropped: a reload,
  // Back or Forward never runs it again.
  const location = useLocation()
  const openAction = readVehicleOpenAction(location.state)
  const vehicleLoaded = Boolean(vehicleQuery.data)
  useEffect(() => {
    if (!openAction || !vehicleLoaded) return
    navigate({ pathname: location.pathname, search: location.search, hash: location.hash }, { replace: true, state: null })
    if (canWriteVehicle) startAction[openAction]()
    // startAction is recreated on every render; the action runs once per
    // navigation that carries it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openAction, vehicleLoaded])

  const rowMenu = buildVehicleRowMenu(
    t,
    {
      onAllocate: startAllocating,
      onRecordOdometer: startRecordingOdometer,
      onRecordAccessory: startRecordingAccessory,
      onRecordPlate: startRecordingPlate,
      onCopyVin: () => void navigator.clipboard.writeText(vehicle?.vin ?? ''),
      onRequestValuation: readsValuations && canCreateValuation && id ? () => navigate(`/valuations/new?vehicle=${id}`) : undefined,
      onMerge: () => setMerging(true),
    },
    { mayWriteVehicle: canWriteVehicle },
  )

  if (vehicleQuery.isLoading) return <PageLoading shape="record" />
  if (vehicleQuery.isError || !vehicle) {
    return (
      <Alert color="red" title={t('vehicleDetail.header.failedToLoad')}>
        {apiRefusalText(t, vehicleQuery.error, 'vehicleDetail.errors.somethingWentWrong')}
      </Alert>
    )
  }

  const heldInStock = vehicle.stockItem

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<Car size={24} />}
        title={title ?? vehicle.vehicleNumber}
        businessKey={carName ? `${vehicle.vehicleNumber} · ${vehicle.vin}` : vehicle.vin}
        badges={
          <>
            {/* KAN-1129 (ADR-361): the car's current Kontrollschild, shown where the car is. */}
            {vehicle.currentPlate && (
              // KAN-947: the kit's pill, as the stock detail header draws the same plate (KAN-1129).
              <span
                data-testid="vehicle-header-plate"
                aria-label={`${t('vehicleDetail.header.currentPlate')} ${vehicle.currentPlate}`}
                title={t('vehicleDetail.header.currentPlate')}
              >
                <Badge tone="slate">{vehicle.currentPlate}</Badge>
              </span>
            )}
            <VehicleStatusBadge status={vehicle.vehicleStatus} label={t(`vehiclesList.status.${vehicle.vehicleStatus}`)} />
            <CatalogueMatchBadge
              status={vehicle.catalogueMatchStatus}
              label={t(`vehiclesList.matchStatus.${vehicle.catalogueMatchStatus}`)}
            />
          </>
        }
        primaryAction={rowMenu.primary}
        alternativeAction={rowMenu.alternative}
        overflowActions={rowMenu.overflow}
      />

      <DetailTabs tabs={tabs} activeTab={activeTab} onTabChange={setActiveTab} />

      {activeTab === 'identity' && (
        <IdentityTab
          vehicle={vehicle}
          canWrite={canWriteVehicle}
          parties={partiesQuery.data ?? []}
          // KAN-644: a row ending later (a current holder until a planned handover)
          // is not former; a cancelled planned entry is (KAN-583).
          formerParties={(formerPartiesQuery.data ?? []).filter((p) => !holdsNowOrLater(p))}
          onSaveField={saveField}
          onReload={reload}
          onAllocate={allocate}
          canEndEntry={canEndPartyEntry}
          onEndEntry={endPartyEntry}
          stockItem={vehicle.stockItem}
          // KAN-667: the stock car opens at its «VIN korrigieren» (KAN-557), as
          // the Stock list's row menu opens it (router state, never the URL).
          onCorrectVinInStock={
            readsStock && heldInStock && canCorrectVin
              ? () => navigate(`/stock/${heldInStock.id}`, { state: stockOpenState('correctVin') })
              : undefined
          }
          allocating={allocating}
          onAllocatingChange={setAllocating}
          contactCandidates={contactCandidates}
          contactSearch={contactSearch}
          onContactSearchChange={setContactSearch}
          onContactOverlayClose={invalidatePartyRoles}
        />
      )}
      {activeTab === 'plates' && <PlatesTab
          plates={platesQuery.data ?? []}
          loading={platesQuery.isLoading}
          onRecord={canWriteVehicle ? startRecordingPlate : undefined}
          onEnd={canWriteVehicle ? setEndingPlate : undefined}
        />}
      <RecordPlateDialog opened={recordingPlate} onClose={() => setRecordingPlate(false)} onRecord={recordPlate} />
      <EndPlateDialog plate={endingPlate} onClose={() => setEndingPlate(closeOnly(endingPlate))} onEnd={endPlate} />
      <MergeVehicleDialog opened={merging} onClose={() => setMerging(false)} vehicle={vehicle} onMerged={afterMerge} />
      {activeTab === 'odometer' && (
        <OdometerTab
          readings={odometerQuery.data ?? []}
          loading={odometerQuery.isLoading}
          onAdd={canWriteVehicle ? addOdometerReading : undefined}
          focusRequested={formToFocus === 'odometer'}
          onFocusHandled={formFocusHandled}
        />
      )}
      {activeTab === 'accessories' && (
        <AccessoriesTab
          accessories={accessoriesQuery.data ?? []}
          loading={accessoriesQuery.isLoading}
          onAdd={canWriteVehicle ? addAccessory : undefined}
          onRemove={canWriteVehicle ? removeAccessory : undefined}
          focusRequested={formToFocus === 'accessories'}
          onFocusHandled={formFocusHandled}
        />
      )}
      {activeTab === 'specification' && <SpecificationTab vehicleId={vehicle.id} />}
    </div>
  )
}
