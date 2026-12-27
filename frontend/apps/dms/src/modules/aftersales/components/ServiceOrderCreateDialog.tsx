import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Alert, Anchor, Button, Group, Select, Stack, Text, TextInput, UnstyledButton } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Car, CircleAlert, Plus, ScanSearch, User } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, FormDialog, Picker, radius, slate, spacing, useOverlay, type PickerRow } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type {
  CarBeforeVinOptionsRead,
  CarInHouseRead,
  ConfigurationRead,
  ContactPage,
  ContactVehiclePage,
  LocationList,
  ServiceOrderCreate,
  ServiceOrderRead,
  VehicleMdmRead,
  VehiclePartyAllocationRead,
  VehicleSearchResult,
} from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useFieldHint } from '../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { contactName } from '../../../shared/displayNames'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { ConfiguratorOverlay, HostCommitError, VehicleCreateDialog, holdersOf, vehicleLabel } from '../../vehicle'
import { WholeWords } from './WholeWords'
import { ContactChooseDialog, type ChosenContact } from './ContactChooseDialog'
import { ContactOrdersLine } from './ContactOrdersLine'
import { PlateQuestion } from './order-detail/PlateQuestion'
import { knownCar } from './order-detail/usePlateAnswer'
import { isSwissPlate, plateKey, useKnownCars } from './useKnownCars'

interface ServiceOrderCreateDialogProps {
  opened: boolean
  onClose: () => void
  onCreated: (order: ServiceOrderRead) => void
}

interface ChosenVehicle {
  /** The vehicle record's id, or — before the car's VIN (KAN-862) — its configuration's. */
  id: string
  label: string
  beforeVin?: boolean
  /** KAN-942: the plate the desk searched for, which found the car or which the new car takes over;
   * absent when the car was not chosen by its plate. */
  plate?: string
}

type PartyRole = 'contact' | 'invoiceRecipient' | 'driver'

const SEARCH_LIMIT = '8'
// The shortest plate the exact «car in the house» lookup is asked for.
const MIN_PLATE = 2

/** A car before its VIN as the configurator named it (brand, model, type), each part said once
 * (`vehicleLabel`, KAN-1004); the plate stands beside it. */
function configurationName(configuration: Pick<ConfigurationRead, 'brandDisplayName' | 'modelGroupName' | 'variantName' | 'catalogueVariantLabel'>): string {
  const name = vehicleLabel([configuration.brandDisplayName, configuration.modelGroupName, configuration.variantName])
  return name || configuration.catalogueVariantLabel || ''
}

/** Spaces and case ignored, as the server compares plates. */
function normalisedPlate(plate: string): string {
  return plate.replace(/\s+/g, '').toUpperCase()
}

/** A car before its VIN found by «find the car»: its configuration, whose plate the desk gives (the
 * configurator has no plate field; only a plate lookup fills it). */
interface FoundCar {
  configurationId: string
  version: number
  savedPlate: string
  name: string
}

function vehicleText(parts: (string | null | undefined)[]): string {
  return parts.filter((part): part is string => Boolean(part)).join(' · ')
}

/** KAN-950: a vehicle record's make and model, as the order names it; null while it is not matched. */
function carName(hit: { make?: string | null; model?: string | null }): string | null {
  const name = [hit.make, hit.model].filter(Boolean).join(' ')
  return name === '' ? null : name
}

/**
 * D2 «Neuer Auftrag» (KAN-810 criterion 1). One search field, «Kontrollschild,
 * Kontakt oder VIN», whose results mix vehicles (the vehicle register's one
 * search, `GET /v1/vehicle-mdm/search`) and contacts (`GET /v1/contacts`).
 * Picking a vehicle sets the car and proposes its current keeper (the vehicle's
 * party roles) as the ordering party; picking a contact sets the ordering party
 * and offers that contact's vehicles, or «Fahrzeug erfassen» through the
 * vehicle module's own create step. Then the order's heads: ordering party,
 * invoice recipient (the ordering party unless changed), driver (optional) and
 * the location (a choice only when the Betrieb has more than one active one).
 *
 * KAN-862 (ADR-242): a car whose VIN is not known yet is identified through the
 * configurator's «find the car» (`record` only, never typed by hand), its plate
 * required; the order then names that configuration. A car without its VIN that
 * is already in the house is offered by its exact plate — in the search, and
 * again after «find the car» — so a second order joins its stay (the desk confirms).
 *
 * KAN-942 (Anto, 2026-12-24): a plate the group's register knows on a car is asked about before the
 * order is saved, at the car the search found and under «Kontrollschild»: that car, a new one (the
 * plate carried over to it), or a Wechselschild (`useKnownCars`, `PlateQuestion`). The register
 * follows once the order is saved.
 *
 * The server decides every rule: a «Gesperrt» contact (check 2), a car that is
 * not identified (ruling 36), a merged contact — each refusal is shown as its
 * sentence (`apiRefusalText`). One Idempotency-Key per submission: a retry
 * replays the first answer, never a second order.
 */
export function ServiceOrderCreateDialog({ opened, onClose, onCreated }: ServiceOrderCreateDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const idempotency = useIdempotencyKey()
  const overlay = useOverlay()
  const hint = useFieldHint()
  const queryClient = useQueryClient()

  const [query, setQuery] = useState('')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  const [vehicle, setVehicle] = useState<ChosenVehicle | null>(null)
  const [contact, setContact] = useState<ChosenContact | null>(null)
  const [invoiceRecipient, setInvoiceRecipient] = useState<ChosenContact | null>(null)
  const [driver, setDriver] = useState<ChosenContact | null>(null)
  const [locationId, setLocationId] = useState<string | null>(null)
  const [holderNote, setHolderNote] = useState<'proposed' | 'none' | 'error' | null>(null)
  const [choosing, setChoosing] = useState<PartyRole | null>(null)
  const [vehicleCreateOpen, setVehicleCreateOpen] = useState(false)
  // KAN-862: the configurator is open over the dialog; the car «find the car» gave and its plate (the
  // desk's to give); the cars without their VIN in the house the desk said are not this one.
  const [configuring, setConfiguring] = useState(false)
  const [found, setFound] = useState<FoundCar | null>(null)
  const [plate, setPlate] = useState('')
  const [debouncedPlate] = useDebouncedValue(plate, 300)
  const [notThisCar, setNotThisCar] = useState<string[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [missing, setMissing] = useState(false)

  // KAN-942: the plate that is asked about: the one under «Kontrollschild», else the one searched for.
  const knownCars = useKnownCars({
    enabled: opened && vehicle !== null && (found === null || plateKey(debouncedPlate) === plateKey(plate)),
    plate: found !== null ? debouncedPlate : (vehicle?.plate ?? ''),
    configurationId: found === null && vehicle?.beforeVin ? vehicle.id : undefined,
  })
  const { known, reset: resetPlateAnswer } = knownCars
  // A new car on the plate, and the car chosen still is the one the search found: it is to be taken in.
  const newCarDue = knownCars.newCar && knownCars.cars.some((car) => car.vehicleId === vehicle?.id)
  // The order's car: the known car the desk confirmed, else the one chosen or identified.
  const orderCar: ChosenVehicle | null =
    known !== null
      ? { id: known.vehicleId, label: vehicleText([known.plate, carName(known), known.vin]) }
      : newCarDue
        ? null
        : vehicle !== null && !vehicle.beforeVin && knownCars.newCar
          ? { ...vehicle, label: vehicleText([knownCars.cars[0].plate, vehicle.label]) }
          : vehicle

  // The vehicle whose keeper is being read; anything else the advisor does cancels the proposal.
  const proposalFor = useRef<string | null>(null)
  useEffect(() => {
    if (!opened) return
    idempotency.renew()
    setQuery('')
    setVehicle(null)
    setContact(null)
    setInvoiceRecipient(null)
    setDriver(null)
    setLocationId(null)
    setHolderNote(null)
    setError(null)
    setMissing(false)
    setConfiguring(false)
    setFound(null)
    setPlate('')
    setNotThisCar([])
    resetPlateAnswer()
    proposalFor.current = null
  }, [opened, idempotency, resetPlateAnswer])

  const searching = opened && vehicle === null && contact === null
  const q = debouncedQuery.trim()
  const vehicleSearch = useQuery({
    queryKey: ['service-order-create', 'vehicles', q],
    queryFn: () => api.get<VehicleSearchResult>(`/vehicle-mdm/search?${new URLSearchParams({ q, limit: SEARCH_LIMIT }).toString()}`),
    enabled: searching && q.length > 0,
  })
  const contactSearch = useQuery({
    queryKey: ['service-order-create', 'contacts', q],
    queryFn: () => api.get<ContactPage>(`/contacts?${new URLSearchParams({ q, limit: SEARCH_LIMIT }).toString()}`),
    enabled: searching && q.length > 0,
  })
  // KAN-862: a car without its VIN in the house, by the exact plate typed (the workshop's own data).
  const inHouseSearch = useQuery({
    queryKey: ['service-order-create', 'car-in-house', q],
    queryFn: () => api.get<CarInHouseRead[]>(`/service-orders/car-in-house?${new URLSearchParams({ plate: q }).toString()}`),
    enabled: searching && q.length >= MIN_PLATE,
  })
  // KAN-862 (Anto, 2026-12-03): a typed car before its VIN only where the Betrieb has no auto-i-dat.
  const carBeforeVinOptions = useQuery({
    queryKey: ['service-order-create', 'car-before-vin'],
    queryFn: () => api.get<CarBeforeVinOptionsRead>('/service-orders/car-before-vin'),
    enabled: opened,
  })
  // The cars without their VIN in the house under the plate the desk gave «find the car»'s car (ADR-242
  // T7: the exact plate; the desk confirms). Keyed by the car and the plate, so a late answer never
  // lands on a newer choice.
  const offerQuery = (configurationId: string | undefined, normalised: string) => ({
    queryKey: ['service-order-create', 'car-in-house-offer', configurationId, normalised],
    queryFn: () => api.get<CarInHouseRead[]>(`/service-orders/car-in-house?${new URLSearchParams({ plate: normalised }).toString()}`),
  })
  const offerPlate = normalisedPlate(debouncedPlate)
  const inHouseOffer = useQuery({
    ...offerQuery(found?.configurationId, offerPlate),
    enabled: opened && found !== null && offerPlate.length >= MIN_PLATE,
  })
  const openOffers = (cars: CarInHouseRead[]) =>
    cars.filter(
      (car) => car.vehicleConfigurationId !== found?.configurationId && !notThisCar.includes(car.vehicleConfigurationId),
    )
  const offers = openOffers(found !== null && offerPlate === normalisedPlate(plate) ? (inHouseOffer.data ?? []) : [])
  const contactVehicles = useQuery({
    queryKey: ['service-order-create', 'contact-vehicles', contact?.id],
    queryFn: () => api.get<ContactVehiclePage>(`/contacts/${contact!.id}/vehicles`),
    enabled: opened && contact !== null && vehicle === null,
  })
  const locations = useQuery({
    queryKey: ['dealerships', dealershipId, 'locations', 'active'],
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations?active=true`),
    enabled: opened && dealershipId !== '',
  })
  const activeLocations = useMemo(() => locations.data?.items ?? [], [locations.data])
  // One active location: the order is there, nothing to choose.
  const effectiveLocationId = activeLocations.length === 1 ? activeLocations[0].id : locationId

  const searchRows = useMemo((): PickerRow[] => {
    const rows: PickerRow[] = []
    for (const car of inHouseSearch.data ?? []) {
      // The car's name leads with its plate (the order's label): shown once, as the identifier.
      const prefix = `${car.plate} · `
      rows.push({
        id: `h:${car.vehicleConfigurationId}`,
        identifier: car.plate,
        label: car.vehicleLabel.startsWith(prefix) ? car.vehicleLabel.slice(prefix.length) : car.vehicleLabel,
        sublabel: t('serviceOrders.create.inHouseRow', { orders: car.orders.map((o) => o.orderNumber).join(', ') }),
      })
    }
    const result = vehicleSearch.data
    // KAN-950: every vehicle hit names the car — make and model (the record's catalogue match)
    // beside its VIN or plate, its vehicle number below; a record not matched yet keeps the number.
    const vehicleRow = (hit: { make?: string | null; model?: string | null; vin: string; vehicleNumber: string }, plate: string | null) => {
      const name = carName(hit)
      const number = t('serviceOrders.create.vehicleRow', { vehicleNumber: hit.vehicleNumber })
      if (plate) return { identifier: plate, label: name ? `${name} · ${hit.vin}` : hit.vin, sublabel: number }
      return { identifier: hit.vin, label: name ?? number, sublabel: name ? number : undefined }
    }
    if (result?.resolved) {
      const hit = result.resolved
      rows.push({ id: `v:${hit.id}`, ...vehicleRow(hit, hit.currentPlate) })
    }
    for (const candidate of result?.pickerCandidates ?? []) {
      rows.push({ id: `v:${candidate.id}`, ...vehicleRow(candidate, candidate.plate) })
    }
    for (const item of result?.filtered.items ?? []) {
      // KAN-1270: an ordinary result names its current plate too (the caller's group's register, KAN-1168).
      rows.push({ id: `v:${item.id}`, ...vehicleRow(item, item.plate ?? null) })
    }
    for (const found of contactSearch.data?.items ?? []) {
      rows.push({
        id: `c:${found.id}`,
        label: contactName(found),
        sublabel: t('serviceOrders.create.contactRow', { contactNumber: found.contactNumber }),
      })
    }
    return rows
  }, [inHouseSearch.data, vehicleSearch.data, contactSearch.data, t])

  // A picked vehicle proposes its current keeper («Halter») as the ordering party — unless the
  // advisor chose one, or started over, while the keeper was being read.
  const proposeHolder = async (vehicleId: string) => {
    proposalFor.current = vehicleId
    try {
      const parties = await api.get<VehiclePartyAllocationRead[]>(`/vehicle-mdm/${vehicleId}/party-roles`)
      if (proposalFor.current !== vehicleId) return
      const keeper = parties.find((party) => party.role === 'keeper' && party.effectiveTo === null)
      if (keeper) {
        setContact({ id: keeper.contactId, label: keeper.displayName?.trim() || t('serviceOrders.create.unnamedContact') })
        setHolderNote('proposed')
      } else {
        setHolderNote('none')
      }
    } catch {
      if (proposalFor.current === vehicleId) setHolderNote('error')
    } finally {
      if (proposalFor.current === vehicleId) proposalFor.current = null
    }
  }

  const pickRow = (row: PickerRow) => {
    const [kind, id] = [row.id.slice(0, 1), row.id.slice(2)]
    if (kind === 'v') {
      const byPlate = row.identifier && isSwissPlate(row.identifier) && plateKey(row.identifier) === plateKey(query)
      setVehicle({ id, label: vehicleText([row.identifier, row.label]), plate: byPlate ? row.identifier : undefined })
      void proposeHolder(id)
    } else if (kind === 'h') {
      // A car without its VIN in the house: the order joins its stay; it has no keeper on record.
      proposalFor.current = null
      setVehicle({ id, label: vehicleText([row.identifier, row.label]), beforeVin: true, plate: row.identifier })
    } else {
      proposalFor.current = null
      setContact({ id, label: row.label })
    }
  }

  // The plate searched for goes with the new car, so nobody types it twice.
  const carriedPlate = vehicle?.plate ?? (isSwissPlate(query) ? query.trim() : undefined)

  // «Fahrzeug erfassen»: the new car takes the plate it was searched by. A VIN that names a car the
  // plate is on already is that car.
  const pickCreated = (created: VehicleMdmRead) => {
    const already = knownCars.cars.find((car) => car.vehicleId === created.id)
    if (already) knownCars.choose(knownCar(already))
    setVehicle({ id: created.id, label: vehicleText([created.vin, created.vehicleNumber]), plate: carriedPlate })
  }

  const answerPlate = (value: string) => {
    knownCars.choose(value)
    const chosen = knownCars.cars.find((car) => knownCar(car) === value)
    // Another car than the one chosen so far: its own keeper is proposed, never over the desk's choice.
    if (chosen && chosen.vehicleId !== vehicle?.id && (contact === null || holderNote === 'proposed')) {
      setContact(null)
      setHolderNote(null)
      void proposeHolder(chosen.vehicleId)
    }
  }

  // KAN-862: «find the car» — the configurator in mode record; typed only where the Betrieb has no
  // auto-i-dat (Anto, 2026-12-03). A car with its VIN is chosen among the vehicles (ADR-242 (1)).
  // Async: a refusal is a rejected promise, as every path of the overlay expects (its reuse path wraps the call).
  const commitFoundCar = async (configuration: ConfigurationRead) => {
    if (configuration.vin || configuration.vehicleId) {
      throw new HostCommitError(t('serviceOrders.create.beforeVin.hasVin'))
    }
    overlay.pop() // the entry's onClose ends `configuring`
    proposalFor.current = null
    setVehicle({ id: configuration.id, label: configurationName(configuration), beforeVin: true })
    setFound({
      configurationId: configuration.id,
      version: configuration.version,
      savedPlate: configuration.licencePlate?.trim() ?? '',
      name: configurationName(configuration),
    })
    setPlate(vehicle?.plate ?? (configuration.licencePlate?.trim() || (carriedPlate ?? '')))
    setNotThisCar([])
    setError(null)
  }

  const findTheCar = () => {
    setConfiguring(true)
    overlay.push({
      key: 'configurator-service-order',
      // The kit's close button and Escape pop the entry: this is where the dialog comes back.
      onClose: () => setConfiguring(false),
      content: (
        <ConfiguratorOverlay
          allowedModes={['record']}
          allowManual={carBeforeVinOptions.data?.typedCarAllowed ?? false}
          onCommitted={commitFoundCar}
          onClose={() => overlay.pop()}
        />
      ),
    })
  }

  const takeCarInHouse = (car: CarInHouseRead) => {
    setVehicle({ id: car.vehicleConfigurationId, label: car.vehicleLabel, beforeVin: true, plate: car.plate })
    setFound(null)
    setPlate('')
    setNotThisCar([])
  }

  const createVehicleButton = (
    <Button size="xs" variant="default" leftSection={<Plus size={14} />} onClick={() => setVehicleCreateOpen(true)}>
      {t('serviceOrders.create.createVehicle')}
    </Button>
  )

  const withoutVinButton = (
    <Button size="xs" variant="default" leftSection={<ScanSearch size={14} />} onClick={findTheCar}>
      {t('serviceOrders.create.withoutVin')}
    </Button>
  )

  const startOver = () => {
    proposalFor.current = null
    setQuery('')
    setVehicle(null)
    setContact(null)
    setInvoiceRecipient(null)
    setDriver(null)
    setHolderNote(null)
    setError(null)
    setMissing(false)
    setFound(null)
    setPlate('')
    setNotThisCar([])
    resetPlateAnswer()
  }

  const plateMissing = found !== null && plate.trim() === ''
  const offerOpen = known === null && offers.length > 0
  const missingShown = missing
    ? [
        !vehicle && t('serviceOrders.create.missing.vehicle'),
        newCarDue && t('serviceOrders.create.missing.newCar'),
        !contact && t('serviceOrders.create.missing.contact'),
        !effectiveLocationId && t('serviceOrders.create.missing.location'),
        plateMissing && t('serviceOrders.create.missing.plate'),
        offerOpen && t('serviceOrders.create.missing.inHouseAnswer'),
        knownCars.open && t('serviceOrders.create.missing.plateAnswer'),
      ].filter((line): line is string => typeof line === 'string')
    : []

  const submit = async () => {
    if (!orderCar || !contact || !effectiveLocationId || plateMissing || offerOpen || knownCars.open) {
      setMissing(true)
      return
    }
    setMissing(false)
    setSubmitting(true)
    setError(null)
    try {
      // ADR-242 T12: an offer is answered before the order — also one whose lookup has not answered
      // yet (a submit right after typing the plate): the plate as it stands now is asked first.
      const typed = found !== null ? normalisedPlate(plate) : ''
      if (found !== null && known === null && typed.length >= MIN_PLATE) {
        // KAN-993: asked now, never answered from the cache (the app's freshness is 30 s).
        const cars = await queryClient.fetchQuery({ ...offerQuery(found.configurationId, typed), staleTime: 0 })
        if (openOffers(cars).length > 0) {
          setMissing(true)
          return
        }
      }
      // KAN-942: so is the plate that is on a known car.
      const plateFields = await knownCars.confirm(found !== null ? plate : (vehicle?.plate ?? ''), orderCar.beforeVin === true)
      if (plateFields === null) {
        setMissing(true)
        return
      }
      // KAN-862: the plate the desk gave is the configuration's (the car's name leads with it); written
      // first, under the configuration's version. A retry after a refused order finds it saved.
      if (found !== null && known === null && plate.trim() !== found.savedPlate) {
        const saved = await api.patch<ConfigurationRead>(
          `/configurations/${found.configurationId}`,
          { licencePlate: plate.trim() },
          { 'If-Match': String(found.version) },
        )
        setFound({ ...found, version: saved.version, savedPlate: saved.licencePlate?.trim() ?? '' })
      }
      const body: ServiceOrderCreate = {
        locationId: effectiveLocationId,
        contactId: contact.id,
        // KAN-862: a car before its VIN is named by its configuration.
        ...(orderCar.beforeVin ? { vehicleConfigurationId: orderCar.id } : { vehicleId: orderCar.id }),
        ...plateFields,
        // Left out, the invoice recipient is the ordering party (the server's default).
        ...(invoiceRecipient ? { invoiceRecipientContactId: invoiceRecipient.id } : {}),
        ...(driver ? { driverContactId: driver.id } : {}),
      }
      const created = await api.post<ServiceOrderRead>('/service-orders', body, idempotency.headers(body))
      idempotency.renew()
      onCreated(created)
    } catch (err) {
      if (holdersOf(err)) {
        // The plate went onto another car this very moment: the question itself, no refusal beside it.
        knownCars.refetch()
        setMissing(true)
        return
      }
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  const roleTitle: Record<PartyRole, string> = {
    contact: t('serviceOrder.overview.contact'),
    invoiceRecipient: t('serviceOrder.overview.invoiceRecipient'),
    driver: t('serviceOrder.overview.driver'),
  }

  const headRow = (role: PartyRole, value: ChosenContact | null, shown: string | null, extra?: ReactNode) => (
    <Group justify="space-between" wrap="nowrap" key={role}>
      <Stack gap={0}>
        <Text size="xs" c="dimmed">
          {role === 'driver' ? t('serviceOrder.overview.driverOptional') : roleTitle[role]}
        </Text>
        <Text size="sm" fw={500} data-testid={`head-${role}`}>
          {shown ?? value?.label ?? t('common.notSet')}
        </Text>
      </Stack>
      <Group gap="xs" wrap="nowrap">
        {extra}
        <Button size="xs" variant="default" onClick={() => setChoosing(role)} aria-label={t('serviceOrder.overview.changeTitle', { role: roleTitle[role] })}>
          {t('serviceOrder.overview.change')}
        </Button>
      </Group>
    </Group>
  )

  // KAN-1668: is something of theirs already here? The numbers open a new tab: the dialog keeps what was typed.
  const contactOrders = contact && <ContactOrdersLine contactId={contact.id} name={contact.label} newTab />

  const searchFailed = vehicleSearch.isError || contactSearch.isError || inHouseSearch.isError

  return (
    <>
      <FormDialog
        opened={opened && !vehicleCreateOpen && !configuring}
        // KAN-1653: the contact is chosen in a dialog in front of this one, which stays open beneath:
        // the focus is in the front dialog, then back on the «Ändern» it came from.
        covered={choosing !== null}
        onClose={onClose}
        title={t('serviceOrders.create.title')}
        onSubmit={submit}
        submitLabel={t('serviceOrders.create.submit')}
        cancelLabel={t('common.cancel')}
        submitting={submitting}
        size="lg"
      >
        {vehicle === null && contact === null && (
          <Stack gap="xs">
            <Text size="xs" fw={600} c="dimmed" tt="uppercase">
              {t('serviceOrders.create.searchLabel')}
            </Text>
            <Picker
              rows={searchRows}
              query={query}
              onQueryChange={setQuery}
              onSelect={pickRow}
              loading={vehicleSearch.isFetching || contactSearch.isFetching || inHouseSearch.isFetching}
              inputLabel={t('serviceOrders.create.searchLabel')}
              placeholder={t('serviceOrders.create.searchPlaceholder')}
              emptyLabel={q ? t('serviceOrders.create.noMatches') : t('serviceOrders.create.typeToSearch')}
              // KAN-950: shown only while car and ordering party are both missing; what is missing is
              // said once, in the alert below.
              error={missing}
              onCreateNew={() => setVehicleCreateOpen(true)}
              createLabel={t('serviceOrders.create.createVehicle')}
            />
            <Group gap="xs">{withoutVinButton}</Group>
            {searchFailed && (
              <Text size="sm" c="red" role="alert">
                {t('serviceOrders.create.searchError')}
              </Text>
            )}
          </Stack>
        )}

        {vehicle === null && contact !== null && (
          <Stack gap="xs">
            <Text size="sm" fw={600}>
              {t('serviceOrders.create.contactVehicles', { name: contact.label })}
            </Text>
            {contactOrders}
            {(contactVehicles.data?.items ?? [])
              .filter((row) => row.effectiveTo === null)
              .map((row) => {
                const name = vehicleLabel([row.vehicle.make, row.vehicle.model])
                const label = vehicleText([name || null, row.vehicle.vin, row.vehicle.vehicleNumber])
                return (
                  <UnstyledButton
                    key={row.id}
                    onClick={() => setVehicle({ id: row.vehicleId, label })}
                    style={{ padding: spacing.sm, borderRadius: radius.sm, border: `1px solid ${slate[2]}` }}
                  >
                    <Group gap="xs" wrap="nowrap">
                      <Car size={16} />
                      <Text size="sm">{label}</Text>
                    </Group>
                  </UnstyledButton>
                )
              })}
            {contactVehicles.isSuccess && contactVehicles.data.items.filter((row) => row.effectiveTo === null).length === 0 && (
              <Text size="sm" c="dimmed">
                {t('serviceOrders.create.noContactVehicles')}
              </Text>
            )}
            <Group gap="sm">
              {createVehicleButton}
              {withoutVinButton}
              <Anchor component="button" type="button" size="sm" onClick={startOver}>
                {t('serviceOrders.create.otherVehicle')}
              </Anchor>
            </Group>
          </Stack>
        )}

        {vehicle !== null && (
          <Stack gap="sm">
            {/* KAN-1228: an identifier never breaks inside itself (a VIN, «F-000037» at its hyphen), and
                when label and link do not fit side by side the link moves below. */}
            <Group justify="space-between" wrap="wrap" gap="xs">
              <Group gap="xs" wrap="nowrap">
                <Car size={16} />
                <Stack gap={0}>
                  <Text size="xs" c="dimmed">
                    {t('serviceOrders.create.vehicle')}
                  </Text>
                  <Group gap={6} wrap="nowrap">
                    <Text size="sm" fw={500} data-testid="head-vehicle">
                      <WholeWords
                        text={orderCar?.label ?? t('serviceOrders.create.newCar', { plate: knownCars.cars[0]?.plate ?? '' })}
                      />
                    </Text>
                    {orderCar?.beforeVin && <Badge tone="warning">{t('serviceOrders.vinMissing.badge')}</Badge>}
                  </Group>
                </Stack>
              </Group>
              <Anchor component="button" type="button" size="sm" onClick={startOver}>
                {t('serviceOrders.create.otherVehicle')}
              </Anchor>
            </Group>
            {found !== null && (
              <TextInput
                {...hint(t('serviceOrders.create.beforeVin.plate'), t('serviceOrders.create.beforeVin.plateHint'))}
                value={plate}
                onChange={(event) => setPlate(event.currentTarget.value)}
                required
                maxLength={16}
                error={missing && plateMissing ? t('serviceOrders.create.missing.plate') : undefined}
              />
            )}
            {knownCars.cars.length > 0 && (
              <PlateQuestion
                plate={knownCars.cars[0].plate}
                title={t('serviceOrders.plateQuestion.knownTitle')}
                question={{
                  holders: knownCars.cars,
                  answer: knownCars.answer,
                  unanswered: missing && knownCars.open,
                  choose: answerPlate,
                }}
              />
            )}
            {newCarDue && (
              <Stack gap="xs" data-testid="new-car-intake">
                <Text size="sm">{t('serviceOrders.create.takeInNewCar')}</Text>
                <Group gap="xs">
                  {createVehicleButton}
                  {withoutVinButton}
                </Group>
              </Stack>
            )}
            {(known === null ? offers : []).map((car) => (
              <Alert key={car.vehicleConfigurationId} color="yellow" data-testid="car-in-house-offer">
                <Stack gap="xs">
                  <Text size="sm">
                    {t('serviceOrders.create.inHouse.offer', {
                      plate: car.plate,
                      label: car.vehicleLabel,
                      orders: car.orders.map((o) => o.orderNumber).join(', '),
                    })}
                  </Text>
                  <Group gap="xs">
                    <Button size="xs" onClick={() => takeCarInHouse(car)}>
                      {t('serviceOrders.create.inHouse.use')}
                    </Button>
                    <Button
                      size="xs"
                      variant="default"
                      onClick={() => setNotThisCar((ids) => [...ids, car.vehicleConfigurationId])}
                    >
                      {t('serviceOrders.create.inHouse.keep')}
                    </Button>
                  </Group>
                </Stack>
              </Alert>
            ))}
            {holderNote === 'proposed' && (
              <Group gap={4}>
                <User size={14} color={slate[5]} />
                <Text size="xs" c="dimmed">
                  {t('serviceOrders.create.holderProposed')}
                </Text>
              </Group>
            )}
            {holderNote === 'none' && contact === null && (
              <Text size="xs" c="dimmed">
                {t('serviceOrders.create.noHolder')}
              </Text>
            )}
            {holderNote === 'error' && contact === null && (
              <Text size="xs" c="dimmed">
                {t('serviceOrders.create.holdersLoadError')}
              </Text>
            )}
            {headRow('contact', contact, null)}
            {contactOrders}
            {headRow('invoiceRecipient', invoiceRecipient ?? contact, null)}
            {headRow(
              'driver',
              driver,
              null,
              driver ? (
                <Button size="xs" variant="subtle" color="gray" onClick={() => setDriver(null)}>
                  {t('serviceOrder.overview.removeDriver')}
                </Button>
              ) : undefined,
            )}
            {activeLocations.length > 1 && (
              <Select
                label={t('serviceOrders.create.location')}
                data={activeLocations.map((location) => ({ value: location.id, label: location.name }))}
                value={locationId}
                onChange={setLocationId}
                required
                allowDeselect={false}
                // KAN-950: the field's red border; its sentence is in the alert below, said once.
                error={missing && !effectiveLocationId}
              />
            )}
            {locations.isSuccess && activeLocations.length === 0 && (
              <Text size="sm" c="red">
                {t('serviceOrders.create.noLocation')}
              </Text>
            )}
          </Stack>
        )}

        {/* KAN-950: what a submit found missing, as an alert with its icon (§ Forms), listing only
            what is still missing — it goes once everything is there. */}
        {missingShown.length > 0 && (
          <Alert color="red" role="alert" icon={<CircleAlert size={18} aria-hidden />} data-testid="order-create-missing">
            <Stack gap={2}>
              {missingShown.map((line) => (
                <Text key={line} size="sm">
                  {line}
                </Text>
              ))}
            </Stack>
          </Alert>
        )}
        {error !== null && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, error, 'serviceOrders.create.error')}
          </Alert>
        )}
      </FormDialog>

      <ContactChooseDialog
        opened={choosing !== null}
        title={choosing ? t('serviceOrder.overview.changeTitle', { role: roleTitle[choosing] }) : ''}
        onClose={() => setChoosing(null)}
        onChosen={(chosen) => {
          if (choosing === 'contact') {
            proposalFor.current = null
            setContact(chosen)
            // Another ordering party than the keeper: the «proposed» note no longer holds.
            setHolderNote(null)
          }
          if (choosing === 'invoiceRecipient') setInvoiceRecipient(chosen)
          if (choosing === 'driver') setDriver(chosen)
          setError(null)
          setChoosing(null)
        }}
      />

      <VehicleCreateDialog
        opened={vehicleCreateOpen}
        onClose={() => setVehicleCreateOpen(false)}
        onCreated={(created) => {
          setVehicleCreateOpen(false)
          pickCreated(created)
          if (contact === null) void proposeHolder(created.id)
        }}
      />
    </>
  )
}
