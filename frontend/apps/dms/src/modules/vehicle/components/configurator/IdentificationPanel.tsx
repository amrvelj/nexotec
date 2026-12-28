import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Alert, Button, Group, Select, Stack, Table, Text, TextInput } from '@mantine/core'
import { AlertTriangle, Info, ScanSearch } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'
import { ChfInput, focusRefusedEntry, Picker, type PickerRow } from '@nexotec/ui-kit'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { api, ApiError } from '../../../../api/client'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatCurrencyChf, formatDateOnly, formatStammnummer } from '../../../../shared/format'
import { vehicleLabel } from '../../vehicleLabels'
import { isMalformedVin, normalisedVin } from '../../../../shared/vin'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import type { ConfiguratorMode } from '../../configurationOptions'
import { PLATE_LOOKUPS_KEY, PlateLookupList } from './PlateLookupList'
import type {
  BestMatchProposalRead,
  CatalogueVariantRead,
  ConfigurationMatchMethod,
  ConfigurationRead,
  IdentificationRead,
  NewPriceSource,
  ObservedIdentityRead,
  PlateRecordRead,
  VariantCandidateRead,
} from '../../../../api/types'

/** What the overlay starts phase 2 from: a catalogue variant (or none, for a
 * manual configuration), plus what the input established about the car. */
export interface IdentifiedStart {
  variant: CatalogueVariantRead
  observed: ObservedIdentityRead
  matchMethod: ConfigurationMatchMethod
  /** Set only when the advisor confirmed a FahrzeugeMatch proposal. */
  confirmedBestMatchCode?: number
}

export interface IdentificationPanelProps {
  /** The modes this host allows — a reused configuration in another mode is
   * refused here, the same matrix the host's API enforces. */
  allowedModes: ConfiguratorMode[]
  onStart: (start: IdentifiedStart) => void
  onReuse: (configuration: ConfigurationRead) => void
  /** Carries the typed value into a manual configuration when nothing matched. */
  onQueryChange?: (query: string) => void
  /** KAN-468 — the input starts from what the host already knows (a
   * vehicle's VIN); the advisor still starts the identification. */
  initialQuery?: string
  /** KAN-1263: a host with its own words for the one input (the stock take-in's Occasion search).
   * Default: `configurator.find.idLabel` / `idHint`, no placeholder. */
  labels?: { label: string; hint: string; placeholder?: string }
  /** KAN-1263 (Anto, 23.12.2026, answer 8): a whole VIN (17 characters) or Stammnummer (9 digits)
   * is looked up by itself once it stands in the field — one request per value, after a pause in
   * typing. A Kontrollschild never is: nobody can tell a whole plate from the start of one, and
   * each look-up may be billed, so it is asked only on Enter or «Identifizieren». */
  autoIdentifyWhole?: boolean
  /** KAN-1263: what the host shows between the input and the identification's answer (the
   * take-in's hits from our own data). `identify` puts a value into the field and looks it up;
   * `answered` says an identification is shown or on its way. */
  underInput?: (panel: IdentificationPanelState) => ReactNode
  /** KAN-1263 (review): the host's word on the text in the field, asked before anything is looked
   * up — by the pause, Enter, «Identifizieren» or `identify` alike. `wait`: the host is still asking
   * its own data about this text, the look-up follows its answer. `refuse`: the host shows itself
   * why this text is not taken (the stock take-in: a car the Betrieb already holds) — nothing is
   * looked up and no identification is shown, so nothing can be started from one. `go`: look it
   * up. Absent: every text is looked up at once, as before. */
  gate?: IdentificationGate
}

export type IdentificationGate = 'wait' | 'refuse' | 'go'

export interface IdentificationPanelState {
  query: string
  identify: (value: string) => void
  answered: boolean
}

/** A pause in typing before a whole identifier is looked up by itself. */
const AUTO_IDENTIFY_PAUSE_MS = 300

/** The whole identifier `input` is — a VIN or a Stammnummer (`451.287.903` or its nine digits) in
 * one spelling — or null: part of one, a Kontrollschild, a Typenschein, free text. */
function wholeVinOrStammnummer(input: string): string | null {
  const vin = normalisedVin(input)
  if (vin !== null) return vin
  const digits = input.replace(/[\s.]/g, '')
  return /^\d{9}$/.test(digits) ? digits : null
}

/**
 * FR-C-02 — one input, the waterfall behind it. The advisor types one thing;
 * the backend decides what it is. Since KAN-547 every rung is live on the
 * identAPI (the VIN behind the `vin` licence option, KAN-549): the button's loading state covers the round trip, and
 * the provider's «nicht freigeschaltet» / «nicht erreichbar» come back as notes
 * (`configurator.identify.notes.*`), rendered as hints, never as errors. Every ambiguous answer is the FR-V-06
 * picker (the Vehicles list's own `Picker`-in-an-alert, Wechselschild vs.
 * conflict titled the same way), and **nothing is ever selected for the
 * advisor** — even a single candidate is a row they pick. A best match is a
 * proposal they confirm, never applied.
 */
export function IdentificationPanel({
  allowedModes,
  onStart,
  onReuse,
  onQueryChange,
  initialQuery = '',
  labels,
  autoIdentifyWhole = false,
  underInput,
  gate,
}: IdentificationPanelProps) {
  const { t, i18n } = useTranslation()
  const hint = useFieldHint()
  const queryClient = useQueryClient()
  const field = useRef<HTMLInputElement>(null)
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [query, setQuery] = useState(initialQuery)
  const [result, setResult] = useState<IdentificationRead | null>(null)
  // A plate record the advisor picked: its observed facts ride along when
  // the Typenschein it names is resolved next.
  const [carried, setCarried] = useState<Partial<ObservedIdentityRead> | null>(null)
  // How the car was identified before a picked record sent us to its
  // Typenschein — the plate or the Stammnummer, kept permanently.
  const [carriedMethod, setCarriedMethod] = useState<ConfigurationMatchMethod | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-868: «Identifizieren» with nothing entered says so beside the field and asks nothing.
  const missing = useMissingFields({ query: query.trim() ? undefined : t('configurator.find.idMissing') })

  // KAN-1263: the whole identifier last looked up, so it is asked once — not again by the pause
  // after an Enter, nor on a re-render.
  const lastWhole = useRef<string | null>(null)
  // KAN-1169 (review): only the newest lookup speaks — an earlier one that answers late changes nothing on screen.
  const newestLookup = useRef(0)

  const identify = async (
    q: string,
    carry: Partial<ObservedIdentityRead> | null = null,
    method: ConfigurationMatchMethod | null = null,
  ) => {
    lastWhole.current = wholeVinOrStammnummer(q) ?? lastWhole.current
    newestLookup.current += 1
    const mine = newestLookup.current
    setLoading(true)
    setError(null)
    try {
      const found = await api.get<IdentificationRead>(`/vehicle-identification?q=${encodeURIComponent(q)}`)
      // KAN-1169: a plate just asked about is the newest line of the Betrieb's lookups.
      if (found.kind === 'kontrollschild') void queryClient.invalidateQueries({ queryKey: PLATE_LOOKUPS_KEY })
      if (mine !== newestLookup.current) return
      setResult(found)
      setCarried(carry)
      setCarriedMethod(method)
    } catch (err) {
      if (mine !== newestLookup.current) return
      setResult(null)
      const unrecognised = err instanceof ApiError && err.details?.reason === 'unrecognised_identifier'
      setError(unrecognised ? t('configurator.identify.unrecognised') : t('configurator.identify.error'))
    } finally {
      if (mine === newestLookup.current) setLoading(false)
    }
  }

  const identifyNow = useRef(identify)
  identifyNow.current = identify
  // A gated host answers first: the text the user asked to look up (Enter, «Identifizieren», a
  // picked hit) waits here for the host's word on exactly that text; typing on drops it.
  const gated = gate !== undefined
  const [asked, setAsked] = useState<string | null>(null)
  const lookUp = (q: string) => {
    if (gated) setAsked(q)
    else void identify(q)
  }
  useEffect(() => {
    if (asked === null || gate === undefined || gate === 'wait') return
    setAsked(null)
    if (gate === 'go') void identifyNow.current(asked)
  }, [asked, gate])
  // What the host refuses is not shown as identified either: an earlier answer leaves the screen.
  const refused = gate === 'refuse'
  useEffect(() => {
    if (!refused) return
    setResult(null)
    setError(null)
  }, [refused])

  // Asked as typed, as Enter would: the server reads the spelling itself.
  const identifyTyped = useRef(() => {})
  identifyTyped.current = () => void identify(query.trim())
  const whole = autoIdentifyWhole ? wholeVinOrStammnummer(query) : null
  // Gated, the whole identifier waits for the host's «go» on this very text (the host's own pause
  // lies before it); ungated, for the pause in typing.
  const cleared = !gated || gate === 'go'
  useEffect(() => {
    if (whole === null || whole === lastWhole.current || !cleared) return
    const timer = setTimeout(
      () => {
        if (whole !== lastWhole.current) identifyTyped.current()
      },
      gated ? 0 : AUTO_IDENTIFY_PAUSE_MS,
    )
    return () => clearTimeout(timer)
  }, [whole, cleared, gated])

  const typeQuery = (value: string) => {
    setQuery(value)
    setAsked(null)
    onQueryChange?.(value)
  }

  /** A value picked instead of typed: it stands in the field and is looked up as if typed. */
  const typeAndLookUp = (value: string) => {
    typeQuery(value)
    lookUp(value.trim())
  }

  const observed: ObservedIdentityRead | null = result
    ? { ...result.observed, ...Object.fromEntries(Object.entries(carried ?? {}).filter(([, v]) => v != null)) }
    : null
  // A picked record keeps the plate (or Stammnummer) as the method — it is
  // how the car was identified, even though its Typenschein resolved the variant.
  const matchMethod: ConfigurationMatchMethod | null = result ? (carriedMethod ?? result.matchMethod) : null

  const startFromCandidate = async (variantId: string, confirmedBestMatchCode?: number) => {
    if (!observed || !matchMethod) return
    setError(null)
    try {
      const variant = await api.get<CatalogueVariantRead>(`/catalogue/variants/${variantId}`)
      onStart({ variant, observed, matchMethod, confirmedBestMatchCode })
    } catch {
      setError(t('configurator.identify.error'))
    }
  }

  const reuse = async (configurationId: string) => {
    setError(null)
    try {
      const configuration = await api.get<ConfigurationRead>(`/configurations/${configurationId}`)
      if (!allowedModes.includes(configuration.mode)) {
        setError(t('configurator.identify.reuseModeMismatch', { mode: t(`configurator.mode.${configuration.mode}`) }))
        return
      }
      onReuse(configuration)
    } catch {
      setError(t('configurator.identify.error'))
    }
  }

  const pickPlateRecord = (record: PlateRecordRead) => {
    const carry = {
      licencePlate: result?.observed.licencePlate ?? null,
      stammnummer: record.stammnummer,
      firstRegistrationDate: record.firstRegistrationDate,
      // KAN-919: the car's VIN, wherever the provider delivered it.
      vin: record.vin,
    }
    // KAN-592 / KAN-919: the provider named this car's variants — offer them
    // (one to confirm, several as the car's trims) without a billed lookup at
    // its Typenschein.
    if (record.variants.length > 0 && result) {
      newestLookup.current += 1 // a lookup still running is no longer what the advisor chose
      setLoading(false)
      setError(null)
      setResult({
        ...result,
        outcome: 'variants',
        observed: { ...result.observed, typeApprovalNumber: record.typeApprovalNumber },
        variants: record.variants,
        bestMatchAvailable: false,
        plateRecords: [],
      })
      setCarried(carry)
      setCarriedMethod(result.matchMethod)
      return
    }
    void identify(record.typeApprovalNumber, carry, result?.matchMethod ?? null)
  }

  const visibleNotes = result?.notes ?? []
  // KAN-919: several variants for one registered car are that car's trims —
  // «Ausstattung wählen» — never a Wechselschild; the car is named once above them.
  // A car picked from a Wechselschild is continued at its Typenschein, but it is
  // still that registered car (`carried`), so it reads the same way.
  const registered =
    result != null && (carried != null || (result.kind !== 'typenschein' && result.kind !== 'werkscode'))
  const trimChoice = registered && (result?.variants.length ?? 0) > 1
  const carLine = registered
    ? [
        observed?.stammnummer ? t('configurator.identify.car.stammnummer', { value: formatStammnummer(observed.stammnummer) }) : null,
        observed?.firstRegistrationDate
          ? t('configurator.identify.car.firstRegistration', { value: formatDateOnly(observed.firstRegistrationDate, locale) })
          : null,
      ]
        .filter(Boolean)
        .join(' · ')
    : ''

  return (
    <Stack gap="sm">
      <Group align="flex-end" gap="xs">
        <TextInput {...hint(labels?.label ?? t('configurator.find.idLabel'), labels?.hint ?? t('configurator.find.idHint'))}
          ref={field}
          placeholder={labels?.placeholder}
          // KAN-351 — a 17-character input that is no VIN by the API's rule
          // is not kept as the car's VIN (ConfiguratorOverlay, KAN-338); the
          // input names the VIN rule instead of the VIN vanishing in phase 2.
          error={missing.error('query') ?? (isMalformedVin(query) ? t('common.invalidVin') : undefined)}
          value={query}
          onChange={(e) => typeQuery(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && query.trim()) {
              e.preventDefault()
              lookUp(query.trim())
            }
          }}
          w={420}
          maxLength={64}
          // KAN-946: «Fahrzeug finden» opens here, not on the mode switch above
          // or the catalogue's search below (the kit's overlay honours it).
          data-autofocus
        />
        <Button
          variant="default"
          leftSection={<ScanSearch size={16} />}
          onClick={() => {
            if (missing.guard()) lookUp(query.trim())
          }}
          loading={loading || asked !== null}
        >
          {t('configurator.identify.submit')}
        </Button>
      </Group>

      {/* KAN-1169: the Betrieb's own plate lookups stand under the empty field and give way to
          whatever is typed or picked. The picked line leaves with them, so the focus goes to the
          field its plate now stands in. */}
      {query.trim() === '' && (
        <PlateLookupList
          onPick={(plate) => {
            field.current?.focus()
            typeAndLookUp(plate)
          }}
        />
      )}

      {underInput?.({
        query,
        identify: typeAndLookUp,
        answered: !refused && (loading || asked !== null || result !== null),
      })}

      {error && !refused && <Alert color="red">{error}</Alert>}

      {result && !refused && (
        <Stack gap="sm" data-testid="identification-result">
          <Text size="sm" c="dimmed">
            {t('configurator.identify.recognisedAs', { kind: t(`configurator.identify.kind.${result.kind}`) })}
          </Text>

          {visibleNotes.map((note) => (
            <Text key={note} size="sm" c="dimmed">
              {t(`configurator.identify.notes.${note}`)}
            </Text>
          ))}

          {result.existingVehicle && (
            <Alert color="blue" icon={<Info size={16} />} title={t('configurator.identify.existingVehicle.title', { number: result.existingVehicle.vehicleNumber })}>
              <Stack gap="xs">
                {result.existingVehicle.reusableConfigurationId && (
                  <Button
                    size="xs"
                    variant="light"
                    style={{ alignSelf: 'flex-start' }}
                    onClick={() => void reuse(result.existingVehicle!.reusableConfigurationId!)}
                  >
                    {t('configurator.identify.existingVehicle.reuse')}
                  </Button>
                )}
                {result.variants.length === 0 && (
                  <Text size="sm">{t('configurator.identify.existingVehicle.noVariant')}</Text>
                )}
              </Stack>
            </Alert>
          )}

          {result.outcome === 'plate_records' && (
            // A Wechselschild (or one plate on a car and a motorcycle) is
            // legitimate — informational, never styled as a warning (KAN-42
            // exit criterion 3). Only a genuine conflict is.
            <Alert
              icon={result.plateRecordsConflict ? <AlertTriangle size={16} /> : <Info size={16} />}
              color={result.plateRecordsConflict ? 'orange' : 'blue'}
              data-testid={result.plateRecordsConflict ? 'plate-records-conflict' : 'plate-records-interchangeable'}
              title={
                result.plateRecordsConflict
                  ? t('configurator.identify.plateRecords.conflict')
                  : result.kind === 'stammnummer'
                    ? t('configurator.identify.plateRecords.several')
                    : t('configurator.identify.plateRecords.wechselschild')
              }
            >
              <Picker
                rows={result.plateRecords.map(
                  (r, index): PickerRow => ({
                    id: String(index),
                    identifier: r.typeApprovalNumber,
                    label: vehicleLabel([r.brandName, r.modelDescription]),
                    sublabel: [
                      r.stammnummer ? formatStammnummer(r.stammnummer) : null,
                      r.firstRegistrationDate ? formatDateOnly(r.firstRegistrationDate, locale) : null,
                    ]
                      .filter(Boolean)
                      .join(' · '),
                  }),
                )}
                query=""
                onQueryChange={() => {}}
                onSelect={(row) => pickPlateRecord(result.plateRecords[Number(row.id)])}
                autoFocus={false}
                emptyLabel={t('configurator.identify.pickerEmpty')}
              />
            </Alert>
          )}

          {result.variants.length > 0 && (
            <Alert
              icon={<Info size={16} />}
              color={result.variants.length > 1 ? 'blue' : 'gray'}
              data-testid={trimChoice ? 'trim-choice' : undefined}
              title={
                trimChoice
                  ? t('configurator.identify.trimTitle')
                  : result.variants.length > 1
                    ? t('configurator.identify.variantsTitle')
                    : t('configurator.identify.variantTitle')
              }
            >
              {carLine && (
                <Text size="sm" c="dimmed" mb="xs">
                  {carLine}
                </Text>
              )}
              <Picker
                rows={result.variants.map((v) => variantRow(t, v, registrationYear(observed?.firstRegistrationDate)))}
                query=""
                onQueryChange={() => {}}
                onSelect={(row) => void startFromCandidate(row.id)}
                autoFocus={false}
                emptyLabel={t('configurator.identify.pickerEmpty')}
              />
            </Alert>
          )}

          {result.outcome === 'none' && !result.existingVehicle && (
            <Text size="sm">{t('configurator.identify.none')}</Text>
          )}

          {result.bestMatchAvailable && observed?.typeApprovalNumber && (
            <BestMatch
              typeApprovalNumber={observed.typeApprovalNumber}
              firstRegistrationDate={observed.firstRegistrationDate ?? null}
              onConfirm={(proposal) => void startFromCandidate(proposal.candidate.catalogueVariantId, proposal.matchCode)}
            />
          )}
        </Stack>
      )}
    </Stack>
  )
}

function registrationYear(date: string | null | undefined): number | null {
  return date ? Number(date.slice(0, 4)) : null
}

/** KAN-937 (Anto, 2026-12-03, option A): a variant whose production years do not include the
 * car's first-registration year gets a quiet note under its name; nothing is hidden or reordered,
 * the advisor still picks (FR-C-02). `modelYearFrom`/`modelYearTo` are the provider's production
 * start and end years (`productionStart`/`productionEnd`, identapi_parse.py), compared as they are. */
function fitsRegistration(v: VariantCandidateRead, year: number | null): boolean {
  if (year == null) return true
  // KAN-931: an unknown start (null) limits nothing.
  return (v.modelYearFrom == null || year >= v.modelYearFrom) && (v.modelYearTo == null || year <= v.modelYearTo)
}

function variantRow(
  t: (k: string, o?: Record<string, unknown>) => string,
  v: VariantCandidateRead,
  firstRegistrationYear: number | null,
): PickerRow {
  const psUnit = t('catalogueBrowse.columns.ps')
  // KAN-931: a variant whose start year the provider did not give reads «—», never «0–» or «seit 0».
  const years =
    v.modelYearFrom == null
      ? '—'
      : v.modelYearTo != null
        ? t('configurator.identify.productionYears', { from: v.modelYearFrom, to: v.modelYearTo })
        : t('configurator.identify.inProduction', { from: v.modelYearFrom })
  // KAN-547: name, trim, production years, power, list price (FR-C-02 step 4);
  // KAN-919: each said once — no model or trim the variant name repeats.
  const label = vehicleLabel([v.brandDisplayName, v.modelGroupName, v.variantName])
  const trim = v.trimName && vehicleLabel([label, v.trimName]) !== label ? v.trimName : null
  return {
    id: v.catalogueVariantId,
    identifier: years,
    label,
    sublabel: [
      trim,
      v.ps != null ? `${v.ps} ${psUnit}` : null,
      variantPrice(t, v),
      fitsRegistration(v, firstRegistrationYear)
        ? null
        : t('configurator.identify.notFittingRegistration', { year: firstRegistrationYear }),
    ]
      .filter(Boolean)
      .join(' · '),
  }
}

/** The price for the car's first-registration year as it is; any other —
 * the variant's newest list price, when it has none for that year or no
 * year was given — names its year («Listenpreis 2023: CHF …», KAN-937), so a
 * variant built after the car does not pass with a plausible price. */
function variantPrice(t: (k: string, o?: Record<string, unknown>) => string, v: VariantCandidateRead): string | null {
  if (v.newPriceForYear != null) return formatCurrencyChf(Number(v.newPriceForYear))
  if (v.basePrice == null) return null
  const price = formatCurrencyChf(Number(v.basePrice))
  return v.basePriceYear != null ? t('configurator.identify.listPriceOfYear', { year: v.basePriceYear, price }) : price
}

interface BestMatchProps {
  typeApprovalNumber: string
  firstRegistrationDate: string | null
  onConfirm: (proposal: BestMatchProposalRead) => void
}

/** FR-C-02 step 5 — FahrzeugeMatch needs a Neupreis, and the advisor says
 * where it came from (a wrong year's price returns a plausible wrong car).
 * The answer is shown field by field and applied only on confirmation. */
function BestMatch({ typeApprovalNumber, firstRegistrationDate, onConfirm }: BestMatchProps) {
  const { t } = useTranslation()
  const [priceEntry, setNewPrice] = useState<NumberEntry>('')
  const newPrice = figureOf(priceEntry)
  const [source, setSource] = useState<NewPriceSource | null>(null)
  const [modelDescription, setModelDescription] = useState('')
  const [proposal, setProposal] = useState<BestMatchProposalRead | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-868: «Abfragen» says what is missing beside the field and asks nothing.
  const missing = useMissingFields({
    newPrice: newPrice === '' ? t('configurator.bestMatch.missing.newPrice') : undefined,
    source: source ? undefined : t('configurator.bestMatch.missing.source'),
  })

  const fieldsRef = useRef<HTMLDivElement>(null)
  const ask = async () => {
    if (focusRefusedEntry(fieldsRef.current) || !missing.guard() || newPrice === '' || !source) return
    setLoading(true)
    setError(null)
    try {
      const params = new URLSearchParams({ typeApprovalNumber, newPrice: String(newPrice), newPriceSource: source })
      if (modelDescription.trim()) params.set('modelDescription', modelDescription.trim())
      if (firstRegistrationDate) params.set('firstRegistrationDate', firstRegistrationDate)
      setProposal(await api.get<BestMatchProposalRead>(`/vehicle-identification/best-match?${params}`))
    } catch (err) {
      setProposal(null)
      // KAN-1634: the API's reason — «no match» only when the provider answered without one.
      setError(apiRefusalText(t, err, 'common.requestFailed'))
    } finally {
      setLoading(false)
    }
  }

  const label = proposal
    ? vehicleLabel([proposal.candidate.brandDisplayName, proposal.candidate.modelGroupName, proposal.candidate.variantName])
    : ''

  return (
    <Stack ref={fieldsRef} gap="xs" data-testid="best-match">
      <Text fw={600} size="sm">
        {t('configurator.bestMatch.title')}
      </Text>
      <Text size="sm" c="dimmed">
        {t('configurator.bestMatch.hint')}
      </Text>
      <Group align="flex-end" gap="xs">
        <ChfInput
          label={t('configurator.bestMatch.newPrice')}
          value={priceEntry}
          onChange={setNewPrice}
          error={missing.error('newPrice')}
          min={1}
          w={160}
        />
        <Select
          label={t('configurator.bestMatch.source.label')}
          data={(['catalogue', 'document', 'customer'] as NewPriceSource[]).map((value) => ({
            value,
            label: t(`configurator.bestMatch.source.${value}`),
          }))}
          value={source}
          onChange={(v) => setSource(v as NewPriceSource | null)}
          error={missing.error('source')}
          w={260}
        />
        <TextInput
          label={t('configurator.bestMatch.modelDescription')}
          value={modelDescription}
          onChange={(e) => setModelDescription(e.currentTarget.value)}
          w={220}
        />
        <Button variant="default" onClick={() => void ask()} loading={loading}>
          {t('configurator.bestMatch.ask')}
        </Button>
      </Group>
      {error && <Alert color="red">{error}</Alert>}
      {proposal && (
        <Alert
          color={proposal.matchCode === 1 ? 'blue' : 'orange'}
          title={t('configurator.bestMatch.proposal', { label })}
          data-testid="best-match-proposal"
        >
          <Stack gap="xs">
            <Text size="sm">{t(`configurator.bestMatch.matchCode.${proposal.matchCode}`)}</Text>
            <Table withRowBorders={false}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th />
                  <Table.Th>{t('configurator.bestMatch.entered')}</Table.Th>
                  <Table.Th>{t('configurator.bestMatch.matched')}</Table.Th>
                  <Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {proposal.fields.map((f) => (
                  <Table.Tr key={f.field}>
                    <Table.Td>{t(`configurator.bestMatch.fields.${f.field}`)}</Table.Td>
                    <Table.Td>{f.entered ?? '—'}</Table.Td>
                    <Table.Td>{f.matched ?? '—'}</Table.Td>
                    <Table.Td>
                      <Text size="sm" c={f.agrees ? 'teal' : 'orange'}>
                        {f.agrees ? t('configurator.bestMatch.agrees') : t('configurator.bestMatch.differs')}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            <Group gap="xs">
              <Button size="xs" onClick={() => onConfirm(proposal)}>
                {t('configurator.bestMatch.confirm')}
              </Button>
              <Button size="xs" variant="subtle" onClick={() => setProposal(null)}>
                {t('configurator.bestMatch.discard')}
              </Button>
            </Group>
          </Stack>
        </Alert>
      )}
    </Stack>
  )
}
