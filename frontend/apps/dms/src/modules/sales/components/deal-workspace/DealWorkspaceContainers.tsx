import { useEffect, useState, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Group, Stack, Text, TextInput, UnstyledButton } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { ChfInput, EmptyFieldLabel, OverviewCard, Picker, SalesStatusBadge, useOverlay, type PickerRow } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import { useReadsScreen } from '../../../../auth/useReadsScreen'
import { ContactCreateDialog, ContactPickerDialog } from '../../../contact'
import { OfferAccessoriesAndOptions } from '../OfferAccessoriesAndOptions'
import { PriceBuildUp } from '../PriceBuildUp'
import { ValuationCreateDialog, ValuationSourceMarker } from '../../../valuation'
import { ConfiguratorOverlay, HostCommitError, HostConfigurationCard } from '../../../vehicle'
import { asFigure } from '../../../../shared/numberEntry'
import { numberFieldError } from '../../../../shared/useDebouncedNumberField'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { LockedWhile } from './LockedWhile'
import { InventoryNumberLink } from './InventoryNumberLink'
import { depositRefusalText } from '../../depositRefusal'
import { hasTradeInCar } from '../../tradeInCar'
import { TradeInRemovalDialog } from './TradeInRemovalDialog'
import { useCardFocus } from './useCardFocus'
import { TradeInChangedError, useOpenedTradeIn } from './useOpenedTradeIn'
import type { DealSaveQueue } from '../../../../shared/useSaveQueue'
import { contactName } from '../../../../shared/displayNames'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { formatCurrencyChf, formatDate } from '../../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText, noAnswerText } from '../../../../shared/apiRefusal'
import { isVinRefusal } from '../../../../shared/vin'
import type {
  ConfigurationRead,
  ContactRead,
  SalesDealOwnerType,
  SalesPricedDealRead,
  StockItemPage,
  StockItemRead,
  TradeInRequest,
  ValuationRead,
} from '../../../../api/types'

/**
 * KAN-67 (ADR-083) — the vehicle, price build-up and trade-in containers of
 * FR-S-05's workspace, shared by the offer draft (OfferWorkspacePage) and a
 * pending contract (ContractDetailPage). The backend runs one edit path for
 * both (app/sales/services/deal_editing.py); these run one screen for both.
 * `ownerType` picks the route; every request body is the same.
 *
 * `patch` is the host's own autosave PATCH, sent through `save`. It rejects
 * when the server refuses the edit, and the host says why in the UI
 * language (confirmed elsewhere, stale version). The fire-and-forget
 * callers here only stop the rejection going unhandled; the configurator
 * turns it into its own error.
 *
 * `save` is the host's save queue (KAN-314, `useDealSaveQueue`): every
 * write that bumps the deal's version — the PATCH, line items, trade-in,
 * trade-in valuation — goes through it, so overlapping saves reach the
 * server one after the other, each with the version the previous one
 * returned, and a host that ends the edit (signing a contract) can wait for
 * them (KAN-288). It reads the deal's current version when the save is
 * sent, never from a render's closure, which is what lets the configurator
 * overlay call it from a closure that outlives the render it was made in.
 *
 * `canWrite` (KAN-1649, ADR-104): whether the user's role may write this deal.
 * Without it a container draws no write control and shows its values as text;
 * `readOnly` is the deal's own state, whose controls stay, disabled (ADR-061).
 */
export interface DealContainerProps<D extends SalesPricedDealRead> {
  ownerType: SalesDealOwnerType
  deal: D
  patch: (patch: Record<string, unknown>) => Promise<void>
  save: DealSaveQueue<D>['save']
  canWrite?: boolean
}

const routeSegment = (ownerType: SalesDealOwnerType) => (ownerType === 'offer' ? 'offers' : 'contracts')
const reportedByHost = () => undefined

// KAN-426 — a save refused because the offer has a live contract (KAN-408)
// says so in every container, through the one refusal helper (apiRefusalText,
// the words the workspace's own banner uses); null for any other failure,
// which keeps the container's own message.
const liveContractRefusal = (t: TFunction, err: unknown): string | null =>
  err instanceof ApiError && err.status === 409 && err.details?.reason === 'offer_has_contract'
    ? apiRefusalText(t, err, 'offerWorkspace.errors.saveRefused.generic')
    : null

export function RequirementBadge({ requirement }: { requirement: string }) {
  const { t } = useTranslation()
  return (
    <SalesStatusBadge
      status={requirement === 'required' ? 'open' : 'draft'}
      label={requirement === 'required' ? t('offerWorkspace.requirement.required') : t('offerWorkspace.requirement.optional')}
    />
  )
}

function requirementOf(deal: SalesPricedDealRead, id: string, fallback: string) {
  return (deal.containers ?? []).find((c) => c.id === id)?.requirement ?? fallback
}

/** The buyer a deal's contact container shows: the contact record, for its
 * credit-block and do-not-contact warnings. One query key with the hosts,
 * which read the same record to gate their primary action. */
export function useDealContact(contactId: string | null | undefined) {
  return useQuery({
    queryKey: ['contact', contactId],
    queryFn: () => api.get<ContactRead>(`/contacts/${contactId}`),
    enabled: contactId != null,
  })
}

/** Kunde — the buyer, picked from the contacts or created on the spot.
 * The offer workspace's own container, shared since KAN-307 (Anto,
 * 2026-10-12, amending ADR-083): a pending contract picks its buyer the
 * same way, and cannot be signed without one. `onOpenContact` opens the
 * record over the deal (ADR-059), never instead of it. `readOnly` (an offer
 * with a live contract, KAN-426) disables picking a buyer but keeps the
 * selected contact's overlay a click away: it only shows (KAN-501). */
export function DealContactContainer<D extends SalesPricedDealRead>({
  ownerType,
  deal,
  patch,
  onOpenContact,
  readOnly = false,
  canWrite = true,
}: Pick<DealContainerProps<D>, 'ownerType' | 'deal' | 'patch' | 'canWrite'> & { onOpenContact: () => void; readOnly?: boolean }) {
  const { t } = useTranslation()
  const selectedContact = useDealContact(deal.contactId).data ?? null
  const [pickerOpen, setPickerOpen] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  // KAN-656 — a contact merged into another is refused as the buyer (409
  // `contact_merged`, from a stale search result or a list opened before the
  // merge). The host's banner says why; here the survivor the API names is
  // offered in its place. `undefined` = no refusal; `null` = refused, the
  // survivor unknown or unreadable.
  const [mergedSurvivor, setMergedSurvivor] = useState<ContactRead | null | undefined>(undefined)
  useEffect(() => setMergedSurvivor(undefined), [deal.contactId])
  const { card, moveFocus } = useCardFocus(deal.contactId ? 'contact' : 'empty')
  const choose = (contactId: string) => {
    setMergedSurvivor(undefined)
    patch({ contactId }).then(deal.contactId ? undefined : moveFocus).catch(async (err: unknown) => {
      if (!(err instanceof ApiError) || err.details?.reason !== 'contact_merged') return reportedByHost()
      const survivorId = err.details.mergedIntoContactId
      let survivor: ContactRead | null = null
      if (typeof survivorId === 'string') {
        try {
          survivor = await api.get<ContactRead>(`/contacts/${survivorId}`)
        } catch {
          // Unreadable survivor: the notice below still says what to do.
        }
      }
      setMergedSurvivor(survivor)
    })
  }
  const survivorName = mergedSurvivor ? contactName(mergedSurvivor) || mergedSurvivor.contactNumber : ''
  const mergedNotice = mergedSurvivor !== undefined && (
    <Alert color="orange" title={t('offerWorkspace.contact.mergedTitle')} py="xs">
      <Stack gap="xs">
        <Text size="sm">
          {mergedSurvivor
            ? t('offerWorkspace.contact.mergedInto', { name: survivorName, contactNumber: mergedSurvivor.contactNumber })
            : t('offerWorkspace.contact.mergedIntoUnknown')}
        </Text>
        {mergedSurvivor && (
          <Group>
            <Button size="xs" variant="light" disabled={readOnly} onClick={() => choose(mergedSurvivor.id)}>
              {t('offerWorkspace.contact.useSurvivor', { name: survivorName })}
            </Button>
          </Group>
        )}
      </Stack>
    </Alert>
  )

  return (
    <OverviewCard title={t('offerContainers.contact')} badge={<RequirementBadge requirement={requirementOf(deal, 'contact', 'required')} />}>
      {deal.contactId ? (
        <Stack gap={4} ref={card}>
          <UnstyledButton onClick={onOpenContact}>
            <Text fw={600} c="purple">{deal.contactLabel}</Text>
          </UnstyledButton>
          {/* KAN-948 — the buyer is changed or taken off again while the deal is
              editable; the name stays a link to the record (ADR-059). */}
          {canWrite && (
            <LockedWhile readOnly={readOnly}>
              <Group gap="xs">
                <Button variant="default" size="xs" onClick={() => setPickerOpen(true)}>
                  {t('offerWorkspace.contact.change')}
                </Button>
                <Button variant="subtle" size="xs" onClick={() => void patch({ contactId: null }).then(moveFocus).catch(reportedByHost)}>
                  {t('offerWorkspace.contact.remove')}
                </Button>
              </Group>
            </LockedWhile>
          )}
          {selectedContact?.creditBlock && (
            <Alert color="orange" title={t('offerWorkspace.contact.creditBlockTitle')} py="xs">
              {t('offerWorkspace.contact.creditBlockBody', { reason: selectedContact.creditBlockReason ?? '—' })}
            </Alert>
          )}
          {selectedContact?.lifecycleStatus === 'do_not_contact' && (
            <Alert color="red" title={t('offerWorkspace.contact.doNotContactTitle')} py="xs">
              {t('offerWorkspace.contact.doNotContactBody')}
            </Alert>
          )}
          {mergedNotice}
        </Stack>
      ) : (
        <Stack gap="xs" ref={card}>
          <Text size="sm" c="dimmed">
            {ownerType === 'contract' ? t('offerWorkspace.contact.emptyHintContract') : t('offerWorkspace.contact.emptyHint')}
          </Text>
          {canWrite && (
            <Group gap="xs">
              <Button variant="default" size="xs" disabled={readOnly} onClick={() => setPickerOpen(true)}>
                {t('offerWorkspace.contact.search')}
              </Button>
              <Button variant="subtle" size="xs" disabled={readOnly} onClick={() => setCreateOpen(true)}>
                {t('offerWorkspace.contact.createNew')}
              </Button>
            </Group>
          )}
          {mergedNotice}
        </Stack>
      )}

      {/* KAN-946: the one contact picker — a hit names its locality, «Keine Treffer» only once a
          search has answered, and the create path inside. */}
      <ContactPickerDialog
        opened={pickerOpen}
        title={t('offerWorkspace.contact.search')}
        inputLabel={t('offerWorkspace.contact.search')}
        onClose={() => setPickerOpen(false)}
        onChosen={(contact) => {
          choose(contact.id)
          setPickerOpen(false)
        }}
      />

      <ContactCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(contact) => {
          choose(contact.id)
          setCreateOpen(false)
        }}
      />
    </OverviewCard>
  )
}

/** Fahrzeug — FR-S-05 Path A (stock search) or Path B (the configurator,
 * `build` mode only, PRD v1.4: a used car being sold comes from stock).
 * A stock car shows its stock number beside it (KAN-570), opening the stock
 * detail through the host's `onOpenStockItem`. `readOnly` disables every
 * write in it (the configuration card's edit, the stock search, the
 * configurator) under a disabled fieldset, while the stock number, which only
 * opens the car, stays outside it and live (KAN-501, KAN-570). */
export function DealVehicleContainer<D extends SalesPricedDealRead>({
  ownerType,
  deal,
  patch,
  onOpenStockItem,
  readOnly = false,
  canWrite = true,
}: DealContainerProps<D> & { onOpenStockItem?: () => void; readOnly?: boolean }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const overlay = useOverlay()
  // KAN-872: the search reads Lager; without that right the configurator is the way in.
  const readsStock = useReadsScreen('/stock')
  const [vehicleMode, setVehicleMode] = useState<'idle' | 'search'>('idle')
  const [vehicleQuery, setVehicleQuery] = useState('')
  const [debouncedVehicleQuery] = useDebouncedValue(vehicleQuery, 250)
  const vehicleSearch = useQuery({
    queryKey: ['stock-item-search', debouncedVehicleQuery],
    queryFn: () => api.get<StockItemPage>(`/inventory/stock-items?q=${encodeURIComponent(debouncedVehicleQuery)}&limit=10`),
    enabled: vehicleMode === 'search' && debouncedVehicleQuery.length > 0,
  })

  // FR-C-12 — Path B is the configurator, as an overlay (ADR-059): the
  // half-built deal underneath is never navigated away from.
  const openConfigurator = (existing: ConfigurationRead | null = null) =>
    overlay.push({
      key: `configurator-${ownerType}-vehicle`,
      content: (
        <ConfiguratorOverlay
          allowedModes={['build']}
          existing={existing}
          onCommitted={async (configuration) => {
            try {
              await patch({ configurationId: configuration.id })
            } catch (err) {
              throw new HostCommitError(noAnswerText(t, err) ?? liveContractRefusal(t, err) ?? depositRefusalText(t, err) ?? t('offerWorkspace.vehicle.attachError'))
            }
            await queryClient.invalidateQueries({ queryKey: ['configuration', configuration.id] })
            overlay.pop()
          }}
          onClose={() => overlay.pop()}
        />
      ),
    })

  const stockNumber =
    deal.stockItemId && deal.stockItemLabel ? (
      <InventoryNumberLink stockNumber={deal.stockItemLabel} onOpen={deal.vehicleRemovedFromStockAt ? undefined : onOpenStockItem} />
    ) : null

  // KAN-948 — a chosen car is changed (the same two ways in as an empty
  // container: stock search or configurator; picking one replaces the car) or
  // taken off (`vehicleSource: null`, which clears the car and everything
  // priced from it on the server, deal_editing._remove_vehicle).
  const [changing, setChanging] = useState(false)
  const hasVehicle = Boolean(deal.configurationId || deal.vehicleLabel)
  useEffect(() => {
    setChanging(false)
    setVehicleMode('idle')
  }, [deal.stockItemId, deal.configurationId, deal.vehicleLabel])
  const vehicleActions = canWrite && (
    <LockedWhile readOnly={readOnly}>
      <Group gap="xs">
        <Button variant="default" size="xs" onClick={() => setChanging(true)}>
          {t('offerWorkspace.vehicle.change')}
        </Button>
        <Button variant="subtle" size="xs" onClick={() => void patch({ vehicleSource: null }).catch(reportedByHost)}>
          {t('offerWorkspace.vehicle.remove')}
        </Button>
      </Group>
    </LockedWhile>
  )
  const cancelChange = changing ? (
    <Button variant="subtle" size="xs" onClick={() => {
      setChanging(false)
      setVehicleMode('idle')
    }}>
      {t('common.cancel')}
    </Button>
  ) : null

  return (
    <OverviewCard
      title={t('offerContainers.vehicle')}
      badge={<RequirementBadge requirement={requirementOf(deal, 'vehicle', 'required')} />}
    >
      {hasVehicle && !changing && deal.configurationId ? (
        <Stack gap={4} data-testid="offer-vehicle-configured">
          <Text size="xs" c="dimmed">{t('offerWorkspace.vehicle.configured')}</Text>
          <LockedWhile readOnly={readOnly}>
            <HostConfigurationCard configurationId={deal.configurationId} onOpenConfigurator={canWrite ? openConfigurator : undefined} />
          </LockedWhile>
          {stockNumber}
          {vehicleActions}
        </Stack>
      ) : hasVehicle && !changing ? (
        <Stack gap={4}>
          <Group gap="sm" align="baseline" wrap="wrap">
            <Text fw={600}>{deal.vehicleLabel}</Text>
            {stockNumber}
          </Group>
          {vehicleActions}
        </Stack>
      ) : !canWrite ? (
        <EmptyFieldLabel>{t('common.notSet')}</EmptyFieldLabel>
      ) : vehicleMode === 'search' ? (
        <LockedWhile readOnly={readOnly}>
          <Picker
            rows={(vehicleSearch.data?.items ?? []).map(
              (item: StockItemRead): PickerRow => ({
                id: item.id,
                identifier: item.stockNumber,
                label: item.vehicleLabel,
                // KAN-1270: the car's plate beside its VIN (ADR-361; the caller's group's register).
                sublabel: [item.plate, item.vin].filter(Boolean).join(' · ') || undefined,
              })
            )}
            query={vehicleQuery}
            onQueryChange={setVehicleQuery}
            onSelect={(row) =>
              void patch({ vehicleSource: 'stock', stockItemId: row.id, vehicleLabel: row.label })
                .then(() => {
                  setVehicleMode('idle')
                  setChanging(false)
                })
                .catch(reportedByHost)
            }
            loading={vehicleSearch.isFetching}
            placeholder={t('offerWorkspace.vehicle.searchPlaceholder')}
            emptyLabel={t('common.noMatches')}
            promptLabel={t('common.typeToSearch')}
          />
          {cancelChange}
        </LockedWhile>
      ) : (
        <LockedWhile readOnly={readOnly}>
          <Stack gap="xs">
            {readsStock && <Text size="sm" c="dimmed">{t('offerWorkspace.vehicle.emptyHint')}</Text>}
            <Group gap="xs">
              {readsStock && (
                <Button variant="default" size="xs" onClick={() => setVehicleMode('search')}>
                  {t('offerWorkspace.vehicle.search')}
                </Button>
              )}
              <Button variant="subtle" size="xs" onClick={() => openConfigurator()}>
                {t('offerWorkspace.vehicle.configure')}
              </Button>
              {cancelChange}
            </Group>
          </Stack>
        </LockedWhile>
      )}
    </OverviewCard>
  )
}

/** Preisaufbau — the build-up, the seller's discount and base price, the
 * option and accessory lines. Needs a vehicle first (FR-S-05). `readOnly`
 * disables every write in it — the build-up's inputs by their own prop, the
 * line items under a disabled fieldset — while «Lagerbestand öffnen», which
 * only opens the car, stays outside it and live (KAN-501). `children`: the
 * host's own last fields (a contract's deposit, KAN-1376). */
export function DealPricingContainer<D extends SalesPricedDealRead>({
  ownerType,
  deal,
  patch,
  save,
  onOpenStockItem,
  onUnsavedChange,
  onHeldChange,
  readOnly = false,
  canWrite = true,
  children,
}: DealContainerProps<D> & {
  onOpenStockItem?: () => void
  onUnsavedChange?: (unsaved: boolean) => void
  onHeldChange?: (held: boolean) => void
  readOnly?: boolean
  children?: ReactNode
}) {
  const { t } = useTranslation()
  const readsStock = useReadsScreen('/stock')
  const pricingStatus = (deal.containers ?? []).find((c) => c.id === 'pricing')?.status
  return (
    <OverviewCard
      title={t('offerContainers.pricing')}
      badge={<RequirementBadge requirement={requirementOf(deal, 'pricing', 'required')} />}
    >
      {pricingStatus === 'in_progress' && (
        <Alert color="orange" title={t('offerWorkspace.pricing.noPriceTitle')} py="xs" mb="xs">
          <Stack gap={4}>
            {canWrite && <Text size="sm">{t('offerWorkspace.pricing.noPriceBody')}</Text>}
            {deal.stockItemId && !deal.vehicleRemovedFromStockAt && onOpenStockItem && readsStock && (
              <UnstyledButton onClick={onOpenStockItem}>
                <Text size="sm" fw={600} c="purple">{t('offerWorkspace.pricing.noPriceLink')}</Text>
              </UnstyledButton>
            )}
          </Stack>
        </Alert>
      )}
      {/* The build-up disables its own inputs (`disabled`), so it sits outside
          the fieldset: its internal-cost disclosure only shows and stays
          openable on a read-only deal (KAN-948, KAN-501). */}
      <PriceBuildUp
        deal={deal}
        // The save itself, refusal included: the field handles both (KAN-442).
        onDiscountChange={(change) => patch({ discountType: change.discountType, discountValue: change.discountValue })}
        onManualBasePriceChange={(value) => patch({ manualBasePrice: value })}
        onUnsavedChange={onUnsavedChange}
        onHeldChange={onHeldChange}
        disabled={readOnly}
        canWrite={canWrite}
      />
      <LockedWhile readOnly={readOnly}>
        <OfferAccessoriesAndOptions ownerType={ownerType} deal={deal} save={save} canWrite={canWrite} />
      </LockedWhile>
      {children}
    </OverviewCard>
  )
}

// A valuation's figure is changed in the valuation, its car in the configurator — never in the form.
const isEnteredByHand = (deal: SalesPricedDealRead) => !deal.tradeInValuationId && !deal.tradeInConfigurationId

/** Eintauschfahrzeug — a VIN-identified trade-in, or the valuation path:
 * the configurator in `record` mode, then a valuation the deal references
 * (FR-C-12's carve-out; Path A could never find the contact's own car).
 *
 * KAN-1331: one entered by hand keeps the seller's final offer and is changed in the form it was
 * entered in; a valued one shows its valuation's figure. Either is taken off again, asked first.
 * `onUnsavedChange`: the form saves only on «Speichern», so the host is told while it holds
 * something the deal does not (ADR-063); `askToSave`: it kept the user here for it, and the form
 * says so. */
export function DealTradeInContainer<D extends SalesPricedDealRead>({
  ownerType,
  deal,
  patch,
  save,
  onUnsavedChange,
  askToSave = false,
  canWrite = true,
}: DealContainerProps<D> & { onUnsavedChange?: (unsaved: boolean) => void; askToSave?: boolean }) {
  const { t, i18n } = useTranslation()
  const overlay = useOverlay()
  const basePath = `/sales/${routeSegment(ownerType)}/${deal.id}`
  const [tradeInMode, setTradeInMode] = useState(false)
  const [tradeInSaving, setTradeInSaving] = useState(false)
  const [tradeInVin, setTradeInVin] = useState('')
  const [tradeInLabel, setTradeInLabel] = useState('')
  const [tradeInOffer, setTradeInOffer] = useState<number | string>('')
  const [tradeInConfiguration, setTradeInConfiguration] = useState<ConfigurationRead | null>(null)
  const [tradeInError, setTradeInError] = useState<string | null>(null)
  // KAN-351 — a VIN the API refuses (422 on `vin`) is said at the VIN input,
  // in the user's language; any other failure keeps the generic save error.
  const [tradeInVinError, setTradeInVinError] = useState<string | null>(null)
  const [removal, setRemoval] = useState({ opened: false, vehicle: '', valued: false })
  // What the card says about the last save: a figure not taken, a car changed meanwhile.
  const [tradeInNotice, setTradeInNotice] = useState<string | null>(null)
  const openedTradeIn = useOpenedTradeIn<D>(ownerType, deal.id, save)
  const { card, moveFocus } = useCardFocus(removal.opened ? 'question' : tradeInMode ? 'form' : 'card', tradeInMode, tradeInSaving)
  const offerFigure = asFigure(tradeInOffer)
  const unsaved =
    tradeInMode &&
    (tradeInVin !== (deal.tradeInVin ?? '') ||
      tradeInLabel !== (deal.tradeInLabel ?? '') ||
      !Object.is(offerFigure, asFigure(deal.tradeInValue ?? '')))
  useEffect(() => {
    onUnsavedChange?.(unsaved)
  }, [unsaved, onUnsavedChange])
  useEffect(() => () => onUnsavedChange?.(false), [onUnsavedChange])
  // KAN-847: «Speichern» is never held back; a missing VIN or label is said beside its field.
  const tradeInMissing = useMissingFields({
    vin: tradeInVin.trim() ? undefined : t('offerWorkspace.tradeIn.missing.vin'),
    label: tradeInLabel.trim() ? undefined : t('offerWorkspace.tradeIn.missing.label'),
    // Optional; the API takes no negative figure and a lone «-» is none.
    offer: numberFieldError(t, Number.isNaN(offerFigure) ? 'notANumber' : Number(offerFigure) < 0 ? 'negative' : null),
  })
  // KAN-266 — one key per kind, passed the request: a retry keeps its key
  // and replays its success; another VIN or valuation gets a new one. Each
  // success renews its kind's key.
  const tradeInKey = useIdempotencyKey()
  const valuationKey = useIdempotencyKey()

  // KAN-101 — the trade-in figure is marked manual where it is (ADR-048).
  // KAN-872: a user who does not read Bewertungen is asked none, and offered none to make.
  const readsValuations = useReadsScreen('/valuations')
  const tradeInValuationId = deal.tradeInValuationId ?? null
  const tradeInValuationQuery = useQuery({
    queryKey: ['valuation', tradeInValuationId],
    queryFn: () => api.get<ValuationRead>(`/valuations/${tradeInValuationId}`),
    enabled: readsValuations && tradeInValuationId != null,
  })

  // KAN-1260: the valuation stays in its own contact's name when the offer's customer is another
  // (the partner's car, say); the card says so. Read from the valuation, so it follows a later
  // change of the customer.
  const valuationContact = tradeInValuationQuery.data
  const valuationOfOtherContact =
    ownerType === 'offer' && deal.tradeInValuationId && deal.contactId && valuationContact?.contactId && valuationContact.contactId !== deal.contactId
      ? (valuationContact.contactLabel ?? null)
      : null

  const openTradeInConfigurator = () =>
    overlay.push({
      key: `configurator-${ownerType}-trade-in`,
      content: (
        <ConfiguratorOverlay
          allowedModes={['record']}
          onCommitted={(configuration) => {
            setTradeInConfiguration(configuration)
            overlay.pop()
          }}
          onClose={() => overlay.pop()}
        />
      ),
    })

  // KAN-1260 (Anto, 22.12.2026): an offer without a customer takes the customer of the valuation
  // that became its trade-in; one that has a customer keeps its own. It is the contact card's own
  // save, with its checks: a contact it refuses (merged, do-not-contact) is not taken, the
  // trade-in stays, and the card says so. Both ways a valuation is attached come through here —
  // one just made («Identifizieren und bewerten») and the one the server finds for a VIN (FR-S-08).
  // A refused take-over is said until the offer has a contact; it does not come back when that
  // contact is taken off again.
  const hasContact = Boolean(deal.contactId)
  useEffect(() => {
    if (hasContact) setTradeInError(null)
  }, [hasContact])

  const takeValuationContact = async (updated: D, attached?: ValuationRead) => {
    if (ownerType !== 'offer' || updated.contactId || !updated.tradeInValuationId) return
    // A valuation that cannot be read brings no contact: the trade-in stands, the contact stays
    // open (KAN-872: without the right to read Bewertungen none is asked for).
    if (!attached && !readsValuations) return
    const valuation = attached ?? (await api.get<ValuationRead>(`/valuations/${updated.tradeInValuationId}`).catch(() => null))
    if (!valuation?.contactId) return
    try {
      await patch({ contactId: valuation.contactId })
    } catch (err) {
      setTradeInError(apiRefusalText(t, err, 'offerWorkspace.tradeIn.contactNotTaken'))
    }
  }

  const attachTradeInValuation = async (valuation: ValuationRead) => {
    setTradeInError(null)
    try {
      const path = `${basePath}/trade-in/valuation`
      const body = { valuationId: valuation.id }
      const updated = await save((current) =>
        api.post<D>(path, body, {
          'If-Match': String(current.version),
          ...valuationKey.headers([path, body]),
        })
      )
      if (!updated) return
      valuationKey.renew()
      setTradeInConfiguration(null)
      await takeValuationContact(updated, valuation)
    } catch (err) {
      // KAN-584 — the refusal's own reason (`trade_in_valuation_names_no_car`, a live
      // contract, …) through the one helper; the screen's sentence only as its fallback.
      setTradeInError(apiRefusalText(t, err, 'offerWorkspace.tradeIn.attachError'))
    }
  }

  const submitTradeIn = async (body: TradeInRequest) => {
    const path = `${basePath}/trade-in`
    setTradeInSaving(true)
    const updated = await openedTradeIn
      .save((current) =>
        api.post<D>(path, body, {
          'If-Match': String(current.version),
          ...tradeInKey.headers([path, body]),
        })
      )
      .finally(() => setTradeInSaving(false))
    if (!updated) return
    tradeInKey.renew()
    closeTradeInForm()
    // The valuation the server found for the car stands over the figure typed (S-D04).
    if (updated.tradeInValuationId && body.finalOffer != null && Number(body.finalOffer) !== Number(updated.tradeInValue)) {
      setTradeInNotice(
        t('offerWorkspace.tradeIn.offerNotTaken', {
          typed: formatCurrencyChf(Number(body.finalOffer)),
          valued: formatCurrencyChf(Number(updated.tradeInValue)),
        }),
      )
    }
    await takeValuationContact(updated)
  }

  // KAN-746 — a value of a chassis number's shape that is no VIN, refused
  // because the deal has no configuration carrying it: a mistyped VIN as often
  // as an oldtimer, so the VIN input says «no valid VIN» first (KAN-351), then
  // the way in for an oldtimer.
  const isChassisNumberWithoutConfiguration = (err: unknown): boolean =>
    err instanceof ApiError &&
    err.status === 422 &&
    err.details?.reason === 'trade_in_chassis_number_requires_configuration'

  // KAN-382 — a trade-in on a deal that still pointed at a merged contact
  // was refused 409 `contact_merged` (KAN-365). Since KAN-189 the trade-in
  // allocates no party, so this server never sends it; the branch stays for
  // an instance still on the older code during a rolling deploy, and reads
  // the survivor when the API names one. Any other failure keeps the generic
  // save error.
  const tradeInRefusalMessage = async (err: unknown): Promise<string> => {
    const live = liveContractRefusal(t, err)
    if (live) return live
    if (!(err instanceof ApiError) || err.details?.reason !== 'contact_merged') {
      // KAN-746 — a refusal with a reason (a chassis number without its
      // configuration, say) is said in the UI language; the generic
      // sentence only as the fallback (KAN-398).
      return apiRefusalText(t, err, 'offerWorkspace.tradeIn.saveError')
    }
    const survivorId = err.details.mergedIntoContactId
    if (typeof survivorId === 'string') {
      try {
        const survivor = await api.get<ContactRead>(`/contacts/${survivorId}`)
        const name = contactName(survivor)
        if (name) {
          return t('offerWorkspace.tradeIn.contactMergedInto', { name, contactNumber: survivor.contactNumber })
        }
      } catch {
        // Unreadable survivor: the message below still says what to do.
      }
    }
    return t('offerWorkspace.tradeIn.contactMerged')
  }

  const hasTradeIn = hasTradeInCar(deal)
  const enteredByHand = isEnteredByHand(deal)

  // One form for «hinzufügen» and «ändern», filled from the deal (empty without a trade-in).
  const fillTradeInForm = (from: D) => {
    openedTradeIn.open(from)
    setTradeInVin(from.tradeInVin ?? '')
    setTradeInLabel(from.tradeInLabel ?? '')
    setTradeInOffer(from.tradeInValue != null ? Number(from.tradeInValue) : '')
    setTradeInError(null)
    setTradeInVinError(null)
    tradeInMissing.reset()
  }

  const openTradeInForm = () => {
    fillTradeInForm(deal)
    tradeInKey.renew()
    setTradeInNotice(null)
    moveFocus()
    setTradeInMode(true)
  }

  const closeTradeInForm = () => {
    setTradeInError(null)
    setTradeInVinError(null)
    moveFocus()
    setTradeInMode(false)
    // Said here too, not only by the effect: a page waiting for the save to leave must not see it
    // ended with the form still open.
    onUnsavedChange?.(false)
  }

  const askRemoval = (from: D) => {
    openedTradeIn.open(from)
    setRemoval({ opened: true, vehicle: from.tradeInLabel ?? from.tradeInVin ?? '', valued: Boolean(from.tradeInValuationId) })
  }

  const removeTradeIn = async () => {
    try {
      await openedTradeIn.save((current) => api.delete<D>(`${basePath}/trade-in`, { 'If-Match': String(current.version) }))
    } catch (err) {
      if (!(err instanceof TradeInChangedError)) throw err
      // Taken off meanwhile is what was asked for; another car is asked about anew.
      if (hasTradeInCar(err.deal)) {
        askRemoval(err.deal)
        throw err
      }
    }
    setTradeInNotice(null)
    moveFocus()
  }

  const changedMeanwhile = t(
    ownerType === 'contract' ? 'contractDetail.errors.editRefused.staleVersion' : 'offerWorkspace.errors.saveRefused.staleVersion',
  )
  const showChangedTradeIn = (now: D) => {
    if (isEnteredByHand(now)) {
      fillTradeInForm(now)
      setTradeInError(changedMeanwhile)
    } else {
      closeTradeInForm()
      setTradeInNotice(changedMeanwhile)
    }
  }

  // Optional, so without the right to add one there is nothing to read here.
  if (!canWrite && !hasTradeIn) return null

  return (
    <OverviewCard title={t('offerContainers.tradeIn')} badge={<RequirementBadge requirement="optional" />}>
      {hasTradeIn && !tradeInMode ? (
        <Stack gap={4} ref={card}>
          <Text fw={600}>{deal.tradeInLabel}</Text>
          {deal.tradeInVin && (
            <Text size="sm" c="dimmed">
              {t('offerWorkspace.tradeIn.vinLabel')}: {deal.tradeInVin}
            </Text>
          )}
          {deal.tradeInConfigurationId && <HostConfigurationCard configurationId={deal.tradeInConfigurationId} />}
          <Group gap="xs">
            <Text size="sm" c="dimmed">
              {t('offerWorkspace.tradeIn.value')}:{' '}
              {deal.tradeInValue != null ? formatCurrencyChf(Number(deal.tradeInValue)) : t('common.notSet')}
            </Text>
            {tradeInValuationQuery.data && <ValuationSourceMarker source={tradeInValuationQuery.data.source} />}
          </Group>
          {deal.tradeInValuationId && (
            <Text size="xs" c="dimmed" data-testid="trade-in-from-valuation">
              {/* KAN-1696 (Anto, 11.12.2026, KAN-929 Q1 A): a valuation is an opinion of one day — its date is said. */}
              {tradeInValuationQuery.data?.createdAt
                ? t('offerWorkspace.tradeIn.fromExistingValuationOn', {
                    date: formatDate(tradeInValuationQuery.data.createdAt, toSwissLocale(i18n.language as SupportedLanguage)),
                  })
                : t('offerWorkspace.tradeIn.fromExistingValuation')}
            </Text>
          )}
          {valuationOfOtherContact && (
            <Alert color="yellow" variant="light" p="xs" data-testid="trade-in-other-contact">
              {t('offerWorkspace.tradeIn.valuationOtherContact', { name: valuationOfOtherContact })}
            </Alert>
          )}
          {tradeInNotice && <Alert color="yellow" variant="light" p="xs">{tradeInNotice}</Alert>}
          {/* A take-over the contact card's save refused is said here, until a contact is chosen. */}
          {tradeInError && !deal.contactId && <Alert color="red" py="xs" data-testid="trade-in-contact-not-taken">{tradeInError}</Alert>}
          {canWrite && (
            <Group gap="xs" mt="xs">
              {enteredByHand && (
                <Button variant="default" size="xs" onClick={openTradeInForm}>
                  {t('offerWorkspace.tradeIn.change')}
                </Button>
              )}
              <Button
                variant="subtle"
                size="xs"
                onClick={() => askRemoval(deal)}
              >
                {t('offerWorkspace.tradeIn.remove')}
              </Button>
            </Group>
          )}
        </Stack>
      ) : tradeInMode ? (
        <Stack gap="xs" ref={card}>
          <TextInput
            label={t('offerWorkspace.tradeIn.vinLabel')}
            placeholder={t('offerWorkspace.tradeIn.vinPlaceholder')}
            value={tradeInVin}
            // What is typed while the form is being saved would go with it when it closes.
            disabled={tradeInSaving}
            onChange={(e) => {
              setTradeInVin(e.currentTarget.value)
              setTradeInVinError(null)
            }}
            error={tradeInVinError ?? tradeInMissing.error('vin')}
          />
          <TextInput
            label={t('offerWorkspace.tradeIn.labelLabel')}
            value={tradeInLabel}
            disabled={tradeInSaving}
            onChange={(e) => setTradeInLabel(e.currentTarget.value)}
            error={tradeInMissing.error('label')}
          />
          <ChfInput
            label={t('offerWorkspace.tradeIn.value')}
            value={tradeInOffer}
            disabled={tradeInSaving}
            onChange={setTradeInOffer}
            error={tradeInMissing.error('offer')}
          />
          {tradeInError && <Alert color="red" py="xs">{tradeInError}</Alert>}
          {askToSave && <Alert color="red" py="xs">{t('offerWorkspace.tradeIn.unsaved')}</Alert>}
          <Group gap="xs">
            <Button
              size="xs"
              variant="default"
              loading={tradeInSaving}
              onClick={() => {
                if (!tradeInMissing.guard()) return
                setTradeInError(null)
                setTradeInVinError(null)
                submitTradeIn({
                  vin: tradeInVin,
                  plate: null,
                  canton: null,
                  vehicleLabel: tradeInLabel,
                  finalOffer: offerFigure === '' ? null : String(offerFigure),
                })
                  .catch(async (err: unknown) =>
                    err instanceof TradeInChangedError
                      ? showChangedTradeIn(err.deal)
                      : isVinRefusal(err)
                        ? setTradeInVinError(t('common.invalidVin'))
                        : isChassisNumberWithoutConfiguration(err)
                          ? setTradeInVinError(t('offerWorkspace.tradeIn.vinOrChassisNeedsConfiguration'))
                          : setTradeInError(await tradeInRefusalMessage(err)),
                  )
              }}
            >
              {t('common.save')}
            </Button>
            <Button variant="subtle" size="xs" disabled={tradeInSaving} onClick={closeTradeInForm}>
              {t('common.cancel')}
            </Button>
          </Group>
        </Stack>
      ) : (
        <Stack gap="xs" ref={card}>
          {/* KAN-948: no hint promising what is not built (the contact's own cars
              suggested here) — the two ways in say what they do. */}
          {tradeInError && <Alert color="red" py="xs">{tradeInError}</Alert>}
          <Group gap="xs">
            {readsValuations && (
              <Button variant="default" size="xs" onClick={openTradeInConfigurator}>
                {t('offerWorkspace.tradeIn.valueWithConfigurator')}
              </Button>
            )}
            <Button variant="subtle" size="xs" onClick={openTradeInForm}>
              {t('offerWorkspace.tradeIn.add')}
            </Button>
          </Group>
        </Stack>
      )}

      <TradeInRemovalDialog
        {...removal}
        onClose={() => setRemoval((current) => ({ ...current, opened: false }))}
        onRemove={removeTradeIn}
        refusalText={(err) =>
          err instanceof TradeInChangedError
            ? changedMeanwhile
            : (liveContractRefusal(t, err) ?? apiRefusalText(t, err, 'offerWorkspace.tradeIn.removeError'))
        }
      />

      {tradeInConfiguration && (
        <ValuationCreateDialog
          key={tradeInConfiguration.id}
          opened
          configuration={tradeInConfiguration}
          onClose={() => setTradeInConfiguration(null)}
          onCreated={(valuation) => void attachTradeInValuation(valuation)}
        />
      )}
    </OverviewCard>
  )
}
