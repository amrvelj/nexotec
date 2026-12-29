// The stock item 360 content (ADR-059's prop-driven entry point), out of
// pages/StockDetailPage.tsx so other screens render it without importing a
// page (ADR-161 amendment, KAN-636 step 3a: a module's door never names a page).
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Anchor, Button, Group, Loader, Stack } from '@mantine/core'
import { Presentation, Warehouse } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { DetailHeader, DetailTabs, PresentationBoundary, typography, useOverlay, useSetBreadcrumb, type DetailTab } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import { fetchEveryPage } from '../../../../api/fetchEveryPage'
import { isRefused } from '../../../../shared/refusal'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { CarEquipmentCard } from './CarEquipmentCard'
import { DetailsTab } from './DetailsTab'
import { DETAILS_ACTION_PART, type DetailsTabAction } from './detailsTabPart'
import type { TakeOverPatch } from './TakeOverFactRows'
import { CarHero } from './CarHero'
import { CarBadges } from './CarBadges'
import { CarOpenPoints } from './CarOpenPoints'
import { CarPriceInPlace } from './CarPriceInPlace'
import { CarHistory } from './CarHistory'
import { CarPurchaseInPlace, type PurchaseBooking } from './CarPurchaseInPlace'
import { purchaseDraftKey, usePurchaseDraftDiscard, usePurchaseDraftRead, usePurchaseDraftSave } from './usePurchaseDraft'
import { useStockConfigurationEditor } from './useStockConfigurationEditor'
import { isTradeInStockItem } from './tradeIn'
import { ChangeConditionDialog } from './ChangeConditionDialog'
import { DeleteStockItemDialog } from './DeleteStockItemDialog'
import { VinCorrectionDialog } from './VinCorrectionDialog'
import { buildStockRowMenu, purchaseBooked, readStockOpenAction, type StockRowMenuItem } from '../stockRowMenu'
import { EvaluationTab } from './EvaluationTab'
import { PublishingTab } from './PublishingTab'
import { WagenbuchTab } from './WagenbuchTab'
import { StockPresentMode } from './StockPresentMode'
import { CarCustomerView } from './CarCustomerView'
import { isCustomerTab } from './customerTabs'
import { useCustomerView } from '../useCustomerView'
import { OffersContractsTab, toContactDealRows } from '../../../contact'
import type { LedgerCategory, LedgerEntryPage, MediaRead, PurchaseDraftRead, SalesContractRead, SalesOfferRead, StockItemRead, StockItemValuationList } from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { useReadsScreen } from '../../../../auth/useReadsScreen'
import { MARGIN_FIGURE_MODULES, useReadsWithPrices } from '../../../../auth/useReadsWithPrices'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { formatDate } from '../../../../shared/format'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { ReservedCarRefusal } from '../../../../shared/ReservedCarRefusal'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { PageLoading } from '../../../../shared/PageLoading'
import { stockItemDeleted, stockItemWritten } from './stockItemWritten'
import { useMarginFiguresShown } from './carMargin'

const DEFAULT_TAB = 'details'
/** KAN-1265 PR 14 (Anto, 21.12.2026): «a count follows a tab name where there are entries» — none, no count. */
const entries = (count: number | undefined) => (count ? count : undefined)
const TECHNICAL_TAB = 'technical'

/** The menu is built on every render, before the car has loaded too (hooks
 * run before the loading state returns); until then it is built on this and
 * never shown or run. */
const NOT_LOADED: StockRowMenuItem = { purchasePrice: null, purchaseDate: null, leftStockAt: null, reservationState: 'none', configurationId: null, vehicleId: null, conditionChangeTargets: [], deleteBlockedBy: [] }

export interface StockDetailContentProps {
  stockItemId: string
  /** § ADR-059 — true when rendered as `Overlay` content (e.g. from a
   * future Sales screen) rather than the real `/stock/:id` route. Same
   * split as ContactDetailContent/VehicleDetailPage's own overlay-
   * capable content components.
   */
  embedded?: boolean
}

/**
 * FR-I-07 Stock item detail — the same DetailHeader/DetailTabs shell every
 * other 360 screen uses. ADR-061: primary = "Vertrag erstellen" (Contract),
 * alternative = "Offerte erstellen" (Offer) — confirmed against the live
 * reference prototype. KAN-307 (Anto, 2026-10-12: contract generation is
 * "the same as offer generation"): both start a deal for this car and open
 * it; the buyer is picked there. The offer is POST then PATCH (the same
 * Path A choice the offer workspace's vehicle picker makes); the contract
 * takes the car in its POST (`stockItemId`), since a contract is never
 * created empty (KAN-276).
 *
 * KAN-262 — a car that has left stock (`leftStockAt`, FR-I-12) keeps
 * `lifecycleStatus: in_stock` (ADR-054: `sold` is not a lifecycle value),
 * so the lifecycle and reservation badges would read "An Lager" / "Frei".
 * Such an item is history: one badge says when it left, and both sales
 * actions stay disabled with that as their reason (ADR-061: shown and
 * explained, never hidden).
 */
export function StockDetailContent({ stockItemId: id, embedded = false }: StockDetailContentProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const [embeddedTab, setEmbeddedTab] = useState(DEFAULT_TAB)
  const queryClient = useQueryClient()
  // KAN-430 (Anto, option A): what the user's role may never use is hidden.
  const canBookPurchase = useCanWrite('stock_acquisition')
  const canPublish = useCanWrite('marketplace_publishing')
  const canWriteStockItems = useCanWrite('stock_items')
  const canWriteConfigurations = useCanWrite('configurations')
  const canChangeCondition = useCanWrite('stock_condition')
  const canCreateContract = useCanWrite('sales_contracts')
  const canCreateOffer = useCanWrite('sales_offers')
  // KAN-557: «VIN korrigieren» is the dealer manager's.
  const canCorrectVin = useCanWrite('stock_vin_correction')
  // KAN-211 (ADR-123): «Neu laden» of the car's catalogue details is the
  // dealer manager's (or platform staff's) — the ACTIVE Betrieb's flag as the
  // session carries it, never `user.isDealerManager` (the home Betrieb's).
  const { user: sessionUser, isActiveDealershipManager } = useAuth()
  const canReloadCatalogueDetails = isActiveDealershipManager || (sessionUser?.accessRoles ?? []).includes('platform_admin')
  // KAN-872: another module's readings only for a user who reads that module in this Betrieb.
  const readsSales = useReadsScreen('/sales')
  const readsValuations = useReadsScreen('/valuations')
  // KAN-1265 PR 14 (Anto, 21.12.2026): «Wagenbuch», «Bewertungen» and the internal figures only for a role that
  // reads cost and margin (`MARGIN_FIGURE`'s rule, the looser setting deciding); the API's withholding stays the authority.
  const readsCostAndMargin = useReadsWithPrices(...MARGIN_FIGURE_MODULES)
  const showsWagenbuch = readsCostAndMargin
  const showsValuations = readsValuations && readsCostAndMargin
  const requestedTab = embedded ? embeddedTab : (searchParams.get('tab') ?? DEFAULT_TAB)
  // KAN-1265 PR 14b (Anto, 27.12.2026, ruling zz): «Kundenansicht» is the Stock list's switch for the session, here
  // too: while it is on, the page shows the customer's three tabs in place, until «Kundenansicht beenden». Never in
  // an overlay (an offer workspace's car, ADR-059): the switch is the Stock screens'.
  const [customerViewOn, setCustomerView] = useCustomerView()
  const customerView = customerViewOn && !embedded
  // KAN-927, as Contact 360 (KAN-377): a pasted address of a tab the user does
  // not have opens the default tab, not an empty pane.
  const closedTab =
    (requestedTab === 'offersContracts' && !readsSales) ||
    (requestedTab === 'evaluation' && !showsValuations) ||
    (requestedTab === 'wagenbuch' && !showsWagenbuch) ||
    (customerView && !isCustomerTab(requestedTab))
  const activeTab = closedTab ? DEFAULT_TAB : requestedTab

  const setActiveTab = (tab: string) => {
    if (embedded) {
      setEmbeddedTab(tab)
      return
    }
    patchSearchParams({ tab: tab === DEFAULT_TAB ? null : tab })
  }

  const itemQuery = useQuery({
    queryKey: ['stock-item', id],
    queryFn: () => api.get<StockItemRead>(`/inventory/stock-items/${id}`),
    enabled: Boolean(id),
  })

  // KAN-63 — the breadcrumb names the car by a human-readable label, never
  // the raw route param (that used to leak the UUIDv7 primary key into the
  // most prominent chrome on the page). KAN-1265 (the design board): its
  // last segment is the S-number; the car's name is the hero's heading.
  // In «Kundenansicht» the topbar names the car, not its S-number: the customer reads the screen (ruling aaa).
  useSetBreadcrumb(
    embedded
      ? null
      : [
          { label: t('stockList.title'), href: '/stock' },
          customerView ? (itemQuery.data?.vehicleLabel ?? t('stockDetail.header.stockFallback')) : (itemQuery.data?.stockNumber ?? t('stockDetail.header.stockFallback')),
        ]
  )
  const ledgerQuery = useQuery({
    queryKey: ['stock-item', id, 'ledger-entries'],
    queryFn: () => api.get<LedgerEntryPage>(`/inventory/stock-items/${id}/ledger-entries`),
    // KAN-1265 PR 14: read only for a role shown the Wagenbuch.
    enabled: Boolean(id) && showsWagenbuch,
  })
  // KAN-1265 PR 14: the counts of «Fotos & Inserat» (the media read the hero and that tab make) and «Bewertungen»
  // (that tab's read, now on every page load for a role shown it, to count).
  const mediaQuery = useQuery({
    queryKey: ['stock-item', id, 'media'],
    queryFn: () => api.get<MediaRead[]>(`/inventory/stock-items/${id}/media`),
    enabled: Boolean(id),
  })
  const photoCount = mediaQuery.data?.length
  const valuationsQuery = useQuery({
    queryKey: ['stock-item', id, 'valuations'],
    queryFn: () => api.get<StockItemValuationList>(`/inventory/stock-items/${id}/valuations`),
    enabled: Boolean(id) && showsValuations,
  })
  const valuationCount = valuationsQuery.data?.items.length

  const saveField = async (patch: Record<string, unknown>) => {
    const item = itemQuery.data
    if (!item) return
    const updated = await api.patch<StockItemRead>(`/inventory/stock-items/${id}`, patch, {
      'If-Match': String(item.version),
    })
    stockItemWritten(queryClient, updated)
  }

  // KAN-1265 PR 12c (ruling ll): one take-over fact of a bought car, changed in its «Einkauf» card.
  const saveTakeOver = async (patch: TakeOverPatch) => {
    const item = itemQuery.data
    if (!item) return
    const updated = await api.patch<StockItemRead>(`/inventory/stock-items/${id}/take-over`, patch, {
      'If-Match': String(item.version),
    })
    stockItemWritten(queryClient, updated)
  }

  const reload = () => void itemQuery.refetch()

  // KAN-266: one Idempotency-Key per submission of each POST — a retry
  // after a failed save reuses it (the server replays instead of writing
  // twice); a different request gets a new one, and so does every request
  // after a successful one.
  const purchaseKey = useIdempotencyKey()
  const costKey = useIdempotencyKey()
  const offerCreateKey = useIdempotencyKey()
  const contractCreateKey = useIdempotencyKey()
  const navigate = useNavigate()
  const [creating, setCreating] = useState<'offer' | 'contract' | null>(null)
  const [createError, setCreateError] = useState<ReactNode>(null)
  // KAN-571 — the row menu's actions: those whose dialog lives on the
  // Details tab go there; «Zustand ändern» has its own dialog here.
  const [detailsAction, setDetailsAction] = useState<DetailsTabAction | null>(null)
  const [conditionOpen, setConditionOpen] = useState(false)
  const [vinCorrectionOpen, setVinCorrectionOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  // KAN-927 (FR-I-23): «Präsentieren» — the car full screen for the customer.
  // Not persisted: every load opens the full detail.
  const [presenting, setPresenting] = useState(false)
  // KAN-1265 PR 3: the price in place. Each opening mounts the card afresh, so it
  // opens on the price as it stands and takes the focus; an opener pressed while it
  // is open only gives the field the focus back, the draft stays.
  const [priceCardOpen, setPriceCardOpen] = useState(false)
  const [priceFocusRequest, setPriceFocusRequest] = useState(0)
  const openPriceCard = () => {
    if (priceCardOpen) setPriceFocusRequest((n) => n + 1)
    else setPriceCardOpen(true)
  }
  // KAN-1265 PR 10 (ADR-380 (5)): «Einkauf erfassen» on the car's own page — the open point, the
  // row menu (here or from the Stock list) and the Details tab all open it here, in place of the
  // open points, the price card and the tabs; the hero stays. Only where the menu would offer it.
  const [purchaseOpen, setPurchaseOpen] = useState(false)
  const [purchaseOpener, setPurchaseOpener] = useState<Element | null>(null)
  const openPurchase = () => {
    const item = itemQuery.data
    if (!item || !canBookPurchase || purchaseBooked(item) || item.leftStockAt != null) return
    if (!purchaseOpen) {
      setPurchaseOpener(document.activeElement)
      // KAN-1265 PR 13b: the draft is read afresh for each opening (a colleague may have saved it), never
      // from an earlier one's cache: the purchase waits for that read and starts from it.
      queryClient.removeQueries({ queryKey: purchaseDraftKey(id), exact: true })
      setOpenedOn(undefined)
      saveDraft.reset()
    }
    setPurchaseOpen(true)
  }
  // A car bought or gone from stock meanwhile (another session) closes the purchase for good: a later
  // storno does not bring it back unasked.
  // KAN-1265 PR 13b (ADR-456): a car whose read names a draft opens the purchase on it, read afresh; «Später
  // weitermachen» saves it, «Entwurf verwerfen» (the open point, the resumed purchase) removes it, asked first.
  const draftSummary = itemQuery.data?.purchaseDraft ?? null
  // What this opening started from, latched once read: the draft, or null for none. A later read of the car
  // (a colleague's save, a refetch on focus) never unmounts the open purchase or replaces what was typed
  // (ruling uu, ADR-401); undefined while still being read. The draft is read only until then, and the save
  // and the purchase's discard send the version this opening started on: a colleague's save meanwhile is a
  // 409, said, and the next press replaces theirs (Anto, 26.12.2026, vv).
  const [openedOn, setOpenedOn] = useState<PurchaseDraftRead | null | undefined>(undefined)
  const draftQuery = usePurchaseDraftRead(id, purchaseOpen && openedOn === undefined && draftSummary != null)
  const openedVersion = openedOn?.version ?? 0
  const saveDraft = usePurchaseDraftSave(id, openedVersion)
  const draftDiscard = usePurchaseDraftDiscard(id)
  if (purchaseOpen && openedOn === undefined && itemQuery.data != null) {
    if (draftSummary == null) setOpenedOn(null)
    else if (draftQuery.isSuccess) setOpenedOn(draftQuery.data ?? null)
  }
  const purchaseGone = itemQuery.data != null && (purchaseBooked(itemQuery.data) || itemQuery.data.leftStockAt != null)
  useEffect(() => {
    if (purchaseGone) setPurchaseOpen(false)
  }, [purchaseGone])
  const overlay = useOverlay()
  // KAN-926: the car is gone. The page leaves first; its reads are dropped once it is unmounted, so
  // no mounted query asks for a car that answers 404.
  const deleted = useRef(false)
  useEffect(
    () => () => {
      if (deleted.current) queryClient.removeQueries({ queryKey: ['stock-item', id] })
    },
    [queryClient, id],
  )
  const leaveDeleted = () => {
    deleted.current = true
    stockItemDeleted(queryClient)
    if (embedded) overlay.pop()
    else navigate('/stock', { replace: true })
  }
  // KAN-510: beside the purchase's VIN refusal, the car's configuration opens for its correction.
  const editConfiguration = useStockConfigurationEditor(itemQuery.data, canCorrectVin)

  // KAN-307 — "Offerte erstellen": a bare offer, then the same PATCH the
  // workspace's stock picker sends. A retry after a failed POST replays the
  // offer the first POST created (the key), so no second offer appears.
  const createOfferForCar = async () => {
    const item = itemQuery.data
    if (!item) return
    setCreating('offer')
    setCreateError(null)
    try {
      const created = await api.post<SalesOfferRead>('/sales/offers', undefined, offerCreateKey.headers([id]))
      const updated = await api.patch<SalesOfferRead>(
        `/sales/offers/${created.id}`,
        { vehicleSource: 'stock', stockItemId: id, vehicleLabel: item.vehicleLabel },
        { 'If-Match': String(created.version) }
      )
      offerCreateKey.renew()
      navigate(`/sales/offers/${updated.id}`)
    } catch (err) {
      // ADR-035: said, not dropped; the retry carries the key.
      setCreateError(apiRefusalText(t, err, 'stockDetail.errors.createOfferFailed'))
    } finally {
      setCreating(null)
    }
  }

  // KAN-307 — "Vertrag erstellen": one POST that carries the car.
  const createContractForCar = async () => {
    const item = itemQuery.data
    if (!item) return
    setCreating('contract')
    setCreateError(null)
    try {
      const body = { stockItemId: id, vehicleLabel: item.vehicleLabel }
      const created = await api.post<SalesContractRead>('/sales/contracts', body, contractCreateKey.headers(body))
      contractCreateKey.renew()
      navigate(`/sales/contracts/${created.id}`)
    } catch (err) {
      setCreateError(<ReservedCarRefusal error={err} fallbackKey="stockDetail.errors.createContractFailed" />)
    } finally {
      setCreating(null)
    }
  }

  const recordPurchase = async (data: PurchaseBooking) => {
    const item = itemQuery.data
    if (!item) return
    const path = `/inventory/stock-items/${id}/purchase`
    const updated = await api.post<StockItemRead>(path, data, {
      'If-Match': String(item.version),
      ...purchaseKey.headers([path, data]),
    })
    purchaseKey.renew()
    stockItemWritten(queryClient, updated)
    // KAN-1265 PR 13a: the booking removed the car's draft in its own transaction.
    queryClient.setQueryData(purchaseDraftKey(id), null)
    // KAN-146: the booking posts the Einstandspreis to the Wagenbuch.
    void queryClient.invalidateQueries({ queryKey: ['stock-item', id, 'ledger-entries'] })
  }

  // KAN-146: «Einkauf stornieren» answered with the item back in pipeline;
  // its Wagenbuch gained the counter-entry. Its listings stay (KAN-1264), but
  // the Publikation tab reads them anew after a write that changed the car.
  const purchaseStornoed = (updated: StockItemRead) => {
    stockItemWritten(queryClient, updated)
    void queryClient.invalidateQueries({ queryKey: ['stock-item', id, 'ledger-entries'] })
  }

  const recordCost = async (data: { category: LedgerCategory; amount: string; occurredAt: string; sourceRef: string }) => {
    const path = `/inventory/stock-items/${id}/ledger-entries`
    await api.post(path, data, costKey.headers([path, data]))
    costKey.renew()
    void queryClient.invalidateQueries({ queryKey: ['stock-item', id, 'ledger-entries'] })
    // KAN-1727: «Löschen» names what is booked on a car never bought, from its read.
    void queryClient.invalidateQueries({ queryKey: ['stock-item', id], exact: true })
  }

  const onDetails = (action: DetailsTabAction) => () => {
    // KAN-1265 PR 14: the tab the action runs on — «Übersicht» or «Technik & Ausstattung». While purchasing
    // both are mounted anyway (hidden): the tab left open stays.
    if (!purchaseOpen) setActiveTab(DETAILS_ACTION_PART[action] === 'technical' ? TECHNICAL_TAB : DEFAULT_TAB)
    setDetailsAction(action)
  }

  // KAN-262 — a car that has left stock can start neither, and says why
  // (the builder puts the reason on every action that car no longer allows).
  // KAN-571 — header and overflow render from the one stock row menu.
  const rowMenu = buildStockRowMenu(
    t,
    itemQuery.data ?? NOT_LOADED,
    {
      createContract: () => void createContractForCar(),
      createOffer: () => void createOfferForCar(),
      recordPurchase: openPurchase,
      stornoPurchase: onDetails('stornoPurchase'),
      changeCondition: () => setConditionOpen(true),
      attachConfiguration: onDetails('attachConfiguration'),
      editConfiguration: onDetails('editConfiguration'),
      correctVin: () => setVinCorrectionOpen(true),
      present: () => setPresenting(true),
      delete: () => setDeleteOpen(true),
    },
    {
      canCreateContract,
      canCreateOffer,
      canBookPurchase,
      canChangeCondition,
      canAttachConfiguration: canWriteStockItems && canWriteConfigurations,
      canEditConfiguration: canWriteConfigurations,
      canCorrectVin,
      canDelete: canWriteStockItems,
    },
    itemQuery.data?.leftStockAt ? formatDate(itemQuery.data.leftStockAt, locale) : null,
    creating !== null,
  )
  const purchaseStep = rowMenu.offered.recordPurchase

  // KAN-571 — the Stock list's row menu opens the car at the action picked
  // there (router state, never the URL). It runs once the car has loaded,
  // exactly as the header's would, and the state is dropped at once, so a
  // reload, Back or Forward never runs it again.
  // Each navigation's action runs at most once: React's StrictMode runs an
  // effect twice in development, and a second «Vertrag erstellen» would be a
  // second contract (the key on a navigation is unique).
  const location = useLocation()
  const openAction = embedded ? null : readStockOpenAction(location.state)
  const handledNavigation = useRef<string | null>(null)
  // The menu is judged with the session's permissions, so it waits for them:
  // before the session is read every role-gated action looks hidden.
  const sessionLoading = useAuth().loading
  const menuReady = Boolean(itemQuery.data) && !sessionLoading
  useEffect(() => {
    if (!openAction || !menuReady || handledNavigation.current === location.key) return
    handledNavigation.current = location.key
    navigate({ pathname: location.pathname, search: location.search, hash: location.hash }, { replace: true, state: null })
    // The menu offers only what this role and this car allow; a router state
    // made by hand asks for nothing more (the server refuses it anyway).
    const entry = rowMenu.offered[openAction]
    if (!entry || entry.disabled) return
    entry.onClick()
    // The menu is rebuilt on every render; the action runs once per
    // navigation that carries it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openAction, menuReady])

  // KAN-927 (FR-I-10, FR-S-14) — «Offerten & Verträge»: the Betrieb's offers
  // and contracts on this car, the same grid Contact 360 shows. Only for a user
  // who reads Verkauf (the tab is not shown otherwise).
  const offersQuery = useQuery({
    queryKey: ['stock-item', id, 'offers'],
    // KAN-953: every page, so no deal is cut off.
    queryFn: () => fetchEveryPage<SalesOfferRead>(`/sales/offers?stockItemId=${id}`),
    enabled: Boolean(id) && readsSales,
  })
  const contractsQuery = useQuery({
    queryKey: ['stock-item', id, 'contracts'],
    queryFn: () => fetchEveryPage<SalesContractRead>(`/sales/contracts?stockItemId=${id}`),
    enabled: Boolean(id) && readsSales,
  })
  const dealCount =
    offersQuery.data && contractsQuery.data ? toContactDealRows(offersQuery.data.items, contractsQuery.data.items).length : undefined

  const ledgerEntries = ledgerQuery.data?.items ?? []
  // KAN-1265 PR 14 (Anto, 21.12.2026): six tabs below the drawn top, in his order, each with its count where it
  // has entries; the ids are today's (the tab is in the address, so links keep working), «technical» new.
  const tabs: DetailTab[] = [
    { id: 'details', label: t('stockDetail.tabs.details') },
    { id: 'publishing', label: t('stockDetail.tabs.publishing'), count: entries(photoCount) },
    { id: TECHNICAL_TAB, label: t('stockDetail.tabs.technical') },
    ...(showsWagenbuch ? [{ id: 'wagenbuch', label: t('stockDetail.tabs.wagenbuch'), count: entries(ledgerEntries.length) }] : []),
    // The car's valuations are read under Bewertungen's own row (KAN-927 PR-2).
    ...(showsValuations ? [{ id: 'evaluation', label: t('stockDetail.tabs.evaluation'), count: entries(valuationCount) }] : []),
    ...(readsSales ? [{ id: 'offersContracts', label: t('stockDetail.tabs.offersContracts'), count: entries(dealCount) }] : []),
  ]

  // KAN-1265 PR 9a-2 (ruling f): the order card's line on cost basis and margin, for a reader shown them.
  const marginFiguresShown = useMarginFiguresShown(itemQuery.data ?? { purchaseDate: null, purchasePrice: null, costBasis: null, supplierIsVatRegistered: null })

  if (itemQuery.isLoading) return <PageLoading shape="record" />
  // KAN-926: a deleted car reads as any unknown one (404) — an old link, Back after «Löschen».
  if (itemQuery.error instanceof ApiError && itemQuery.error.status === 404) {
    return (
      <Alert color="blue" variant="light" title={t('stockDetail.notFound.title')}>
        {t('stockDetail.notFound.body')}{' '}
        {!embedded && (
          <Anchor component={Link} to="/stock" inherit>
            {t('stockDetail.notFound.toList')}
          </Anchor>
        )}
      </Alert>
    )
  }
  if (itemQuery.isError || !itemQuery.data) {
    return (
      <Alert color="red" title={t('stockDetail.errors.failedToLoad')}>
        {apiRefusalText(t, itemQuery.error, 'stockDetail.errors.somethingWentWrong')}
      </Alert>
    )
  }

  const item = itemQuery.data
  const leftStockDate = item.leftStockAt ? formatDate(item.leftStockAt, locale) : null
  // A car bought meanwhile (or one that left stock) shows no purchase to make.
  const purchasing = purchaseOpen && canBookPurchase && !purchaseBooked(item) && item.leftStockAt == null
  // KAN-510: «Konfiguration bearbeiten» where the row menu offers it (not on a car a contract reserves).
  const editStep = rowMenu.offered.editConfiguration
  const mayEditConfiguration = editStep != null && !editStep.disabled

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* KAN-1265: the board's «Zuletzt geändert» sits right of the breadcrumb; the kit's
          topbar takes no text there, so it heads the page on the right. The item's own
          last write (`updatedAt`): its photos, listing and Wagenbuch are written elsewhere.
          PR 14b (ruling zz): beside it «Kundenansicht», the list's switch; in the customer's view it alone. */}
      <Group justify="flex-end" gap="md" wrap="wrap">
        {!customerView && (
          <div data-testid="stock-last-changed" style={{ fontSize: typography.meta.size, color: typography.meta.color }}>
            {t('stockDetail.hero.lastChanged', { date: formatDate(item.updatedAt, locale) })}
          </div>
        )}
        {!embedded && (
          <Button
            size="xs"
            variant={customerView ? 'filled' : 'default'}
            leftSection={<Presentation size={14} />}
            onClick={() => setCustomerView(!customerView)}
            aria-pressed={customerView}
          >
            {t(customerView ? 'stockList.customerView.end' : 'stockList.customerView.start')}
          </Button>
        )}
      </Group>
      {customerView ? (
        // The customer's head: the car's name, no S-number, VIN, badge or action (ADR-061's header stays the
        // working page's; nothing of its action contract changes).
        <DetailHeader labels={{ moreActions: t('common.moreActions') }} entityMark={<Warehouse size={24} />} title={item.vehicleLabel} businessKey="" />
      ) : (
        <DetailHeader
          labels={{ moreActions: t('common.moreActions') }}
          entityMark={<Warehouse size={24} />}
          title={item.vehicleLabel}
          businessKey={item.vin ? `${item.stockNumber} · ${item.vin}` : item.stockNumber}
          // KAN-1265: the car page's badges, the board's three first, under the car's name.
          badges={<CarBadges item={item} locale={locale} />}
          alternativeAction={rowMenu.alternative}
          primaryAction={rowMenu.primary}
          overflowActions={rowMenu.overflow}
        />
      )}

      {customerView && (
        <PresentationBoundary>
          <CarCustomerView item={item} locale={locale} activeTab={isCustomerTab(activeTab) ? activeTab : 'details'} onTabChange={setActiveTab} />
        </PresentationBoundary>
      )}

      {!customerView && draftDiscard.refusal != null && (
        <Alert color="red" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={draftDiscard.clearRefusal}>
          {apiRefusalText(t, draftDiscard.refusal, 'stockDetail.purchase.draft.discardFailed')}
        </Alert>
      )}
      {draftDiscard.question}

      {!customerView && createError && (
        <Alert color="red" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setCreateError(null)}>
          {createError}
        </Alert>
      )}

      {/* KAN-1265: the drawn top — photo, key facts and sale price box — always visible
          above the tabs, under the header (name, S-number, badges, its actions: ADR-061). */}
      {!customerView && <CarHero item={item} locale={locale} onChangePrice={canWriteStockItems && !purchasing ? openPriceCard : undefined} />}

      {/* KAN-1265 PR 10: the purchase in place, under the hero. Hidden, not unmounted, while
          presenting: what was typed survives the customer's view. */}
      {/* KAN-1265 PR 13b: a draft named by the car is read before the purchase opens on it. */}
      {purchasing && !customerView && openedOn === undefined && draftQuery.isPending && (
        <Group justify="center" p="lg" data-purchase-draft-loading="">
          <Loader size="sm" />
        </Group>
      )}
      {purchasing && !customerView && openedOn === undefined && draftQuery.isError && (
        <Alert color="red">
          <Stack gap="xs" align="flex-start">
            <span>{t('stockDetail.purchase.draft.loadFailed')}</span>
            <Group gap="xs">
              <Button variant="default" size="xs" onClick={() => void draftQuery.refetch()}>
                {t('common.retry')}
              </Button>
              <Button variant="subtle" size="xs" onClick={() => setPurchaseOpen(false)}>
                {t('common.cancel')}
              </Button>
            </Group>
          </Stack>
        </Alert>
      )}
      {purchasing && openedOn !== undefined && (
        // Hidden, not unmounted, in the customer's view too: what was typed survives it.
        <div hidden={presenting || customerView}>
          <CarPurchaseInPlace
            stockItemId={item.id}
            onClose={() => setPurchaseOpen(false)}
            closeOverlay={embedded ? overlay.pop : undefined}
            opener={purchaseOpener}
            // KAN-146: a stornoed car is back in pipeline with its VIN and is
            // bought again under it — the purchase asks for none.
            requiresVin={item.lifecycleStatus === 'pipeline' && item.vin == null}
            configurationId={item.configurationId ?? null}
            tradeInVin={item.tradeInVin ?? null}
            // KAN-1265 PR 9a-2: the order's supplier, unless the car is a trade-in, whose contact wins.
            preselectedSupplierId={item.tradeInContactId ?? item.orderedFromContactId ?? null}
            preselectedFromTradeIn={item.tradeInContactId != null}
            onEditConfiguration={mayEditConfiguration ? editConfiguration : undefined}
            editConfigurationDisabledReason={editStep?.disabled ? editStep.disabledReason : undefined}
            onAttachConfiguration={rowMenu.offered.attachConfiguration?.onClick}
            orderedFrom={item.orderedFromLabel ?? null}
            listPrice={item.listPrice ?? null}
            used={item.condition === 'used'}
            tradeIn={isTradeInStockItem(item)}
            onSubmit={recordPurchase}
            draft={openedOn}
            onSaveDraft={saveDraft.save}
            onDiscardDraft={(close) => draftDiscard.ask(openedVersion, close)}
            locale={locale}
          />
        </div>
      )}

      {/* KAN-1265 PR 3: the sale price set in place, between the top and the open points, for a
          role that may write the stock item; never in present mode (its own screen over the page). */}
      {/* Hidden, not unmounted, while presenting: a half-typed amount survives the customer's view. */}
      {priceCardOpen && canWriteStockItems && (
        <div hidden={presenting || purchasing || customerView}>
          <CarPriceInPlace
            item={item}
            onSave={saveField}
            onReload={reload}
            onClose={() => setPriceCardOpen(false)}
            focusRequest={priceFocusRequest}
          />
        </div>
      )}

      {/* KAN-1265: what the car still needs, each point with its step, above the tabs.
          «Einkauf erfassen» and «Offerte erstellen» are the row menu's own actions (ADR-061),
          never disabled here (ADR-400 (3)): where the menu disables «Einkauf erfassen» (bought,
          left stock) its point or the whole box is gone, and «Offerte erstellen» waiting for a
          deal being created (offer or contract) is that request in flight, as the row menu's
          `creatingDeal` makes both deal actions wait (one car, one deal at a time). Inside the offer workspace (`embedded`)
          no «Offerte erstellen»: it would leave it (ADR-059). */}
      {!purchasing && !customerView && (
        <CarOpenPoints
          item={item}
          locale={locale}
          recordPurchase={
            purchaseStep && !purchaseStep.disabled
              ? {
                  // KAN-1265 PR 13b (the board): a purchase begun and left says so on its step.
                  label: draftSummary != null ? t('stockDetail.openPoints.notBought.resume') : purchaseStep.label,
                  onClick: purchaseStep.onClick,
                }
              : undefined
          }
          onDiscardDraft={draftSummary != null && purchaseStep && !purchaseStep.disabled ? () => draftDiscard.ask(draftSummary.version) : undefined}
          onSetPrice={canWriteStockItems ? openPriceCard : undefined}
          editing={priceCardOpen && canWriteStockItems && !presenting}
          onAddPhotos={canPublish ? () => setActiveTab('publishing') : undefined}
          onOpenPublishing={() => setActiveTab('publishing')}
          canPublish={canPublish}
          onReload={reload}
          createOffer={
            !embedded && readsSales && rowMenu.alternative
              ? { label: rowMenu.alternative.label, onClick: rowMenu.alternative.onClick, loading: creating !== null }
              : undefined
          }
        />
      )}

      {!purchasing && !customerView && <DetailTabs tabs={tabs} activeTab={activeTab} onTabChange={setActiveTab} />}

      {/* Hidden, not unmounted, while purchasing: a header action that runs on this tab («Konfiguration
          bearbeiten», «Konfiguration zuordnen») runs at the click, over the purchase, never later, whichever tab was open. */}
      {!customerView && (activeTab === 'details' || purchasing) && (
        <div hidden={purchasing}>
          <DetailsTab
            part="overview"
            item={item}
            locale={locale}
            onSaveField={saveField}
            onSaveTakeOver={saveTakeOver}
            onReload={reload}
            canEditStockItem={canWriteStockItems}
            canRecordPurchase={canBookPurchase}
            marginFiguresShown={marginFiguresShown}
            canAttachConfiguration={canWriteStockItems && canWriteConfigurations}
            canEditConfiguration={canWriteConfigurations}
            canCorrectVin={canCorrectVin}
            canReloadCatalogueDetails={canReloadCatalogueDetails}
            onStartPurchase={openPurchase}
            onPurchaseStornoed={purchaseStornoed}
            requestedAction={detailsAction}
            onRequestedActionHandled={() => setDetailsAction(null)}
            // KAN-1265 PR 14b: «Verlauf» under the purchase card — also for a car that left stock, never while
            // presenting or purchasing (PR 7).
            history={!presenting && !purchasing ? <CarHistory stockItemId={item.id} locale={locale} /> : null}
            onOpenPhotos={() => setActiveTab('publishing')}
            onAddPhotos={canPublish ? () => setActiveTab('publishing') : undefined}
          />
        </div>
      )}
      {/* KAN-1265 PR 14: «Technik & Ausstattung» — the configuration (kept mounted, hidden, while purchasing, as the
          overview: a configuration action from the header runs over the purchase) and the equipment summary. */}
      {!customerView && (activeTab === TECHNICAL_TAB || purchasing) && (
        <div hidden={purchasing}>
          <DetailsTab
            part="technical"
            item={item}
            locale={locale}
            onSaveField={saveField}
            onSaveTakeOver={saveTakeOver}
            onReload={reload}
            canEditStockItem={canWriteStockItems}
            canRecordPurchase={canBookPurchase}
            marginFiguresShown={marginFiguresShown}
            canAttachConfiguration={canWriteStockItems && canWriteConfigurations}
            canEditConfiguration={canWriteConfigurations}
            canCorrectVin={canCorrectVin}
            canReloadCatalogueDetails={canReloadCatalogueDetails}
            onStartPurchase={openPurchase}
            onPurchaseStornoed={purchaseStornoed}
            requestedAction={detailsAction}
            onRequestedActionHandled={() => setDetailsAction(null)}
          />
        </div>
      )}
      {!customerView && activeTab === TECHNICAL_TAB && !purchasing && <CarEquipmentCard stockItemId={item.id} />}
      <ChangeConditionDialog
        opened={conditionOpen}
        onClose={() => setConditionOpen(false)}
        item={item}
        onChanged={(updated) => stockItemWritten(queryClient, updated)}
      />
      {/* KAN-557 — the dialog updates the stock item's cache and re-reads the
          configuration and the vehicle-mdm record the correction rewrote. */}
      <VinCorrectionDialog opened={vinCorrectionOpen} onClose={() => setVinCorrectionOpen(false)} item={item} />
      <DeleteStockItemDialog opened={deleteOpen} onClose={() => setDeleteOpen(false)} item={item} onDeleted={leaveDeleted} onReload={reload} />
      {presenting && <StockPresentMode item={item} locale={locale} onExit={() => setPresenting(false)} />}
      {!customerView && activeTab === 'publishing' && !purchasing && (
        <PublishingTab
          stockItemId={item.id}
          locale={locale}
          canPublish={canPublish}
          // KAN-934: «Marke»/«Typ» missing — the row menu's own way out.
          identityAction={rowMenu.offered.attachConfiguration ?? rowMenu.offered.editConfiguration}
        />
      )}
      {!customerView && activeTab === 'wagenbuch' && showsWagenbuch && !purchasing && (
        <WagenbuchTab
          entries={ledgerEntries}
          locale={locale}
          onRecordCost={recordCost}
          leftStockDate={leftStockDate}
          canRecordCost={canBookPurchase}
          onRefresh={() => void ledgerQuery.refetch()}
          refreshing={ledgerQuery.isRefetching}
        />
      )}
      {!customerView && activeTab === 'evaluation' && showsValuations && !purchasing && (
        <EvaluationTab
          stockItemId={item.id}
          locale={locale}
          vin={item.vin}
          vehicleId={item.vehicleId}
          firstRegistrationDate={item.firstRegistrationDate}
        />
      )}
      {!customerView && activeTab === 'offersContracts' && readsSales && !purchasing && (
        <OffersContractsTab
          offers={offersQuery.data?.items ?? []}
          contracts={contractsQuery.data?.items ?? []}
          loading={offersQuery.isLoading || contractsQuery.isLoading}
          error={
            [offersQuery.error, contractsQuery.error].some(isRefused)
              ? t('stockDetail.errors.offersContractsNotPermitted')
              : offersQuery.isError || contractsQuery.isError
                ? t('stockDetail.errors.failedToLoadOffersContracts')
                : null
          }
          onDealsChanged={() => {
            void offersQuery.refetch()
            void contractsQuery.refetch()
          }}
          locale={locale}
          emptyStateText={{
            title: t('stockDetail.offersContracts.emptyState.title'),
            description: t('stockDetail.offersContracts.emptyState.description'),
          }}
        />
      )}
    </div>
  )
}
