import { useEffect, useId, useRef, useState } from 'react'
import { Alert, Button, Checkbox, Group, Modal, Paper, Stack, Text, TextInput, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChfInput, focusRefusedEntry, formatCurrencyChf, hasOpenEntry, Picker, ProcessParts, StickyActionFooter, type PickerRow, type ProcessPart } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { ConfigurationRead, ContactPage, ContactRead, PurchaseDraftRead, PurchaseDraftWrite } from '../../../../api/types'
import { ContactCreateDialog } from '../../../contact'
import { needsSupplierRole, sellerRolesForType, supplierLabel, supplierVatPrefill } from './supplierContact'
import { formatKilometres, todayLocalIsoDate } from '../../../../utils/format'
import { MAX_MILEAGE_KM } from '../../../../shared/mileage'
import { apiRefusalText, isStaleVersion } from '../../../../utils/apiRefusal'
import { normalisedVin, normalisedVinOrChassisNumber, vinRefusalKey } from '../../../../utils/vin'
import { priceReference } from '../../pricePlausibility'
import { usePriceConfirmation } from './usePriceConfirmation'
import { useFieldHint } from '../../../../hooks/useFieldHint'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useDiscardQuestion } from '../../../../shared/useDiscardQuestion'
import { purchasePriceLabelKey } from './purchasePriceLabel'
import { PurchaseConfigurationPart, type PurchaseConfigurationOrigin } from './PurchaseConfigurationPart'
import { purchaseConfigurationChanges } from './purchaseConfigurationChanges'
import { PurchaseTechnicalPart } from './PurchaseTechnicalPart'
import { usePurchaseTechnical, type PurchaseTechnicalFacts } from './usePurchaseTechnical'
import { DateField } from '../../../../shared/DateField'
import { draftStartedLine } from './purchaseDraftLine'

/** A ChfInput's value as a number, or '' while it holds none. Mantine hands
 * some values over as text (KAN-920: «0» came as a string and read as empty). */
function asAmount(value: string | number): number | '' {
  if (typeof value === 'number') return value
  const parsed = Number(value)
  return value.trim() === '' || Number.isNaN(parsed) ? '' : parsed
}

/** What «Einkauf buchen» sends (`RecordPurchaseRequest`). */
export type PurchaseBooking = PurchaseTechnicalFacts & {
  supplierContactId: string
  supplierIsVatRegistered: boolean
  purchasePrice: string
  purchaseDate: string
  purchaseInvoiceRef?: string
  vin?: string
  additionalCosts?: string
}

interface CarPurchaseInPlaceProps {
  /** The car: «Technische Angaben» reads the km known of it before (PR 12b). */
  stockItemId: string
  /** Leaves the purchase: after a booking, or by «Abbrechen» (asked first when something was typed). */
  onClose: () => void
  /** Inside an overlay layer (the car page opened from a deal): the layer's close, so its ✕ and Escape ask
   * «Eingaben verwerfen?» too (ADR-401) before they throw typed entries away. */
  closeOverlay?: () => void
  /** What had the focus when the purchase was opened: it gets it back on closing, if it is still on the page. */
  opener?: Element | null
  /** KAN-446: a pipeline item is bought with its VIN, which puts it on stock. */
  requiresVin?: boolean
  /** KAN-510: the item's configuration. Its VIN prefills the field, and the
   * booking refuses another (422 `configuration_vin_differs`), and is where a
   * VIN naming a merged record is corrected (409 `vin_names_merged_vehicle`,
   * KAN-736). */
  configurationId?: string | null
  /** KAN-536: the VIN the contract holds for a trade-in (the item's
   * `tradeInVin`). It prefills the field when the configuration carries
   * none, and the booking refuses another (422 `trade_in_vin_differs`). */
  tradeInVin?: string | null
  /** The supplier preselected when the purchase opens — the exceptions to the
   * picker contract's «nothing is preselected» (UI/UX Specification), which
   * the user can change: KAN-465/KAN-820 (Anto, 2026-12-11, option B) the
   * contact who traded the car in (the item's `tradeInContactId`), and
   * KAN-1265 PR 9a-2 (Anto, 24.12.2026) an ordered car's «Bestellt bei»
   * (`orderedFromContactId`). The trade-in's contact wins (the caller's). */
  preselectedSupplierId?: string | null
  /** The preselected supplier is the trade-in's contact: after «Ändern» it
   * stays offered with one click (KAN-820). An order's supplier is
   * preselected only. */
  preselectedFromTradeIn?: boolean
  /** KAN-510, KAN-736: offered beside those refusals — opens the configuration for
   * editing, where a wrong VIN is corrected. Omitted when the user's role
   * may not write configurations. */
  onEditConfiguration?: (configuration: ConfigurationRead) => void
  /** KAN-1265 PR 11: why «Konfiguration ändern» is not offered on this car (the row menu's reason: a
   * contract reserves it). */
  editConfigurationDisabledReason?: string
  /** KAN-1265 PR 11: «Konfiguration zuordnen» on a car without a configuration, where the row menu offers it. */
  onAttachConfiguration?: () => void
  /** An ordered car's «Bestellt bei» (`orderedFromLabel`), named in «Konfiguration prüfen». */
  orderedFrom?: string | null
  /** KAN-920: the car's list price — what the purchase price is judged
   * against (more than 3× or less than ⅓ asks the dealer to confirm). */
  listPrice?: string | null
  /** The board's price label (ruling v): a used car is bought «laut Rechnung», a trade-in's
   * price is its «Eintauschpreis». */
  used?: boolean
  tradeIn?: boolean
  onSubmit: (data: PurchaseBooking) => Promise<void>
  /** KAN-1265 PR 13b (ADR-456, rulings oo, rr): the draft this purchase resumes, read before it opens; its
   * fields start the form, and the header says who began it and when. */
  draft?: PurchaseDraftRead | null
  /** «Später weitermachen» (rulings ss, uu): saves the form as the car's draft (`PUT …/purchase-draft`);
   * the purchase then closes. Absent: no draft is offered (a role that may not book never opens it). */
  onSaveDraft?: (draft: PurchaseDraftWrite) => Promise<void>
  /** «Entwurf verwerfen» in a resumed purchase (ruling tt): the page asks first and closes the purchase. */
  /** «Entwurf verwerfen» in the resumed purchase: asks, discards, then calls `close` (the focus handed back). */
  onDiscardDraft?: (close: () => void) => void
  /** The page's language, for the date the draft was begun. */
  locale?: string
}

/**
 * KAN-1265 PR 10 (ADR-380 (5), ADR-429; Anto, 24.12.2026, rulings v, w, x): «Einkauf erfassen» on
 * the car's own page, no longer a dialog — the page shows it in place of its open points and tabs.
 * Three parts as tiles (the kit's `ProcessParts`): «Konfiguration» (`PurchaseConfigurationPart`, PR 11:
 * the configuration read-only with «Konfiguration ändern», the VIN, «Konfiguration stimmt»; rulings y, z,
 * aa), «Technische Angaben» (`PurchaseTechnicalPart`, PR 12b: the km, the Typenschein-Nr., the keys, the
 * tyres and the take-over condition; rulings bb, cc, ee, ii, jj), and «Einkauf» with today's fields. Its act sits in the kit's process bar: «Abbrechen» at
 * the left (asks «Eingaben verwerfen?» when something was typed, ADR-401; «Später weitermachen»
 * once drafts exist, PR 13), what is still open in words, «Einkauf buchen» at the right. The price
 * field says the board's words (`purchasePriceLabel.ts`).
 *
 * What follows was the retired dialog's, unchanged in what it sends and refuses.
 *
 * WP-7 PR-3. `supplierIsVatRegistered` drives the backend's own
 * notional-input-tax prefill (Art. 28a MWSTG) — never computed here, this
 * purchase only collects the raw purchase facts.
 *
 * KAN-272 (ADR-035): a failed save says so and keeps the purchase open with
 * what was entered, so the retry — under the same Idempotency-Key — is one
 * click away.
 *
 * KAN-446 (ADR-045, FR-V-04): for a pipeline item the VIN is required — the
 * booking promotes the item into stock with it. The API normalises it; a
 * malformed one (a schema 422 on `vin`) and one already in stock are said in
 * the UI language.
 *
 * KAN-510 (Anto, 2026-11-01): the VIN is prefilled from the item's
 * configuration when it carries one (a car recorded with its VIN), read as
 * every host reads it (`['configuration', id]`, the card's query), and
 * follows it when the configuration is corrected. A different VIN is
 * refused by the server; the refusal says so and offers «Konfiguration
 * bearbeiten». A configuration without a VIN (a factory order) leaves the
 * field to the user, as before.
 *
 * KAN-536 (Anto, 2026-11-12, option A): a trade-in's pipeline item knows the
 * VIN its contract holds. It prefills the field when no configuration VIN
 * does (the configuration's decides when there is one, as on the server); a
 * different VIN is refused by the server and said in the UI language
 * (`apiRefusal.reasons.trade_in_vin_differs`). The signed contract is
 * frozen, so that refusal offers no edit.
 *
 * KAN-465 (PRD-Stock: supplier = reference + label; Anto, 2026-11-21, option
 * A): the supplier is a contact, picked with the contact search or created
 * inline in the one create dialog with the supplier role preset. Picking a
 * contact without that role gives it the role on booking (a PATCH of the
 * contact, audited by Contacts) before the purchase is booked. The contact's
 * VAT status prefills «Lieferant ist MWST-pflichtig» (`supplierVatPrefill`,
 * the server's rule); the user may change it, and the server audits the
 * override.
 *
 * KAN-1262 (ADR-380 (4); Anto, 2026-12-10): a private seller stays a plain
 * contact. Only a business is given the supplier role (`needsSupplierRole`);
 * the inline create presets «Lieferant» for a business and no role for a
 * private person (`sellerRolesForType`); search and the picked seller name a
 * private person «(privat)». The trade-in's preselected contact (KAN-820)
 * follows the same rule.
 *
 * KAN-1261 (ADR-380 (3); Anto, 2026-12-10): from a supplier who charges VAT
 * the price is typed without VAT, so the field says so while «Lieferant ist
 * MWST-pflichtig» is ticked (the board's words since KAN-1265 PR 10); the label
 * follows the tick at once. The number is sent as typed:
 * it is the Einstandspreis; the cost basis counts it with its VAT (KAN-1327).
 *
 * KAN-920: the VIN and the price are checked here, with a message at the
 * field, as the server checks them (422): a VIN is 17 characters
 * (`normalisedVin`), or the chassis number of a pre-1981 car, which is bought
 * under its configuration (`chassis_number_requires_configuration`) — so a
 * chassis number is accepted only as the configuration's own, with a first
 * registration before 1981. The price is above zero; a price far from the
 * car's list price asks for confirmation, never refuses (Anto, Q1). The
 * optional «Nebenkosten» (Zoll, Transport, …) are booked as a Wagenbuch
 * `landed_cost` line with the purchase (Anto, Q2; ADR-254).
 */
export function CarPurchaseInPlace({
  stockItemId,
  onClose,
  closeOverlay,
  opener = null,
  requiresVin = false,
  configurationId = null,
  tradeInVin = null,
  preselectedSupplierId = null,
  preselectedFromTradeIn = false,
  onEditConfiguration,
  editConfigurationDisabledReason,
  onAttachConfiguration,
  orderedFrom = null,
  listPrice = null,
  used = false,
  tradeIn = false,
  onSubmit,
  draft: draftAtOpen = null,
  onSaveDraft,
  onDiscardDraft,
  locale = 'de-CH',
}: CarPurchaseInPlaceProps) {
  const { t } = useTranslation()
  // The draft as the purchase opened on it: the form starts from it, never follows a later read.
  const [draft] = useState(draftAtOpen)
  const priceConfirmation = usePriceConfirmation()
  const hint = useFieldHint()
  const [supplier, setSupplier] = useState<ContactRead | null>(null)
  const [supplierIsVatRegistered, setSupplierIsVatRegistered] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  const search = useQuery({
    queryKey: ['contact-search', debouncedQuery],
    queryFn: () => api.get<ContactPage>(`/contacts?q=${encodeURIComponent(debouncedQuery)}&limit=10`),
    enabled: pickerOpen && debouncedQuery.length > 0,
  })
  // KAN-1265 PR 13b: a resumed draft's supplier is the one it was left with (Contact names a merged one by
  // its survivor), with the VAT tick as it was left; else the trade-in's or the order's (KAN-820, PR 9a-2).
  const draftSupplierId = draft?.supplierContactId ?? null
  const draftVat = draft?.supplierIsVatRegistered ?? null
  const startingSupplierId = draftSupplierId ?? preselectedSupplierId
  const preselectedContact = useQuery({
    queryKey: ['contact', startingSupplierId],
    queryFn: () => api.get<ContactRead>(`/contacts/${startingSupplierId}`),
    enabled: startingSupplierId != null,
  })
  // KAN-820: preselected once per purchase (it is mounted for one), so «Ändern» is not undone by it.
  const preselectedData = preselectedContact.data ?? null
  const [preselectedFor, setPreselectedFor] = useState<string | null>(null)
  // Something the user chose or typed: leaving then asks first (ADR-401). A preselection is not.
  const [supplierChosen, setSupplierChosen] = useState(false)
  // Unticking or ticking «Lieferant ist MWST-pflichtig» against the contact is a choice too (it is audited).
  const [vatChosen, setVatChosen] = useState(false)
  useEffect(() => {
    if (preselectedData == null || preselectedFor === preselectedData.id) return
    setPreselectedFor(preselectedData.id)
    if (supplier == null) {
      setSupplier(preselectedData)
      setSupplierIsVatRegistered(
        preselectedData.id === draftSupplierId && draftVat != null ? draftVat : (supplierVatPrefill(preselectedData) ?? false),
      )
    }
  }, [preselectedData, preselectedFor, supplier, draftSupplierId, draftVat])
  const vatPrefill = supplier ? supplierVatPrefill(supplier) : null
  const lacksSupplierRole = supplier != null && needsSupplierRole(supplier)
  // KAN-1262: a private seller is named «(privat)», never offered as a supplier.
  const sellerName = (contact: ContactRead) =>
    contact.contactType === 'individual'
      ? t('stockDetail.purchase.supplier.privateLabel', { name: supplierLabel(contact) })
      : supplierLabel(contact)

  const pickSupplier = (contact: ContactRead) => {
    setSupplierChosen(true)
    setSupplier(contact)
    // An unknown status starts unticked, never with the previous contact's value.
    setSupplierIsVatRegistered(supplierVatPrefill(contact) ?? false)
  }
  // What the form starts with: the draft's fields (kept as typed, ADR-456), else empty and today.
  const [today] = useState(() => todayLocalIsoDate())
  const [initial] = useState(() => ({
    purchasePrice: draft?.purchasePrice != null ? asAmount(draft.purchasePrice) : ('' as const),
    additionalCosts: draft?.additionalCosts != null ? asAmount(draft.additionalCosts) : ('' as const),
    purchaseDate: draft?.purchaseDate ?? today,
    purchaseInvoiceRef: draft?.purchaseInvoiceRef ?? '',
    vin: draft?.vin ?? '',
  }))
  const [purchasePrice, setPurchasePrice] = useState<number | ''>(initial.purchasePrice)
  const [purchaseDate, setPurchaseDate] = useState(initial.purchaseDate)
  const [purchaseInvoiceRef, setPurchaseInvoiceRef] = useState(initial.purchaseInvoiceRef)
  const [additionalCosts, setAdditionalCosts] = useState<number | ''>(initial.additionalCosts)
  const [vin, setVin] = useState(initial.vin)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [vinDiffers, setVinDiffers] = useState(false)

  const configurationQuery = useQuery({
    queryKey: ['configuration', configurationId],
    queryFn: () => api.get<ConfigurationRead>(`/configurations/${configurationId}`),
    // KAN-1265 PR 11: read on every car with one — «Konfiguration prüfen» shows it.
    enabled: configurationId != null,
  })
  const configuration = configurationQuery.data ?? null
  const configurationVin = configuration?.vin ?? null

  const knownVin = configurationVin ?? (requiresVin ? tradeInVin : null)
  const technical = usePurchaseTechnical({ stockItemId, configuration, draft })
  // Ruling ee: the Typenschein-Nr. is saved to the configuration, which only a role that may change the
  // configuration, on a car no contract freezes, may do; else the part shows it read-only.
  const typeApprovalEditable = onEditConfiguration != null && editConfigurationDisabledReason == null

  // A VIN the draft was left with stays as typed (the booking judges it); else the known one prefills.
  useEffect(() => {
    if (knownVin && !initial.vin) setVin(knownVin)
  }, [knownVin, initial.vin])

  // KAN-920: the VIN the server would take — a VIN, or the configuration's
  // own pre-1981 chassis number — or null when it would refuse it.
  const vinToSend = (() => {
    const asVin = normalisedVin(vin)
    if (asVin) return asVin
    const asChassis = normalisedVinOrChassisNumber(vin)
    const firstRegistration = configuration?.firstRegistrationDate ?? null
    return asChassis != null && asChassis === configurationVin && firstRegistration != null && firstRegistration < '1981-01-01'
      ? asChassis
      : null
  })()

  // KAN-1265 PR 11 (ruling z): the configuration as the purchase found it, once per configuration (one
  // assigned meanwhile is its own baseline); what changed since is said under the part.
  const [baseline, setBaseline] = useState<ConfigurationRead | null>(null)
  useEffect(() => {
    if (configuration != null && baseline?.id !== configuration.id) setBaseline(configuration)
  }, [configuration, baseline])
  const spelled = (value: string | null | undefined) => (value ? normalisedVinOrChassisNumber(value) ?? value.trim().toUpperCase() : null)
  // «VIN geändert» once the configuration's VIN was saved anew (in the configurator): a VIN only typed
  // differently is no change but one the booking refuses (`configuration_vin_differs`).
  const vinChanged = baseline != null && configuration != null && spelled(configuration.vin) !== spelled(baseline.vin)
  const changes = purchaseConfigurationChanges(baseline, configuration, vinChanged)

  // Ruling aa: «Konfiguration stimmt» holds for the configuration and VIN it was pressed on; any save of
  // the configuration (its version) or another VIN takes it back. Nothing of it is stored: the booking is
  // audited, each configuration save by Vehicle.
  const confirmationOf = configuration ? `${configuration.id}:${configuration.version}:${spelled(vin) ?? ''}` : null
  const [confirmedOn, setConfirmedOn] = useState<string | null>(null)
  useEffect(() => {
    if (confirmedOn != null && confirmedOn !== confirmationOf) setConfirmedOn(null)
  }, [confirmedOn, confirmationOf])
  const confirmed = confirmedOn != null && confirmedOn === confirmationOf
  const origin: PurchaseConfigurationOrigin = tradeIn ? 'tradeIn' : used ? 'used' : 'ordered'

  // KAN-847: the submit is never held back; it says what is missing and sends nothing.
  const missing = useMissingFields({
    vin: !requiresVin
      ? undefined
      : !vin.trim()
        ? t('stockDetail.purchase.missing.vin')
        : vinToSend == null
          ? t('stockDetail.purchase.invalid.vin')
          : undefined,
    configuration: configurationId != null && !confirmed ? t('stockDetail.purchase.inPlace.configuration.missing') : undefined,
    ...technical.problems,
    supplier: supplier == null ? t('stockDetail.purchase.missing.supplier') : undefined,
    purchasePrice:
      purchasePrice === ''
        ? t('stockDetail.purchase.missing.purchasePrice')
        : purchasePrice <= 0
          ? t('stockDetail.purchase.invalid.purchasePrice')
          : undefined,
    additionalCosts:
      additionalCosts !== '' && additionalCosts < 0 ? t('stockDetail.purchase.invalid.additionalCosts') : undefined,
    purchaseDate: !purchaseDate ? t('stockDetail.purchase.missing.purchaseDate') : undefined,
  })

  // The process bar's words: what is still open, in the board's short names and the fields' order.
  const p = missing.problems
  const open = [
    p.vin === undefined ? null : !vin.trim() ? 'vin' : 'vinInvalid',
    p.configuration === undefined ? null : 'configuration',
    ...technical.open,
    p.supplier === undefined ? null : 'supplier',
    p.purchasePrice === undefined ? null : purchasePrice === '' ? 'purchasePrice' : 'purchasePriceInvalid',
    p.additionalCosts === undefined ? null : 'additionalCosts',
    p.purchaseDate === undefined ? null : 'purchaseDate',
  ].filter((word): word is string => word !== null)
  const openWords = open
    .map((word) => t(`stockDetail.purchase.inPlace.open.${word}`, { limit: formatKilometres(MAX_MILEAGE_KM) }))
    .join(', ')
  const goToFirstOpen = () => {
    missing.guard()
    // «gültige VIN» is the VIN field, «Einkaufspreis als Betrag über null» the price field, «Kilometerstand
    // nur in Ziffern» the km.
    const field = open[0]?.replace(/(Invalid|TooHigh)$/, '')
    const target = document.querySelector<HTMLElement>(`[data-purchase-field="${field}"]`)
    target?.scrollIntoView?.({ block: 'center' })
    ;(target?.querySelector<HTMLElement>('input, button') ?? target)?.focus()
  }
  // A tile: to its part, without saying anything is missing.
  const goToPart = (id: 'configuration' | 'technical' | 'purchase') => () => {
    const part = document.querySelector<HTMLElement>(`[data-purchase-part="${id}"]`)
    part?.scrollIntoView?.({ block: 'start' })
    part?.focus()
  }
  const titleId = useId()
  // The focus: opened, the title takes it (the button pressed is gone or hidden), so the purchase is
  // announced; closed, it goes back to that button if it is still on the page, else to the hero's
  // «Preis ändern» or the selected tab.
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    titleRef.current?.focus()
  }, [])
  const close = () => {
    const back = opener
    onClose()
    setTimeout(() => {
      const target =
        back instanceof HTMLElement && back !== document.body && back.isConnected
          ? back
          : (document.querySelector<HTMLElement>('[data-car-hero-change-price]') ??
            document.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]'))
      target?.focus()
    })
  }

  // Against what the form started with — the draft's fields, or empty: a resumed draft left unchanged
  // leaves without a question and without a save.
  const typed =
    supplierChosen ||
    vatChosen ||
    purchasePrice !== initial.purchasePrice ||
    additionalCosts !== initial.additionalCosts ||
    purchaseInvoiceRef.trim() !== initial.purchaseInvoiceRef.trim() ||
    purchaseDate !== initial.purchaseDate ||
    confirmedOn != null ||
    technical.typed ||
    (requiresVin && vin.trim() !== (initial.vin || knownVin || ''))
  const purchaseRef = useRef<HTMLDivElement>(null)
  const discard = useDiscardQuestion(typed, closeOverlay, purchaseRef)

  const submit = async () => {
    if (focusRefusedEntry(purchaseRef.current) || !missing.guard()) return
    // KAN-920 (Anto, Q1): asked, never refused — the dealer can always save.
    if (
      purchasePrice !== '' &&
      !(await priceConfirmation.check({ price: purchasePrice, reference: priceReference([['listPrice', listPrice]]) }))
    ) {
      return
    }
    setSubmitting(true)
    setError(null)
    setVinDiffers(false)
    let contact = supplier
    try {
      // KAN-465: a contact picked without the supplier role gets it first —
      // Contacts' own write, audited there; a retry finds it held. KAN-1262:
      // only a business; a private seller is booked as he is.
      if (contact && needsSupplierRole(contact)) {
        contact = await api.patch<ContactRead>(
          `/contacts/${contact.id}`,
          { roles: [...(contact.roles ?? []), 'supplier'] },
          { 'If-Match': String(contact.version) },
        )
        setSupplier(contact)
      }
    } catch (err) {
      setError(apiRefusalText(t, err, 'stockDetail.purchase.supplier.roleFailed'))
      // A stale version (the contact changed meanwhile) is re-read, so the retry sends the current one.
      if (err instanceof ApiError && err.status === 409 && contact) {
        try {
          setSupplier(await api.get<ContactRead>(`/contacts/${contact.id}`))
        } catch {
          // the message above stands; «Ändern» picks the contact again
        }
      }
      setSubmitting(false)
      return
    }
    if (!contact) return
    try {
      // Ruling ee: a typed or changed Typenschein-Nr. goes to the configuration first (Vehicle's write;
      // rule 12: never in the booking). The save moves the configuration's version: a «Konfiguration
      // stimmt» pressed on it is kept, for the same configuration and VIN.
      const saved = await technical.saveTypeApproval()
      if (saved != null && confirmed) setConfirmedOn(`${saved.id}:${saved.version}:${spelled(vin) ?? ''}`)
    } catch (err) {
      // Someone saved the configuration meanwhile (or this save's answer was lost): it is read again, so the
      // retry sends its version. Its new version takes «Konfiguration stimmt» back (ruling aa); the
      // Typenschein-Nr. typed stays, to be saved with the next press.
      if (err instanceof ApiError && err.status === 409) {
        void configurationQuery.refetch()
        setError(t('stockDetail.purchase.technical.typeApprovalStale'))
      } else {
        setError(apiRefusalText(t, err, 'stockDetail.purchase.technical.typeApprovalFailed'))
      }
      setSubmitting(false)
      return
    }
    try {
      await onSubmit({
        ...technical.facts(),
        supplierContactId: contact.id,
        supplierIsVatRegistered,
        // A decimal string, never a JSON number: a number passes through a float (KAN-827).
        purchasePrice: String(purchasePrice),
        purchaseDate,
        purchaseInvoiceRef: purchaseInvoiceRef || undefined,
        ...(requiresVin && vinToSend ? { vin: vinToSend } : {}),
        ...(additionalCosts !== '' && additionalCosts > 0 ? { additionalCosts: String(additionalCosts) } : {}),
      })
      close()
    } catch (err) {
      if (err instanceof ApiError && err.status === 422 && err.details?.reason === 'configuration_vin_differs') {
        setVinDiffers(true)
        setError(t('stockDetail.purchase.configurationVinDiffers'))
        return
      }
      // KAN-736 (Anto, 2026-11-15): a VIN only a merged duplicate carries is
      // refused naming the record the car lives on (KAN-723); here the text
      // ends with the way out — the configuration's VIN decides the booking
      // (KAN-575), so it is corrected there. The shared wording stays for
      // «VIN korrigieren», where the VIN is typed and this way out is none.
      if (err instanceof ApiError && err.status === 409 && err.details?.reason === 'vin_names_merged_vehicle') {
        const params = { vehicleNumber: String(err.details.vehicleNumber ?? '—'), vin: String(err.details.vin ?? '—') }
        setVinDiffers(configurationId != null)
        setError(
          t(
            configurationId != null
              ? 'stockDetail.purchase.vinNamesMergedVehicle'
              : 'stockDetail.purchase.vinNamesMergedVehicleNoConfiguration',
            params,
          ),
        )
        return
      }
      // A VIN the API refuses (KAN-351) is named by its rule, never as a
      // generic «some entries are invalid».
      const vinRefusal = vinRefusalKey(err)
      setError(vinRefusal ? t(vinRefusal) : apiRefusalText(t, err, 'stockDetail.purchase.error'))
    } finally {
      setSubmitting(false)
    }
  }

  // KAN-1265 PR 13b (rulings ss, uu): «Später weitermachen» keeps the form as the car's draft — only on this
  // press, never automatically — and leaves. Nothing changed since it opened (nothing typed, or the draft
  // resumed as it was): it leaves without a save. A typed Typenschein-Nr. is the configuration's and is
  // saved there first, as the booking does (ruling ee: a fact of the car); the rest is kept as typed — a
  // half-typed VIN, a price at zero — and judged by the booking (ADR-456). Supplier without the supplier
  // role: the draft needs none (the booking gives it).
  const saveForLater = async () => {
    if (!onSaveDraft) return
    // A date the kit could not read is said at its field, as at booking: never saved as empty unasked.
    if (focusRefusedEntry(purchaseRef.current)) return
    if (!typed && !hasOpenEntry(purchaseRef.current)) {
      close()
      return
    }
    setSubmitting(true)
    setError(null)
    setVinDiffers(false)
    try {
      const saved = await technical.saveTypeApproval()
      if (saved != null && confirmed) setConfirmedOn(`${saved.id}:${saved.version}:${spelled(vin) ?? ''}`)
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        void configurationQuery.refetch()
        setError(t('stockDetail.purchase.technical.typeApprovalStale'))
      } else {
        setError(apiRefusalText(t, err, 'stockDetail.purchase.technical.typeApprovalFailed'))
      }
      setSubmitting(false)
      return
    }
    try {
      await onSaveDraft({
        ...technical.draft(),
        supplierContactId: supplier?.id ?? null,
        supplierIsVatRegistered: supplier ? supplierIsVatRegistered : null,
        // Decimal strings, never JSON numbers (KAN-827).
        purchasePrice: purchasePrice === '' ? null : String(purchasePrice),
        additionalCosts: additionalCosts === '' ? null : String(additionalCosts),
        purchaseDate: purchaseDate || null,
        purchaseInvoiceRef: purchaseInvoiceRef.trim() || null,
        vin: requiresVin ? vin.trim() || null : null,
      })
      setSubmitting(false)
      close()
    } catch (err) {
      // A colleague saved or discarded the draft meanwhile: the next press keeps this form (the hook
      // took the current version); a refusal is said in the UI language.
      setError(isStaleVersion(err) ? t('stockDetail.purchase.draft.stale') : apiRefusalText(t, err, 'stockDetail.purchase.draft.saveFailed'))
      setSubmitting(false)
    }
  }

  // The three parts of the board as tiles.
  const CONFIGURATION_PART = ['vin', 'vinInvalid', 'configuration']
  const TECHNICAL_PART: string[] = ['odometerKm', 'odometerKmInvalid', 'odometerKmTooHigh', 'keyCount']
  const configurationDone = !open.some((word) => CONFIGURATION_PART.includes(word))
  const technicalDone = !open.some((word) => TECHNICAL_PART.includes(word))
  const purchaseDone = !open.some((word) => !CONFIGURATION_PART.includes(word) && !TECHNICAL_PART.includes(word))
  const stateLabel = (done: boolean) => t(done ? 'stockDetail.purchase.inPlace.part.done' : 'stockDetail.purchase.inPlace.part.open')
  const parts: ProcessPart[] = [
    {
      id: 'configuration',
      label: t('stockDetail.purchase.inPlace.part.configuration'),
      state: configurationDone ? 'done' : 'open',
      stateLabel: stateLabel(configurationDone),
      // What is still open in the part: the VIN, the tick, or both.
      detail: !configurationDone
        ? t(
            !open.includes('configuration')
              ? 'stockDetail.purchase.inPlace.part.configurationVin'
              : open.some((word) => word.startsWith('vin'))
                ? 'stockDetail.purchase.inPlace.part.configurationOpen'
                : 'stockDetail.purchase.inPlace.part.configurationCheck',
          )
        : configurationId == null
          ? t('stockDetail.purchase.inPlace.part.configurationNone')
          : changes.length > 0
            ? t('stockDetail.purchase.inPlace.part.configurationChanged', { count: changes.length })
            : t('stockDetail.purchase.inPlace.part.configurationConfirmed'),
      onSelect: goToPart('configuration'),
    },
    {
      id: 'technical',
      label: t('stockDetail.purchase.inPlace.part.technical'),
      state: technicalDone ? 'done' : 'open',
      stateLabel: stateLabel(technicalDone),
      detail: technical.detail,
      onSelect: goToPart('technical'),
    },
    {
      id: 'purchase',
      label: t('stockDetail.purchase.inPlace.part.purchase'),
      state: purchaseDone ? 'done' : 'open',
      stateLabel: stateLabel(purchaseDone),
      detail: purchaseDone && purchasePrice !== '' ? formatCurrencyChf(purchasePrice) : t('stockDetail.purchase.inPlace.part.purchaseOpen'),
      onSelect: goToPart('purchase'),
    },
  ]

  return (
    <section aria-labelledby={titleId} data-car-purchase="" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Group gap="xs" align="baseline">
        <Title order={2} id={titleId} size="h3" ref={titleRef} tabIndex={-1} style={{ outline: 'none' }}>
          {t('stockDetail.purchase.inPlace.title')}
        </Title>
        <Text c="dimmed">{t('stockDetail.purchase.inPlace.partsHint')}</Text>
      </Group>
      {draft != null && (
        // Ruling rr: who began it and when; ruling tt: «Entwurf verwerfen» here too (asked first).
        <Group gap="sm" data-purchase-draft="">
          <Text size="sm" c="dimmed">
            {draftStartedLine(t, draft, locale)}
          </Text>
          {onDiscardDraft && (
            <Button variant="subtle" color="red" size="xs" onClick={() => onDiscardDraft(close)} disabled={submitting}>
              {t('stockDetail.purchase.draft.discard')}
            </Button>
          )}
        </Group>
      )}
      <ProcessParts label={t('stockDetail.purchase.inPlace.partsLabel')} parts={parts} />
      <PurchaseConfigurationPart
        hasConfiguration={configurationId != null}
        configuration={configuration}
        loadError={configurationQuery.error}
        onRetry={() => void configurationQuery.refetch()}
        origin={origin}
        orderedFrom={orderedFrom}
        listPrice={used ? null : listPrice}
        changes={changes}
        vinField={
          requiresVin && (
            <TextInput
              data-purchase-field="vin"
              {...hint(t('stockDetail.purchase.fields.vin'), t('stockDetail.purchase.fields.vinHint'))}
              value={vin}
              onChange={(e) => setVin(e.currentTarget.value)}
              error={missing.error('vin')}
              required
            />
          )
        }
        confirmed={confirmed}
        onToggleConfirmed={() => setConfirmedOn(confirmed ? null : confirmationOf)}
        confirmError={missing.error('configuration')}
        onChange={configuration && onEditConfiguration ? () => onEditConfiguration(configuration) : undefined}
        changeDisabledReason={editConfigurationDisabledReason}
        onAttach={onAttachConfiguration}
      />
      <PurchaseTechnicalPart
        technical={technical}
        hasConfiguration={configurationId != null}
        typeApprovalEditable={typeApprovalEditable}
        kmToday={used && !tradeIn}
        errors={{ odometerKm: missing.error('odometerKm'), keyCount: missing.error('keyCount') }}
      />
      <Paper ref={purchaseRef} withBorder radius="lg" p="lg" data-purchase-part="purchase" tabIndex={-1} role="group" aria-label={t('stockDetail.purchase.inPlace.part.purchase')}>
            <Stack gap="md">
              <Stack gap={4} data-purchase-field="supplier">
                <Text size="sm" fw={500}>
                  {t('stockDetail.purchase.fields.supplierName')}
                </Text>
                {supplier ? (
                  <Group gap="xs">
                    <Text size="sm" data-testid="purchase-supplier">
                      {sellerName(supplier)} · {supplier.contactNumber}
                    </Text>
                    <Button
                      variant="subtle"
                      size="xs"
                      onClick={() => {
                        setSupplierChosen(true)
                        setSupplier(null)
                      }}
                    >
                      {t('stockDetail.purchase.supplier.change')}
                    </Button>
                  </Group>
                ) : (
                  <Group gap="xs">
                    <Button variant="default" size="xs" onClick={() => setPickerOpen(true)}>
                      {t('stockDetail.purchase.supplier.search')}
                    </Button>
                    <Button variant="subtle" size="xs" onClick={() => setCreateOpen(true)}>
                      {t('stockDetail.purchase.supplier.create')}
                    </Button>
                    {preselectedFromTradeIn && preselectedContact.data && (
                      <Button variant="subtle" size="xs" onClick={() => pickSupplier(preselectedContact.data)}>
                        {t('stockDetail.purchase.supplier.useTradeInContact', { name: sellerName(preselectedContact.data) })}
                      </Button>
                    )}
                  </Group>
                )}
                {missing.error('supplier') && (
                  <Text size="xs" c="red">
                    {missing.error('supplier')}
                  </Text>
                )}
                {lacksSupplierRole && (
                  <Text size="xs" c="dimmed">
                    {t('stockDetail.purchase.supplier.roleWillBeAdded')}
                  </Text>
                )}
              </Stack>
              <Stack gap={4}>
                <Checkbox
                  label={t('stockDetail.purchase.fields.supplierIsVatRegistered')}
                  checked={supplierIsVatRegistered}
                  onChange={(e) => {
                    setSupplierIsVatRegistered(e.currentTarget.checked)
                    setVatChosen(true)
                  }}
                />
                {supplier && (
                  <Text size="xs" c="dimmed">
                    {vatPrefill === null
                      ? t('stockDetail.purchase.supplier.vatUnknown')
                      : supplierIsVatRegistered !== vatPrefill
                        ? t('stockDetail.purchase.supplier.vatOverridden')
                        : !supplier.vatStatusConfirmed && supplier.vatRegistered
                          ? t('stockDetail.purchase.supplier.vatFromContactUnconfirmed')
                          : t('stockDetail.purchase.supplier.vatFromContact')}
                  </Text>
                )}
              </Stack>
              <ChfInput
                data-purchase-field="purchasePrice"
                label={t(purchasePriceLabelKey({ vat: supplier ? supplierIsVatRegistered : null, used, tradeIn }))}
                value={purchasePrice}
                onChange={(v) => setPurchasePrice(asAmount(v))}
                error={missing.error('purchasePrice')}
                required
              />
              <ChfInput
                data-purchase-field="additionalCosts"
                {...hint(t('stockDetail.purchase.fields.additionalCosts'), t('stockDetail.purchase.fields.additionalCostsHint'))}
                value={additionalCosts}
                onChange={(v) => setAdditionalCosts(asAmount(v))}
                error={missing.error('additionalCosts')}
              />
              <DateField
                data-purchase-field="purchaseDate"
                label={t('stockDetail.purchase.fields.purchaseDate')}
                value={purchaseDate}
                onChange={setPurchaseDate}
                error={missing.error('purchaseDate')}
                required
              />
              <TextInput
                label={t('stockDetail.purchase.fields.purchaseInvoiceRef')}
                value={purchaseInvoiceRef}
                onChange={(e) => setPurchaseInvoiceRef(e.currentTarget.value)}
              />
              {error && (
                <Alert color="red" role="alert">
                  <Stack gap="xs" align="flex-start">
                    <span>{error}</span>
                    {vinDiffers && configuration && onEditConfiguration && (
                      <Button variant="default" size="xs" onClick={() => onEditConfiguration(configuration)}>
                        {t('stockDetail.configuration.edit')}
                      </Button>
                    )}
                  </Stack>
                </Alert>
              )}
            </Stack>
      </Paper>
      <StickyActionFooter
        exitAction={
          // Ruling ss: both ways out — «Später weitermachen» keeps the form, «Abbrechen» asks «Eingaben
          // verwerfen?» when something was typed and leaves a draft already held as it was.
          <Group gap="xs">
            {onSaveDraft && (
              // Drawn as the offer workspace draws its «Später weitermachen» (one process bar, ADR-378).
              <Button variant="subtle" onClick={() => void saveForLater()} disabled={submitting}>
                {t('stockDetail.purchase.draft.later')}
              </Button>
            )}
            <Button variant="subtle" onClick={() => discard.leave(close)} disabled={submitting}>
              {t('common.cancel')}
            </Button>
          </Group>
        }
        mainAction={{
          label: t('stockDetail.purchase.inPlace.book'),
          notReady:
            open.length > 0
              ? {
                  words: t('stockDetail.purchase.inPlace.stillOpen', { fields: openWords }),
                  pressedWords: t('stockDetail.purchase.inPlace.missing', { fields: openWords }),
                }
              : null,
          readyWords: t('stockDetail.purchase.inPlace.ready'),
          onClick: () => void submit(),
          onNotReady: goToFirstOpen,
          loading: submitting,
        }}
      />
      <Modal opened={pickerOpen} onClose={() => setPickerOpen(false)} title={t('stockDetail.purchase.supplier.search')}>
        <Picker
          rows={(search.data?.items ?? []).map(
            (c: ContactRead): PickerRow => ({ id: c.id, identifier: c.contactNumber, label: sellerName(c) }),
          )}
          query={query}
          onQueryChange={setQuery}
          onSelect={(row) => {
            const contact = search.data?.items.find((c) => c.id === row.id)
            if (contact) pickSupplier(contact)
            setPickerOpen(false)
          }}
          onCreateNew={() => {
            setPickerOpen(false)
            setCreateOpen(true)
          }}
          createLabel={t('stockDetail.purchase.supplier.create')}
          loading={search.isFetching}
          placeholder={t('stockDetail.purchase.supplier.search')}
          inputLabel={t('stockDetail.purchase.supplier.search')}
          emptyLabel={t('common.noMatches')}
          promptLabel={t('common.typeToSearch')}
        />
      </Modal>
      {priceConfirmation.dialog}
      <ContactCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        initialRoles={sellerRolesForType}
        onCreated={(contact) => {
          pickSupplier(contact)
          setCreateOpen(false)
        }}
      />
      {discard.question}
    </section>
  )
}
