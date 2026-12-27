import { useEffect, useRef, useState } from 'react'
import { Alert, Box, Button, Group, Modal, NumberInput, Stack, Text, TextInput, Textarea, UnstyledButton } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { ChfInput, focusRefusedEntry, FormDialog, Picker, type PickerRow } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import { figureOf, type NumberEntry } from '../../../shared/numberEntry'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { ContactCreateDialog } from '../../contact'
import { BrandField, ConfigurationSummaryCard } from '../../vehicle'
import { ProviderQuoteCard } from './ProviderQuoteCard'
import { ValuationSourceMarker } from './ValuationSourceMarker'
import type {
  CapabilityCheckRead,
  ConfigurationRead,
  ContactPage,
  ContactRead,
  ProviderQuoteRead,
  ProviderQuoteRequest,
  ValuationCreate,
  ValuationRead,
} from '../../../api/types'
import { formatCurrencyChf, formatKilometres } from '../../../shared/format'
import { PROVIDER_QUOTE_MAX_MILEAGE_KM } from '../providerQuoteMileage'
import { valueAfterDeductions } from '../valueAfterDeductions'
import { DEFAULT_VALIDITY_DAYS, MAX_VALIDITY_DAYS, MIN_VALIDITY_DAYS } from '../valuationValidity'
import { vinRefusalKey } from '../../../shared/vin'
import { useFieldHint } from '../../../shared/useFieldHint'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { MileageField } from '../../../shared/MileageField'
import { useMileageCheck } from '../../../shared/useMileageCheck'
import { useLastKnownMileage } from '../../../shared/useLastKnownMileage'
import { useMissingFields } from '../../../shared/useMissingFields'
import { formatPlate } from '../../../shared/plate'
import { DateField } from '../../../shared/DateField'

export interface ValuationCreateDialogProps {
  opened: boolean
  onClose: () => void
  onCreated: (valuation: ValuationRead) => void
  /** "Neu bewerten" prefill — the row this new valuation supersedes. Its
   * vehicle/contact facts are copied across; its own value figures are
   * NOT (a revaluation is a fresh opinion, not a duplicate). */
  supersedes?: ValuationRead | null
  /** C-F (KAN-10, FR-C-14) — the `record`-mode configuration the car was
   * just captured in. Its facts prefill the vehicle section and it travels
   * as `configurationId`: the backend then creates **no** vehicle-mdm record
   * (ADR-070, amending FR-V-17). */
  configuration?: ConfigurationRead | null
  /** KAN-468 (Anto's option A) — «Request valuation» on a vehicle: its VIN,
   * first registration and its catalogue variant's make, model and trim
   * prefill the vehicle section when the car was not captured in the
   * configurator (the captured configuration wins). */
  vehicle?: ValuationVehiclePrefill | null
}

export interface ValuationVehiclePrefill {
  /** KAN-950: the car's vehicle record, when it has one — its readings are the mileage's last known value. */
  vehicleId?: string | null
  vin: string
  firstRegistrationDate: string | null
  make: string | null
  model: string | null
  trim: string | null
}

const DEDUCTIONS_EMPTY: { label: string; amount: string }[] = []

// KAN-552 — the quote's refusals in this dialog's own words: `not_entitled` sent nothing (the
// licence row is not granted), `provider_refused` is the provider's own 403 (KAN-933); anything
// else through apiRefusalText.
const QUOTE_REFUSALS: Record<string, string> = {
  not_entitled: 'valuationCreate.quote.notInContract',
  provider_refused: 'valuationCreate.quote.refused',
  no_provider_connection: 'valuationCreate.quote.noConnection',
  provider_unavailable: 'valuationCreate.quote.unavailable',
  no_catalogue_variant: 'valuationCreate.quote.noCatalogueVariant',
}

// KAN-1557 — the contact refusals «Kontakt zuordnen» says (do-not-contact, merged), which the
// create now gives too: said at the contact, in the same words (apiRefusalText).
const CONTACT_REFUSALS = new Set(['contact_do_not_contact', 'contact_merged'])

function isContactRefusal(err: unknown): boolean {
  return err instanceof ApiError && CONTACT_REFUSALS.has(String(err.details?.reason ?? ''))
}

/**
 * WP-8 PR-9 — the standalone application's own create dialog. Deductions
 * are a plain local array here, not RepeatableRowGroup: that component's
 * own shape (type/value/label/isPrimary/consent, each row independently
 * persisted via its own PATCH) is built for ADR-067 contact channels
 * specifically — a deduction is a create-time-only {label, amount} pair
 * with no type, no consent, and no row of its own until the whole
 * valuation is submitted. Forcing it through RepeatableRowGroup would fit
 * neither its UI nor its async per-row persistence model; a small local
 * editor is the honest choice here, not a shortcut around a real gap.
 */
export function ValuationCreateDialog({
  opened,
  onClose,
  onCreated,
  supersedes,
  configuration = null,
  vehicle = null,
}: ValuationCreateDialogProps) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  // KAN-266: one key per submission — a retry after a failure gets the
  // first answer back; another valuation, or another opening, gets a new key.
  // A success does not renew it: both hosts close the dialog once they have
  // used the valuation, and it stays open only while the offer's trade-in
  // attach is still running or after it failed. "Erstellen" again then
  // replays the valuation already created instead of creating a second one.
  const idempotency = useIdempotencyKey()
  // One key per quote request: a retry after a lost answer replays the
  // stored quote instead of asking the provider again.
  const quoteKey = useIdempotencyKey()
  useEffect(() => {
    if (opened) {
      idempotency.renew()
      quoteKey.renew()
    }
  }, [opened, idempotency, quoteKey])

  const c = configuration
  // KAN-449 (Anto, 2026-10-25): a configuration that names a car (by VIN or
  // linked record) gives the valuation its VIN — shown read-only, never sent
  // beside it. One with no VIN links no car, so the VIN stays free to type.
  const vinFromConfiguration = Boolean(c && (c.vin || c.vehicleId))
  const [vin, setVin] = useState(c?.vin ?? vehicle?.vin ?? supersedes?.vehicleVin ?? '')
  const [make, setMake] = useState(c?.brandDisplayName ?? vehicle?.make ?? supersedes?.vehicleMake ?? '')
  // KAN-948: ⌘↵ submits from inside «Marke»; the field spells the name in that same key press, before
  // the submit it reaches has seen the new state.
  const makeNow = useRef(make)
  const changeMake = (name: string) => {
    makeNow.current = name
    setMake(name)
  }
  const [model, setModel] = useState(c?.modelGroupName ?? vehicle?.model ?? supersedes?.vehicleModel ?? '')
  // KAN-919 (Anto, 2026-12-03): «Ausstattung» is the trim only — the version stays in the summary card.
  const [trim, setTrim] = useState(c?.spec.trimName ?? vehicle?.trim ?? supersedes?.vehicleTrim ?? '')
  // KAN-1111: a Swiss plate in the register's one spelling («ZH 348117»), whatever spelling the replaced
  // valuation or the configuration kept; the server stores it so too.
  const [plate, setPlate] = useState(() => {
    const prefilled = c?.licencePlate ?? supersedes?.vehiclePlate ?? ''
    return prefilled ? formatPlate(prefilled) : ''
  })
  // KAN-950 (Anto, 2026-12-03): typed into the shared mileage field — a «-» or a decimal refused
  // there; below the valued car's last valuation («Neu bewerten») sent only once confirmed.
  const [mileageText, setMileageText] = useState(String(c?.mileageKm ?? supersedes?.mileage ?? ''))
  // KAN-950: the car's record readings when it has one (the prefill's, the configuration's or the
  // replaced valuation's record), and the replaced valuation's mileage — the higher of them.
  const lastKnownMileage = useLastKnownMileage(
    vehicle?.vehicleId ?? c?.vehicleId ?? supersedes?.vehicleId ?? null,
    supersedes?.mileage ?? null,
  )
  const mileageCheck = useMileageCheck(mileageText, setMileageText, lastKnownMileage)
  const mileage = mileageCheck.km
  // KAN-353: a car first registered before 1981 may carry a chassis number in
  // the VIN field; the API accepts it only with that first registration.
  const [firstRegistration, setFirstRegistration] = useState(
    c?.firstRegistrationDate ?? vehicle?.firstRegistrationDate ?? supersedes?.vehicleFirstRegistration ?? '',
  )

  const [contactId, setContactId] = useState<string | null>(supersedes?.contactId ?? null)
  const [contactLabel, setContactLabel] = useState<string | null>(supersedes?.contactLabel ?? null)
  const [contactPickerOpen, setContactPickerOpen] = useState(false)
  const [contactCreateOpen, setContactCreateOpen] = useState(false)
  const [contactQuery, setContactQuery] = useState('')
  const [debouncedContactQuery] = useDebouncedValue(contactQuery, 250)
  const contactSearch = useQuery({
    queryKey: ['contact-search', debouncedContactQuery],
    queryFn: () => api.get<ContactPage>(`/contacts?q=${encodeURIComponent(debouncedContactQuery)}&limit=10`),
    enabled: contactPickerOpen && debouncedContactQuery.length > 0,
  })

  const [providerValueEntry, setProviderValue] = useState<NumberEntry>('')
  const providerValue = figureOf(providerValueEntry)
  // KAN-552 — the identAPI's answer, fetched only on the advisor's click
  // (never on open) and stored server-side; the valuation references it.
  const [quote, setQuote] = useState<ProviderQuoteRead | null>(null)
  const [quoting, setQuoting] = useState(false)
  const [quoteError, setQuoteError] = useState<string | null>(null)
  const [finalOfferEntry, setFinalOffer] = useState<NumberEntry>('')
  const finalOffer = figureOf(finalOfferEntry)
  const [validityEntry, setValidForDays] = useState<NumberEntry>(DEFAULT_VALIDITY_DAYS) // Q-11, confirmed live default
  const validForDays = figureOf(validityEntry)
  const [note, setNote] = useState('')
  const [deductions, setDeductions] = useState(DEDUCTIONS_EMPTY)
  const [newDeductionLabel, setNewDeductionLabel] = useState('')
  const [newDeductionEntry, setNewDeductionAmount] = useState<NumberEntry>('')
  const newDeductionAmount = figureOf(newDeductionEntry)

  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-1557: the server refuses a do-not-contact or merged contact as «Kontakt zuordnen» does; said at the contact.
  const [contactError, setContactError] = useState<string | null>(null)
  // KAN-351 — a VIN the API refuses (422 on `vin`) is said at the VIN input,
  // in the user's language, not as the API's English message.
  const [vinError, setVinError] = useState<string | null>(null)
  // KAN-574 (Anto, 2026-11-07, option A): a valuation names its car — VIN (or a pre-1981 chassis
  // number), make and model are required. KAN-847: the submit is never held back for them; it
  // says what is missing and sends nothing.
  const missing = useMissingFields({
    // A configuration that links a car gives the VIN read-only: one without a stored VIN is
    // corrected there first (this shape has no writer today).
    vin: vin.trim()
      ? undefined
      : t(vinFromConfiguration ? 'valuationCreate.missing.vinFromConfiguration' : 'valuationCreate.missing.vin'),
    make: make.trim() ? undefined : t('valuationCreate.missing.make'),
    model: model.trim() ? undefined : t('valuationCreate.missing.model'),
    finalOffer: finalOffer === '' ? t('valuationCreate.missing.finalOffer') : undefined,
    // KAN-1652: the server's own bounds; with 0 days the valuation had expired before it was made.
    validForDays:
      validForDays !== '' && Number.isInteger(validForDays) && validForDays >= MIN_VALIDITY_DAYS && validForDays <= MAX_VALIDITY_DAYS
        ? undefined
        : t('valuationCreate.missing.validForDays', { min: MIN_VALIDITY_DAYS, max: MAX_VALIDITY_DAYS }),
  })
  const resetMissing = missing.reset
  // KAN-847: the quote and a deduction are their own small forms inside the dialog, each said
  // on its own button — a missing figure there never blocks the valuation, nor the other way round.
  const quoteMissing = useMissingFields({
    firstRegistration: firstRegistration === '' ? t('valuationCreate.quote.missing.firstRegistration') : undefined,
    // KAN-1090: above the quote's own bound the provider is not asked — said here, at the field;
    // the valuation itself still takes the mileage.
    mileage: mileageCheck.empty
      ? t('valuationCreate.quote.missing.mileage')
      : mileage !== null && mileage > PROVIDER_QUOTE_MAX_MILEAGE_KM
        ? t('valuationCreate.quote.mileageAboveLimit', { limit: formatKilometres(PROVIDER_QUOTE_MAX_MILEAGE_KM) })
        : undefined,
  })
  const deductionMissing = useMissingFields({
    label: newDeductionLabel.trim() ? undefined : t('valuationCreate.deductionMissing.label'),
    amount: newDeductionAmount === '' ? t('valuationCreate.deductionMissing.amount') : undefined,
  })
  const resetQuoteMissing = quoteMissing.reset
  const resetDeductionMissing = deductionMissing.reset
  const resetMileageCheck = mileageCheck.reset
  useEffect(() => {
    if (!opened) return
    resetMissing()
    resetQuoteMissing()
    resetDeductionMissing()
    resetMileageCheck()
  }, [opened, resetMissing, resetQuoteMissing, resetDeductionMissing, resetMileageCheck])

  // WP-6 PR-5 — a tenant with no auto-i-dat Bewertung capability (no
  // contract at all, or a declared restriction) still gets a fully usable
  // dialog: `source` already defaults to "manual" regardless, this banner
  // just explains why the provider option won't return a value.
  const bewertungCapability = useQuery({
    queryKey: ['capability-check', 'valuation'],
    queryFn: () => api.get<CapabilityCheckRead>('/integrations/capabilities/valuation'),
  })
  const bewertungUnavailable = bewertungCapability.data?.granted === false
  // The button needs the option granted (read strictly: a connection never
  // tested is not granted) and a car the provider knows by its FzKey.
  const canQuote = Boolean(c?.catalogueVariantId) && bewertungCapability.data?.granted === true
  const quoteInputsReady = firstRegistration !== '' && mileage !== null
  // A quote values what the dialog showed when it was fetched; changed
  // figures need a new one (the API refuses the old one: provider_quote_stale).
  const quoteStale = quote != null && (quote.mileage !== mileage || quote.firstRegistration !== firstRegistration)
  const activeQuote = quote != null && !quoteStale ? quote : null
  // A stale quote's figure is not the advisor's: once the quote stops
  // applying, its trade-in price leaves the field rather than being sent as
  // a manual figure with no quote beside it.
  useEffect(() => {
    if (quoteStale && quote && providerValue !== '' && Number(providerValue) === Number(quote.exchangePrice)) {
      setProviderValue('')
    }
  }, [quoteStale, quote, providerValue])
  const derivedSource =
    activeQuote && (providerValue === '' || Number(providerValue) === Number(activeQuote.exchangePrice)) ? 'auto_i_dat' : 'manual'

  const vehicleRef = useRef<HTMLDivElement>(null)
  const fetchQuote = async () => {
    // A refused mileage or date is said at the field and asks the provider nothing.
    if (focusRefusedEntry(vehicleRef.current) || !quoteMissing.guard() || !c || !quoteInputsReady || mileage === null) return
    setQuoting(true)
    setQuoteError(null)
    try {
      const body: ProviderQuoteRequest = {
        configurationId: c.id,
        // Both filled: `quoteInputsReady` above narrows them.
        firstRegistration,
        mileage,
      }
      const fetched = await api.post<ProviderQuoteRead>('/valuations/provider-quotes', body, quoteKey.headers(body))
      quoteKey.renew()
      setQuote(fetched)
      // A reader of Bewertungen, Bestand and Verkauf «ohne Preise» gets the quote without its figures (KAN-872 PR-3).
      if (fetched.exchangePrice != null) setProviderValue(Number(fetched.exchangePrice))
    } catch (err) {
      const reason = err instanceof ApiError ? (err.details?.reason as string | undefined) : undefined
      setQuoteError(reason && QUOTE_REFUSALS[reason] ? t(QUOTE_REFUSALS[reason]) : apiRefusalText(t, err, 'valuationCreate.quote.failed'))
    } finally {
      setQuoting(false)
    }
  }

  const addDeduction = () => {
    if (!deductionMissing.guard() || !newDeductionLabel.trim() || newDeductionAmount === '') return
    setDeductions((prev) => [...prev, { label: newDeductionLabel, amount: String(newDeductionAmount) }])
    setNewDeductionLabel('')
    setNewDeductionAmount('')
    deductionMissing.reset()
  }
  // KAN-948: shown, never copied into the offer — the seller types that.
  const afterDeductions = valueAfterDeductions(providerValue, deductions)
  const removeDeduction = (index: number) => setDeductions((prev) => prev.filter((_, i) => i !== index))

  const submit = async () => {
    const complete = missing.guard()
    const mileageTaken = mileageCheck.guard()
    if (!complete || !mileageTaken || finalOffer === '' || validForDays === '') return
    setSubmitting(true)
    setError(null)
    setVinError(null)
    setContactError(null)
    try {
      const body: ValuationCreate = {
        vin: vinFromConfiguration ? null : vin || null,
        vehicleMake: makeNow.current || null,
        vehicleModel: model || null,
        vehicleTrim: trim || null,
        vehiclePlate: plate || null,
        mileage,
        contactId,
        // KAN-552: the server derives the source from the quote.
        providerQuoteId: activeQuote?.id ?? null,
        providerValue: providerValue === '' ? null : String(providerValue),
        finalOffer: String(finalOffer),
        deductions,
        note: note || null,
        validForDays,
        supersedesValuationId: supersedes?.id ?? null,
        configurationId: configuration?.id ?? null,
        vehicleFirstRegistration: firstRegistration || null,
      }
      const created = await api.post<ValuationRead>('/valuations', body, idempotency.headers(body))
      onCreated(created)
    } catch (err) {
      const vinRefusal = vinRefusalKey(err)
      if (vinRefusal) setVinError(t(vinRefusal))
      else if (isContactRefusal(err)) setContactError(apiRefusalText(t, err, 'valuationCreate.error'))
      else setError(apiRefusalText(t, err, 'valuationCreate.error'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <>
      <FormDialog
        opened={opened}
        onClose={onClose}
        title={supersedes ? t('valuationCreate.revalueTitle', { number: supersedes.valuationNumber }) : t('valuationCreate.title')}
        onSubmit={submit}
        submitLabel={t('valuationCreate.submit')}
        cancelLabel={t('common.cancel')}
        submitting={submitting}
        // Three fields to a row, each showing its whole value and label.
        size="lg"
      >
        <Stack gap="md">
          {/* Confirmed live, verbatim. */}
          <Text size="sm" c="dimmed">{t('valuationCreate.banner')}</Text>
          {bewertungUnavailable && <Alert color="yellow">{t('valuationCreate.noProviderCapability')}</Alert>}
          {error && <Alert color="red">{error}</Alert>}

          <Stack gap="xs" ref={vehicleRef}>
            <Text size="sm" fw={600}>{t('valuationCreate.vehicleSection')}</Text>
            {configuration && <ConfigurationSummaryCard configuration={configuration} />}
            {/* A VIN is the widest value, «Première mise en circulation» the widest label. */}
            <Box style={{ display: 'grid', gridTemplateColumns: '1.6fr 1.5fr 1fr', gap: 'var(--mantine-spacing-md)' }}>
              <TextInput
                {...(vinFromConfiguration
                  ? hint(t('valuationCreate.vin'), t('valuationCreate.vinFromConfigurationHint'))
                  : { label: t('valuationCreate.vin') })}
                value={vin}
                required
                readOnly={vinFromConfiguration}
                onChange={(e) => {
                  setVin(e.currentTarget.value.toUpperCase())
                  setVinError(null)
                }}
                error={vinError ?? missing.error('vin')}
              />
              <DateField
                label={t('valuationCreate.firstRegistration')}
                value={firstRegistration}
                onChange={(day) => {
                  setFirstRegistration(day)
                  setVinError(null)
                }}
                error={quoteMissing.error('firstRegistration')}
              />
              <MileageField label={t('valuationCreate.mileage')} {...mileageCheck.field} error={quoteMissing.error('mileage')} />
            </Box>
            <Group grow align="flex-start">
              <BrandField
                label={t('valuationCreate.make')}
                required
                value={make}
                onChange={changeMake}
                given={c?.brandDisplayName}
                error={missing.error('make')}
              />
              <TextInput label={t('valuationCreate.model')} required value={model} onChange={(e) => setModel(e.currentTarget.value)} error={missing.error('model')} />
              <TextInput label={t('valuationCreate.trim')} value={trim} onChange={(e) => setTrim(e.currentTarget.value)} />
            </Group>
            <TextInput label={t('valuationCreate.plate')} value={plate} onChange={(e) => setPlate(e.currentTarget.value)} />
          </Stack>

          <Stack gap="xs">
            <Text size="sm" fw={600}>{t('valuationCreate.contactSection')}</Text>
            {contactId ? (
              <Group justify="space-between">
                <Text size="sm">{contactLabel}</Text>
                <Button variant="subtle" size="xs" onClick={() => { setContactId(null); setContactLabel(null); setContactError(null) }}>
                  {t('common.remove')}
                </Button>
              </Group>
            ) : (
              <Group gap="xs">
                <Button variant="default" size="xs" onClick={() => setContactPickerOpen(true)}>
                  {t('valuationCreate.searchContact')}
                </Button>
                <Button variant="subtle" size="xs" onClick={() => setContactCreateOpen(true)}>
                  {t('valuationCreate.createContact')}
                </Button>
              </Group>
            )}
            {contactError && (
              <Text size="xs" c="red" role="alert" data-testid="valuation-create-contact-error">
                {contactError}
              </Text>
            )}
          </Stack>

          {canQuote && (
            <Stack gap="xs" data-testid="provider-quote-section">
              <Group justify="space-between">
                <Text size="sm" fw={600}>{t('valuationQuote.title')}</Text>
                <Button
                  size="xs"
                  variant={quote ? 'default' : 'filled'}
                  loading={quoting}
                  onClick={() => void fetchQuote()}
                >
                  {quote ? t('valuationCreate.quote.refetch') : t('valuationCreate.quote.fetch')}
                </Button>
              </Group>
              {!quoteInputsReady && <Text size="xs" c="dimmed">{t('valuationCreate.quote.needsInputs')}</Text>}
              {quoteError && <Alert color="yellow">{quoteError}</Alert>}
              {quoteStale && <Alert color="yellow">{t('valuationCreate.quote.stale')}</Alert>}
              {activeQuote && <ProviderQuoteCard quote={activeQuote} />}
            </Stack>
          )}

          <Group grow align="flex-end">
            <Stack gap={4}>
              <Text size="sm" fw={500}>{t('valuationCreate.source')}</Text>
              <ValuationSourceMarker source={derivedSource} />
            </Stack>
            <ChfInput
              label={t('valuationCreate.providerValue')}
              value={providerValueEntry}
              onChange={setProviderValue}
            />
            <NumberInput
              label={t('valuationCreate.validForDays')}
              value={validityEntry}
              allowNegative={false}
              // The two bounds are the arrows'; a figure typed outside them stays and is refused.
              min={MIN_VALIDITY_DAYS}
              max={MAX_VALIDITY_DAYS}
              clampBehavior="none"
              onChange={setValidForDays}
              // Left empty, or with a lone «.», it is the default again.
              onBlur={() => validForDays === '' && setValidForDays(DEFAULT_VALIDITY_DAYS)}
              error={missing.error('validForDays')}
            />
          </Group>

          <Stack gap="xs">
            <Text size="sm" fw={600}>{t('valuationCreate.deductionsSection')}</Text>
            {deductions.map((d, i) => (
              <Group key={i} justify="space-between">
                <Text size="sm">{d.label}</Text>
                <Group gap="xs">
                  <Text size="sm">− {formatCurrencyChf(Number(d.amount))}</Text>
                  <UnstyledButton onClick={() => removeDeduction(i)} aria-label={t('common.remove')}>
                    <Trash2 size={14} />
                  </UnstyledButton>
                </Group>
              </Group>
            ))}
            <Group gap="xs" align="flex-end">
              <TextInput
                size="xs"
                label={t('valuationCreate.deductionLabel')}
                value={newDeductionLabel}
                onChange={(e) => setNewDeductionLabel(e.currentTarget.value)}
                error={deductionMissing.error('label')}
                style={{ flex: 1 }}
              />
              <ChfInput
                size="xs"
                label={t('valuationCreate.deductionAmount')}
                value={newDeductionEntry}
                onChange={setNewDeductionAmount}
                error={deductionMissing.error('amount')}
                style={{ width: 120 }}
              />
              <Button size="xs" onClick={addDeduction}>
                {t('valuationCreate.addDeduction')}
              </Button>
            </Group>
          </Stack>

          <Group justify="space-between" data-testid="valuation-after-deductions">
            <Text size="sm" fw={600}>{t('valuationCreate.afterDeductions')}</Text>
            <Text size="sm" fw={600}>{afterDeductions !== null ? formatCurrencyChf(afterDeductions) : '—'}</Text>
          </Group>

          <Stack gap={2}>
            <ChfInput label={t('valuationCreate.finalOffer')} value={finalOfferEntry} onChange={setFinalOffer} error={missing.error('finalOffer')} required />
            {/* The hint names the value after deductions: without that figure it is left out. */}
            {afterDeductions !== null && <Text size="xs" c="dimmed">{t('valuationCreate.finalOfferHint')}</Text>}
          </Stack>

          <Textarea label={t('valuationCreate.note')} value={note} onChange={(e) => setNote(e.currentTarget.value)} autosize minRows={2} />
        </Stack>
      </FormDialog>

      <Modal opened={contactPickerOpen} onClose={() => setContactPickerOpen(false)} title={t('valuationCreate.searchContact')}>
        <Picker
          rows={(contactSearch.data?.items ?? []).map(
            (c: ContactRead): PickerRow => ({
              id: c.id,
              identifier: c.contactNumber,
              label: c.companyName ?? [c.firstName, c.lastName].filter(Boolean).join(' '),
            })
          )}
          query={contactQuery}
          onQueryChange={setContactQuery}
          onSelect={(row) => {
            setContactId(row.id)
            setContactLabel(row.label)
            setContactPickerOpen(false)
            setContactError(null)
          }}
          loading={contactSearch.isFetching}
          placeholder={t('valuationCreate.searchContact')}
          emptyLabel={t('common.noMatches')}
          promptLabel={t('common.typeToSearch')}
        />
      </Modal>

      <ContactCreateDialog
        opened={contactCreateOpen}
        onClose={() => setContactCreateOpen(false)}
        onCreated={(contact) => {
          setContactId(contact.id)
          setContactError(null)
          setContactLabel(contact.companyName ?? [contact.firstName, contact.lastName].filter(Boolean).join(' '))
          setContactCreateOpen(false)
        }}
      />
    </>
  )
}
