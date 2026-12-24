import { useEffect, useState } from 'react'
import { Alert, Button, Checkbox, Group, Modal, Stack, Text, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChfInput, FormDialog, Picker, type PickerRow } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { ConfigurationRead, ContactPage, ContactRead } from '../../../../api/types'
import { ContactCreateDialog } from '../../../contact'
import { needsSupplierRole, sellerRolesForType, supplierLabel, supplierVatPrefill } from './supplierContact'
import { todayLocalIsoDate } from '../../../../utils/format'
import { apiRefusalText } from '../../../../utils/apiRefusal'
import { normalisedVin, normalisedVinOrChassisNumber, vinRefusalKey } from '../../../../utils/vin'
import { priceReference } from '../../pricePlausibility'
import { usePriceConfirmation } from './usePriceConfirmation'
import { useFieldHint } from '../../../../hooks/useFieldHint'
import { useMissingFields } from '../../../../shared/useMissingFields'

/** A ChfInput's value as a number, or '' while it holds none. Mantine hands
 * some values over as text (KAN-920: «0» came as a string and read as empty). */
function asAmount(value: string | number): number | '' {
  if (typeof value === 'number') return value
  const parsed = Number(value)
  return value.trim() === '' || Number.isNaN(parsed) ? '' : parsed
}

interface RecordPurchaseDialogProps {
  opened: boolean
  onClose: () => void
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
  /** The supplier preselected when the dialog opens — the exceptions to the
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
  /** KAN-920: the car's list price — what the purchase price is judged
   * against (more than 3× or less than ⅓ asks the dealer to confirm). */
  listPrice?: string | null
  onSubmit: (data: {
    supplierContactId: string
    supplierIsVatRegistered: boolean
    purchasePrice: string
    purchaseDate: string
    purchaseInvoiceRef?: string
    vin?: string
    additionalCosts?: string
  }) => Promise<void>
}

/**
 * WP-7 PR-3. `supplierIsVatRegistered` drives the backend's own
 * notional-input-tax prefill (Art. 28a MWSTG) — never computed here, this
 * dialog only collects the raw purchase facts.
 *
 * KAN-272 (ADR-035): a failed save says so and keeps the dialog open with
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
 * the price is typed without VAT, so the field reads «Einkaufspreis ohne MWST»
 * while «Lieferant ist MWST-pflichtig» is ticked and «Einkaufspreis (bezahlt)»
 * otherwise; the label follows the tick at once. The number is sent as typed:
 * it is the Einstandspreis and the margin's cost basis (ADR-254).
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
export function RecordPurchaseDialog({
  opened,
  onClose,
  requiresVin = false,
  configurationId = null,
  tradeInVin = null,
  preselectedSupplierId = null,
  preselectedFromTradeIn = false,
  onEditConfiguration,
  listPrice = null,
  onSubmit,
}: RecordPurchaseDialogProps) {
  const { t } = useTranslation()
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
  const preselectedContact = useQuery({
    queryKey: ['contact', preselectedSupplierId],
    queryFn: () => api.get<ContactRead>(`/contacts/${preselectedSupplierId}`),
    enabled: opened && preselectedSupplierId != null,
  })
  // KAN-820: preselected once per opening, so «Ändern» is not undone by it.
  const preselectedData = preselectedContact.data ?? null
  const [preselectedFor, setPreselectedFor] = useState<string | null>(null)
  useEffect(() => {
    if (!opened) {
      setPreselectedFor(null)
      return
    }
    if (preselectedData == null || preselectedFor === preselectedData.id) return
    setPreselectedFor(preselectedData.id)
    if (supplier == null) {
      setSupplier(preselectedData)
      setSupplierIsVatRegistered(supplierVatPrefill(preselectedData) ?? false)
    }
  }, [opened, preselectedData, preselectedFor, supplier])
  const vatPrefill = supplier ? supplierVatPrefill(supplier) : null
  const lacksSupplierRole = supplier != null && needsSupplierRole(supplier)
  // KAN-1262: a private seller is named «(privat)», never offered as a supplier.
  const sellerName = (contact: ContactRead) =>
    contact.contactType === 'individual'
      ? t('stockDetail.purchase.supplier.privateLabel', { name: supplierLabel(contact) })
      : supplierLabel(contact)

  const pickSupplier = (contact: ContactRead) => {
    setSupplier(contact)
    // An unknown status starts unticked, never with the previous contact's value.
    setSupplierIsVatRegistered(supplierVatPrefill(contact) ?? false)
  }
  const [purchasePrice, setPurchasePrice] = useState<number | ''>('')
  const [purchaseDate, setPurchaseDate] = useState(() => todayLocalIsoDate())
  const [purchaseInvoiceRef, setPurchaseInvoiceRef] = useState('')
  const [additionalCosts, setAdditionalCosts] = useState<number | ''>('')
  const [vin, setVin] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [vinDiffers, setVinDiffers] = useState(false)

  const configurationQuery = useQuery({
    queryKey: ['configuration', configurationId],
    queryFn: () => api.get<ConfigurationRead>(`/configurations/${configurationId}`),
    enabled: requiresVin && configurationId != null,
  })
  const configuration = configurationQuery.data ?? null
  const configurationVin = configuration?.vin ?? null

  const knownVin = configurationVin ?? (requiresVin ? tradeInVin : null)

  useEffect(() => {
    if (knownVin) setVin(knownVin)
  }, [knownVin])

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

  // KAN-847: the submit is never held back; it says what is missing and sends nothing.
  const missing = useMissingFields({
    vin: !requiresVin
      ? undefined
      : !vin.trim()
        ? t('stockDetail.purchase.missing.vin')
        : vinToSend == null
          ? t('stockDetail.purchase.invalid.vin')
          : undefined,
    supplier: supplier == null ? t('stockDetail.purchase.missing.supplier') : undefined,
    purchasePrice:
      purchasePrice === ''
        ? t('stockDetail.purchase.missing.purchasePrice')
        : purchasePrice <= 0
          ? t('stockDetail.purchase.invalid.purchasePrice')
          : undefined,
    additionalCosts:
      additionalCosts !== '' && additionalCosts < 0 ? t('stockDetail.purchase.invalid.additionalCosts') : undefined,
  })
  const resetMissing = missing.reset

  useEffect(() => {
    if (opened) {
      setError(null)
      setVinDiffers(false)
      resetMissing()
    }
  }, [opened, resetMissing])

  const submit = async () => {
    if (!missing.guard()) return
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
      await onSubmit({
        supplierContactId: contact.id,
        supplierIsVatRegistered,
        // A decimal string, never a JSON number: a number passes through a float (KAN-827).
        purchasePrice: String(purchasePrice),
        purchaseDate,
        purchaseInvoiceRef: purchaseInvoiceRef || undefined,
        ...(requiresVin && vinToSend ? { vin: vinToSend } : {}),
        ...(additionalCosts !== '' && additionalCosts > 0 ? { additionalCosts: String(additionalCosts) } : {}),
      })
      onClose()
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

  return (
    <>
      <FormDialog
        opened={opened}
        onClose={onClose}
        title={t('stockDetail.purchase.dialogTitle')}
        onSubmit={submit}
        submitLabel={t('stockDetail.purchase.submit')}
        cancelLabel={t('common.cancel')}
        submitting={submitting}
      >
        <Stack gap="md">
          {requiresVin && (
            <TextInput
              {...hint(t('stockDetail.purchase.fields.vin'), t('stockDetail.purchase.fields.vinHint'))}
              value={vin}
              onChange={(e) => setVin(e.currentTarget.value)}
              error={missing.error('vin')}
              required
            />
          )}
          <Stack gap={4}>
            <Text size="sm" fw={500}>
              {t('stockDetail.purchase.fields.supplierName')}
            </Text>
            {supplier ? (
              <Group gap="xs">
                <Text size="sm" data-testid="purchase-supplier">
                  {sellerName(supplier)} · {supplier.contactNumber}
                </Text>
                <Button variant="subtle" size="xs" onClick={() => setSupplier(null)}>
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
              onChange={(e) => setSupplierIsVatRegistered(e.currentTarget.checked)}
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
            label={t(
              supplierIsVatRegistered ? 'stockDetail.purchase.fields.purchasePriceFromVatSupplier' : 'stockDetail.purchase.fields.purchasePriceFromOtherSeller',
            )}
            value={purchasePrice}
            onChange={(v) => setPurchasePrice(asAmount(v))}
            error={missing.error('purchasePrice')}
            required
          />
          <ChfInput
            {...hint(t('stockDetail.purchase.fields.additionalCosts'), t('stockDetail.purchase.fields.additionalCostsHint'))}
            value={additionalCosts}
            onChange={(v) => setAdditionalCosts(asAmount(v))}
            error={missing.error('additionalCosts')}
          />
          <TextInput
            type="date"
            label={t('stockDetail.purchase.fields.purchaseDate')}
            value={purchaseDate}
            onChange={(e) => setPurchaseDate(e.currentTarget.value)}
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
      </FormDialog>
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
    </>
  )
}
