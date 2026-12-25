import { useCallback, useEffect, useRef, useState, type ReactNode, type Ref } from 'react'
import { Alert, Button, Group, List, Loader, NumberInput, Paper, Select, SimpleGrid, Stack, Table, Text, Textarea } from '@mantine/core'
import { CircleAlert, OctagonX, ReceiptText, Undo2 } from 'lucide-react'
import { Trans, useTranslation } from 'react-i18next'
import { Badge, ChfInput, FormDialog, slate, typography } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../../api/client'
import type {
  BillingAddressRead,
  BillingFindingRead,
  BillingPackageLine,
  BillingPackageVersionRead,
  BillingRead,
  BillingTakeBack,
  BillingTermsUpdate,
  OrderPaymentTerms,
  ServiceOrderRead,
  TimeToBillChoice,
  TimeToBillChoose,
  TimeToBillRead,
} from '../../../../api/types'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatCurrencyChf, formatDateOnly, formatKilometres, formatNumber } from '../../../../utils/format'
import { clockDateTime } from '../../phone/workshopTime'
import { decimal, formatVatRate } from '../../serviceOrderOptions'
import { jobTitleOf } from '../../jobTitle'
import { RefusalAlert } from './RefusalAlert'
import { formatBillMinutes } from './billingTime'

const TERMS: OrderPaymentTerms[] = ['prepayment', 'net_10', 'net_30', 'net_60', 'on_delivery']

function Line({ label, amount, strong, testId }: { label: ReactNode; amount: string; strong?: boolean; testId?: string }) {
  return (
    <div
      data-testid={testId}
      style={{ display: 'flex', justifyContent: 'space-between', gap: 24, fontWeight: strong ? 700 : 400, fontSize: 14 }}
    >
      <span>{label}</span>
      <span style={{ fontFamily: typography.mono.family }}>{amount}</span>
    </div>
  )
}

function Findings({ kind, findings, boxRef }: { kind: 'stops' | 'warnings'; findings: BillingFindingRead[]; boxRef?: Ref<HTMLDivElement> }) {
  const { t } = useTranslation()
  if (findings.length === 0) return null
  const stop = kind === 'stops'
  return (
    <Alert
      color={stop ? 'red' : 'yellow'}
      icon={stop ? <OctagonX size={18} /> : <CircleAlert size={18} />}
      title={t(`serviceOrderBilling.${kind}.title`)}
      data-testid={`billing-${kind}`}
      ref={boxRef}
      // KAN-1333: focused by hand when a press is refused for these stops, never reached by Tab.
      tabIndex={boxRef ? -1 : undefined}
    >
      <List size="sm" spacing={2}>
        {findings.map((finding) => (
          <List.Item key={finding.reason} data-testid={`billing-${kind}-${finding.reason}`}>
            {t(`serviceOrderBilling.reasons.${finding.reason}`)}
          </List.Item>
        ))}
      </List>
    </Alert>
  )
}

/**
 * KAN-1364: one line of the stored package as «Paket zur Verrechnung» shows it. The package keeps
 * each line's quantity and unit (KAN-964 criterion 7, `_package_lines`); an article line shows them
 * as «Positionen» writes them («2 Stück»), a labour line its minutes as before. Where the package
 * holds more than one job, each line names its job, built from `jobName` and `jobAdditionNumber`
 * («Ergänzung 1: …»), never from a composed text (ADR-332). A package kept before the quantity was
 * stored shows the line without it. The line's shape is `BillingPackageLine` (types.ts, NARROWED).
 */
function packageHasJobs(lines: BillingPackageLine[]): boolean {
  return new Set(lines.map((line) => line.jobId ?? null)).size > 1
}

function packageLineLabel(t: (key: string, options?: Record<string, unknown>) => string, line: BillingPackageLine, showJob: boolean): ReactNode {
  let text = String(line.text ?? '')
  if (line.kind === 'article' && line.quantity != null) {
    const shown = formatNumber(decimal(line.quantity))
    text = line.unit ? `${text} · ${shown} ${line.unit}` : `${text} · ${shown}`
  } else if (line.minutes != null) {
    text = `${text} · ${formatBillMinutes(t, String(line.minutes))}`
  }
  if (!showJob || line.jobName == null) return text
  return (
    <span>
      {text}
      <Text span size="xs" c="dimmed" display="block" data-testid="billing-package-line-job">
        {jobTitleOf(t, { jobName: line.jobName, jobAdditionNumber: line.jobAdditionNumber })}
      </Text>
    </span>
  )
}

function termsText(t: (key: string, options?: Record<string, unknown>) => string, code: OrderPaymentTerms | null | undefined, days: number | null | undefined): string {
  if (code) return t(`serviceOrderBilling.terms.codes.${code}`)
  return t('serviceOrderBilling.terms.days', { days: days ?? '—' })
}

/**
 * One duration as the workshop reads it («1 h 00 min»): one value, so it never breaks across
 * lines, whatever a neighbouring cell's note does to the column widths (KAN-1234). The note
 * around it wraps between its words, in the body font.
 */
function Duration({ children }: { children?: ReactNode }) {
  return <span style={{ fontFamily: typography.mono.family, whiteSpace: 'nowrap' }}>{children}</span>
}

/** One labour position by time: the choice of its time to bill (table 3.3), or the choice made. */
function TimeRow({
  time,
  editable,
  busy,
  onChoose,
  onReopen,
}: {
  time: TimeToBillRead
  editable: boolean
  busy: boolean
  onChoose: (body: TimeToBillChoose) => void
  onReopen: () => void
}) {
  const { t } = useTranslation()
  const [choice, setChoice] = useState<TimeToBillChoice>('counted')
  const [typed, setTyped] = useState<number | ''>('')
  const [typedMissing, setTypedMissing] = useState(false)
  const take = () => {
    if (choice === 'typed' && typed === '') {
      setTypedMissing(true)
      return
    }
    onChoose(choice === 'typed' ? { choice, minutes: String(typed) } : { choice })
  }
  const options = [
    { value: 'counted', label: t('serviceOrderBilling.time.choices.counted', { time: formatBillMinutes(t, time.proposalCountedMinutes) }) },
    ...(time.proposalCountedBeforeFailMinutes != null
      ? [{ value: 'counted_before_fail', label: t('serviceOrderBilling.time.choices.counted_before_fail', { time: formatBillMinutes(t, time.proposalCountedBeforeFailMinutes) }) }]
      : []),
    { value: 'offered', label: t('serviceOrderBilling.time.choices.offered', { time: formatBillMinutes(t, time.offeredMinutes) }) },
    { value: 'typed', label: t('serviceOrderBilling.time.choices.typed') },
  ]
  return (
    <Table.Tr data-testid={`billing-time-${time.positionId}`}>
      <Table.Td>
        <Text size="sm" fw={500}>
          {time.text}
        </Text>
        <Text size="xs" c="dimmed">
          {jobTitleOf(t, time)}
        </Text>
      </Table.Td>
      <Table.Td>
        <Duration>{formatBillMinutes(t, time.offeredMinutes)}</Duration>
      </Table.Td>
      <Table.Td>
        <Duration>{formatBillMinutes(t, time.countedMinutes)}</Duration>
        {time.countedBeforeFailMinutes != null && (
          <Text size="xs" c="dimmed" data-testid={`billing-time-before-fail-${time.positionId}`}>
            <Trans
              i18nKey="serviceOrderBilling.time.beforeFail"
              values={{ time: formatBillMinutes(t, time.countedBeforeFailMinutes) }}
              components={{ duration: <Duration /> }}
            />
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        {time.chosen ? (
          <Group gap="xs" wrap="nowrap">
            <Badge tone="success">{t(`serviceOrderBilling.time.chosen.${time.chosen.choice}`)}</Badge>
            <Text size="sm" fw={600} data-testid={`billing-time-chosen-${time.positionId}`}>
              <Duration>{formatBillMinutes(t, time.chosen.minutes)}</Duration>
            </Text>
            {editable && (
              <Button size="xs" variant="subtle" onClick={onReopen} loading={busy}>
                {t('serviceOrderBilling.time.reopen')}
              </Button>
            )}
          </Group>
        ) : editable ? (
          <Group gap="xs" wrap="nowrap" align="flex-end">
            <Select
              aria-label={t('serviceOrderBilling.time.choiceLabel')}
              data={options}
              value={choice}
              onChange={(value) => value && setChoice(value as TimeToBillChoice)}
              allowDeselect={false}
              size="xs"
              w={240}
              data-testid={`billing-time-choice-${time.positionId}`}
            />
            {choice === 'typed' && (
              <NumberInput
                aria-label={t('serviceOrderBilling.time.typedLabel')}
                placeholder={t('serviceOrderBilling.time.typedLabel')}
                value={typed}
                onChange={(value) => {
                  setTyped(typeof value === 'number' ? value : '')
                  setTypedMissing(false)
                }}
                min={0}
                decimalScale={2}
                size="xs"
                w={110}
                error={typedMissing ? t('serviceOrderBilling.time.typedMissing') : undefined}
              />
            )}
            <Button
              size="xs"
              loading={busy}
              onClick={take}
              data-testid={`billing-time-take-${time.positionId}`}
            >
              {t('serviceOrderBilling.time.take')}
            </Button>
          </Group>
        ) : (
          <Text size="sm" c="dimmed">
            {t('serviceOrderBilling.time.notChosen')}
          </Text>
        )}
      </Table.Td>
    </Table.Tr>
  )
}

/** The refusal of «Rechnungsbereit» that names the open stops (check 35, `billing.py`). */
function namesTheStops(error: unknown): boolean {
  return error instanceof ApiError && error.details?.reason === 'service_order_not_ready_for_billing'
}

/**
 * With a stop open, «Rechnungsbereit» is still offered (KAN-847: never held back): it is sent, and
 * refused. KAN-1333: that refusal says what the red box of the stops says, so the box is read afresh
 * and brought to the user — scrolled into view, focused —, and no second red box stands beside it.
 *
 * The tab «Verrechnung» with D11 «Rechnungsbereit» (KAN-816; the slice page, sections 3.3
 * and 3.7). On top what stops (red) and what only warns (yellow) — the server's one review,
 * the same the confirmation is refused with —, then the time to bill of each labour position
 * by time, then the customer's total (net, VAT, «Rundung», total: the same figure the package
 * keeps, check 14), the cost ceiling «Kostendach» and the payment terms. «Rechnungsbereit»
 * asks once, naming the warnings; afterwards the package is shown as it was made.
 */
/** A postal address on one line, as the package kept it: «Industriestrasse 12, 8304 Wallisellen». */
function addressLine(address: BillingAddressRead): string {
  const street = [address.street, address.houseNumber].filter(Boolean).join(' ')
  return [street, address.line2, `${address.postalCode} ${address.locality}`].filter(Boolean).join(', ')
}

/**
 * KAN-964 criterion 7 (ADR-278 (4), check 54): what a version kept at «Rechnungsbereit» — the date
 * of the work, the invoice recipient with the address then (billing, else domicile, else «keine
 * Adresse») and the car (plate, VIN, the order's latest mileage reading then; KAN-964 D4 = A). A version made before says these were not recorded yet.
 */
function PackageContents({ version, locale }: { version: BillingPackageVersionRead; locale: string }) {
  const { t } = useTranslation()
  if (version.workDate == null) {
    return (
      <Text size="xs" c="dimmed" data-testid="billing-version-not-recorded">
        {t('serviceOrderBilling.versions.notRecorded')}
      </Text>
    )
  }
  const address = version.invoiceRecipientAddress
  return (
    <Stack gap={0} data-testid="billing-version-contents">
      <Text size="xs">{t('serviceOrderBilling.versions.workDate', { date: formatDateOnly(version.workDate, locale) })}</Text>
      <Text size="xs">
        {t('serviceOrderBilling.versions.recipient', {
          name: version.invoiceRecipientLabel,
          address: address
            ? `${addressLine(address)} (${t(`serviceOrderBilling.versions.addressKind.${address.kind}`)})`
            : t('serviceOrderBilling.versions.noAddress'),
        })}
      </Text>
      <Text size="xs">
        {t('serviceOrderBilling.versions.car', {
          plate: !version.vehiclePlateRecorded
            ? t('serviceOrderBilling.versions.plateNotRecorded')
            : (version.vehiclePlate ?? t('serviceOrderBilling.versions.noPlate')),
          vin: version.vehicleVin ?? '—',
          mileage: version.vehicleMileage != null ? formatKilometres(version.vehicleMileage) : '—',
        })}
      </Text>
    </Stack>
  )
}

/**
 * KAN-964 (ruling 207, check 53): every version of the package, oldest first — when and by whom it
 * was made, its total, and, for a version taken back, who took it back, when and why; a version
 * Finance invoiced says so. Earlier versions stay visible (ADR-278 (5)).
 */
function PackageVersions({ versions, locale }: { versions: BillingPackageVersionRead[]; locale: string }) {
  const { t } = useTranslation()
  return (
    <Paper withBorder radius="md" p="lg" data-testid="billing-versions">
      <Text fw={600} mb="xs">
        {t('serviceOrderBilling.versions.title')}
      </Text>
      <Stack gap={6}>
        {versions.map((version) => (
          <Stack key={version.packageId} gap={0} data-testid="billing-version">
            <Group gap="xs">
              <Text size="sm" fw={600}>
                {t('serviceOrderBilling.versions.version', { version: version.version })}
              </Text>
              <Text size="sm">
                {t('serviceOrderBilling.versions.made', {
                  when: clockDateTime(version.madeAt, locale),
                  by: version.madeByLabel ?? '—',
                  total: formatCurrencyChf(decimal(version.roundedTotal)),
                })}
              </Text>
              {version.takenBack && <Badge tone="slate">{t('serviceOrderBilling.versions.takenBackBadge')}</Badge>}
              {version.invoiced && <Badge tone="success">{t('serviceOrderBilling.versions.invoiced')}</Badge>}
            </Group>
            <PackageContents version={version} locale={locale} />
            {version.takenBack && (
              <Text size="xs" c="dimmed" data-testid="billing-version-taken-back">
                {t('serviceOrderBilling.versions.takenBack', {
                  by: version.takenBack.takenBackByLabel,
                  when: clockDateTime(version.takenBack.takenBackAt, locale),
                  reason: version.takenBack.reason,
                })}
              </Text>
            )}
          </Stack>
        ))}
      </Stack>
    </Paper>
  )
}

export function BillingTab({
  order,
  canWrite,
  onChanged,
  onReload,
  readyAsked = false,
  onReadyAskHandled,
}: {
  order: ServiceOrderRead
  canWrite: boolean
  onChanged: () => void
  onReload: () => void
  /** KAN-1173: the header's «Rechnungsbereit» asked for this tab's button: once the billing has
   * loaded it is scrolled into view and run as if pressed, then `onReadyAskHandled` ends the ask. */
  readyAsked?: boolean
  onReadyAskHandled?: () => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const idempotency = useIdempotencyKey()
  const [billing, setBilling] = useState<BillingRead | null>(null)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  // KAN-964 (ruling 207): «Rechnungsbereit zurücknehmen», always with a reason.
  const [takeBackOpen, setTakeBackOpen] = useState(false)
  const [takeBackReason, setTakeBackReason] = useState('')
  const takeBackMissing = useMissingFields({
    reason: takeBackReason.trim() ? undefined : t('serviceOrderBilling.takeBack.reasonMissing'),
  })
  const [ceiling, setCeiling] = useState<number | ''>('')
  const [terms, setTerms] = useState<string>('')
  const confirmButton = useRef<HTMLButtonElement>(null)
  const stopsBox = useRef<HTMLDivElement>(null)
  // KAN-1333: counts the presses refused for the stops; each brings their box to the user.
  const [stopsRefused, setStopsRefused] = useState(0)

  const load = useCallback(async () => {
    try {
      const read = await api.get<BillingRead>(`/service-orders/${order.id}/billing`)
      setBilling(read)
      setCeiling(read.costCeiling != null ? decimal(read.costCeiling) : '')
      setTerms(read.paymentTerms.orderCode ?? '')
      setLoadError(null)
    } catch (err) {
      setLoadError(err)
    }
  }, [order.id])

  useEffect(() => {
    void load()
  }, [load, order.version])

  useEffect(() => {
    if (stopsRefused === 0) return
    stopsBox.current?.scrollIntoView?.({ block: 'center' })
    stopsBox.current?.focus({ preventScroll: true })
  }, [stopsRefused])

  /** The stops as they are now, in their red box; the typed ceiling and terms stay as typed. False when
   * there is none to show (resolved meanwhile, or not readable): the refusal is then said itself. */
  const showStops = async (): Promise<boolean> => {
    try {
      const read = await api.get<BillingRead>(`/service-orders/${order.id}/billing`)
      setBilling(read)
      if (read.stops.length === 0) return false
      setStopsRefused((count) => count + 1)
      return true
    } catch {
      return false
    }
  }

  const confirm = async () => {
    const path = `/service-orders/${order.id}/ready-for-billing`
    const done = await write('ready', (version) =>
      api.post<BillingRead>(path, {}, { 'If-Match': String(version), ...idempotency.headers([path, version]) }),
    )
    if (done) idempotency.renew()
    setConfirmOpen(false)
  }

  // With a stop open it is sent at once and the server names the stops (KAN-847: never held
  // back); else D11 asks first.
  const pressConfirm = (read: BillingRead) => (read.stops.length > 0 ? void confirm() : setConfirmOpen(true))

  // KAN-1173: the header's «Rechnungsbereit» — run once per ask, when the button is there.
  // An order already ready for billing has no button to run, and a billing that could not be read
  // none either: the ask simply ends.
  const askedReady = readyAsked && (billing !== null || loadError !== null)
  useEffect(() => {
    if (!askedReady) return
    onReadyAskHandled?.()
    if (!billing || loadError !== null || !canWrite || billing.readyForBilling) return
    confirmButton.current?.scrollIntoView?.({ block: 'center' })
    confirmButton.current?.focus()
    pressConfirm(billing)
    // pressConfirm reads the current billing; the ask is what runs it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askedReady])

  const write = async (key: string, run: (version: number) => Promise<BillingRead>) => {
    if (!billing) return
    setBusy(key)
    setError(null)
    try {
      const read = await run(billing.version)
      setBilling(read)
      setCeiling(read.costCeiling != null ? decimal(read.costCeiling) : '')
      setTerms(read.paymentTerms.orderCode ?? '')
      onChanged()
      return true
    } catch (err) {
      if (!namesTheStops(err) || !(await showStops())) setError(err)
      return false
    } finally {
      setBusy(null)
    }
  }

  if (loadError !== null) {
    return <RefusalAlert error={loadError} fallbackKey="serviceOrderBilling.loadError" onReload={() => void load()} />
  }
  // KAN-1365: while the billing loads, the order's loading state (as «Arbeit & Zeit» and «Verlauf»
  // draw it), never an empty tab — on a slow line the advisor sees that something is coming.
  if (!billing) return <Loader size="sm" />

  const editable = canWrite && !billing.readyForBilling
  const totals = billing.totals
  const ceilingChanged = (ceiling === '' ? null : ceiling) !== (billing.costCeiling != null ? decimal(billing.costCeiling) : null)
  const termsChanged = (terms || null) !== (billing.paymentTerms.orderCode ?? null)
  const sourceText = t(`serviceOrderBilling.terms.sources.${billing.paymentTerms.source}`)

  // Nothing changed: nothing to send (the button is never held back, KAN-847).
  const saveTerms = () =>
    !ceilingChanged && !termsChanged
      ? Promise.resolve(true)
      : write('terms', (version) => {
      const body: BillingTermsUpdate = {}
      if (ceilingChanged) body.costCeiling = ceiling === '' ? null : ceiling.toFixed(2)
      if (termsChanged) body.paymentTerms = (terms || null) as OrderPaymentTerms | null
      return api.patch<BillingRead>(`/service-orders/${order.id}/billing-terms`, body, { 'If-Match': String(version) })
    })

  const takeBack = async () => {
    if (!takeBackMissing.guard()) return
    const path = `/service-orders/${order.id}/ready-for-billing/take-back`
    const body: BillingTakeBack = { reason: takeBackReason.trim() }
    const done = await write('takeBack', (version) =>
      api.post<BillingRead>(path, body, { 'If-Match': String(version), ...idempotency.headers([path, body, version]) }),
    )
    if (done) {
      idempotency.renew()
      setTakeBackOpen(false)
      setTakeBackReason('')
    }
  }

  const pkg = billing.package
  return (
    <Stack gap="md" data-testid="billing-tab">
      {pkg ? (
        <Alert color="green" icon={<ReceiptText size={18} />} title={t('serviceOrderBilling.ready.title')} data-testid="billing-ready">
          <Group justify="space-between" wrap="nowrap" align="flex-start">
            <Text size="sm">
              {t('serviceOrderBilling.ready.body', { when: clockDateTime(pkg.madeAt, locale) })}{' '}
              {t('serviceOrderBilling.versions.current', { version: pkg.version })}
            </Text>
            {canWrite && (
              <Button size="xs" variant="default" leftSection={<Undo2 size={14} />} onClick={() => {
                takeBackMissing.reset()
                setTakeBackOpen(true)
              }} data-testid="billing-take-back">
                {t('serviceOrderBilling.takeBack.button')}
              </Button>
            )}
          </Group>
        </Alert>
      ) : (
        <>
          <Findings kind="stops" findings={billing.stops} boxRef={stopsBox} />
          <Findings kind="warnings" findings={billing.warnings} />
        </>
      )}
      {error !== null && !takeBackOpen && (
        <RefusalAlert error={error} fallbackKey="serviceOrder.saveError" onReload={() => { onReload(); void load() }} onDismiss={() => setError(null)} />
      )}

      {!pkg && billing.times.length > 0 && (
        <Paper withBorder radius="md" p="lg">
          <Stack gap="xs">
            <Text fw={600}>{t('serviceOrderBilling.time.title')}</Text>
            <Text size="xs" c="dimmed">
              {billing.stepMinutes != null
                ? t('serviceOrderBilling.time.step', { minutes: billing.stepMinutes })
                : t('serviceOrderBilling.time.noStep')}
            </Text>
            <Table verticalSpacing="xs" data-testid="billing-times">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t('serviceOrderBilling.time.position')}</Table.Th>
                  <Table.Th>{t('serviceOrderBilling.time.offered')}</Table.Th>
                  <Table.Th>{t('serviceOrderBilling.time.counted')}</Table.Th>
                  <Table.Th>{t('serviceOrderBilling.time.toBill')}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {billing.times.map((time) => (
                  <TimeRow
                    key={time.positionId}
                    time={time}
                    editable={editable}
                    busy={busy === time.positionId}
                    onChoose={(body) =>
                      void write(time.positionId, (version) =>
                        api.put<BillingRead>(`/service-orders/${order.id}/positions/${time.positionId}/time-to-bill`, body, {
                          'If-Match': String(version),
                        }),
                      )
                    }
                    onReopen={() =>
                      void write(time.positionId, (version) =>
                        api.delete<BillingRead>(`/service-orders/${order.id}/positions/${time.positionId}/time-to-bill`, {
                          'If-Match': String(version),
                        }),
                      )
                    }
                  />
                ))}
              </Table.Tbody>
            </Table>
          </Stack>
        </Paper>
      )}

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <Paper withBorder radius="md" p="lg">
          <Stack gap={4} data-testid="billing-totals">
            <Text fw={600} mb={4}>
              {t(pkg ? 'serviceOrderBilling.package.title' : 'serviceOrderBilling.totals.title')}
            </Text>
            {pkg ? (
              <>
                {pkg.lines.map((raw, index) => {
                  const line = raw as BillingPackageLine
                  return (
                    <Line
                      key={String(line.positionId ?? index)}
                      label={packageLineLabel(t, line, packageHasJobs(pkg.lines as BillingPackageLine[]))}
                      amount={line.net != null ? formatCurrencyChf(decimal(String(line.net))) : '—'}
                      testId="billing-package-line"
                    />
                  )
                })}
                <div style={{ borderTop: `1px solid ${slate[3]}`, marginTop: 4 }} />
              </>
            ) : null}
            {(pkg ?? totals) ? (
              <>
                <Line label={t('serviceOrder.totals.net')} amount={formatCurrencyChf(decimal((pkg ?? totals)!.net))} />
                {(pkg ?? totals)!.vatLines.map((line) => (
                  <Line
                    key={line.rate}
                    label={t('serviceOrder.totals.vatLine', { rate: formatVatRate(line.rate) })}
                    amount={formatCurrencyChf(decimal(line.vat))}
                  />
                ))}
                <Line label={t('serviceOrder.totals.rounding')} amount={formatCurrencyChf(decimal((pkg ?? totals)!.rounding))} />
                <div style={{ borderTop: `1px solid ${slate[3]}`, marginTop: 2, paddingTop: 2 }}>
                  <Line
                    label={t('serviceOrder.totals.total')}
                    amount={formatCurrencyChf(decimal((pkg ?? totals)!.roundedTotal))}
                    strong
                    testId="billing-total"
                  />
                </div>
              </>
            ) : (
              <Text size="sm" c="dimmed">
                {t('serviceOrderBilling.totals.none')}
              </Text>
            )}
            <Text size="sm" mt="sm" data-testid="billing-terms">
              {t('serviceOrderBilling.terms.label')}:{' '}
              <b>{pkg ? termsText(t, pkg.paymentTerms, pkg.paymentTermsDays) : termsText(t, billing.paymentTerms.code, billing.paymentTerms.days)}</b>{' '}
              <Text span size="xs" c="dimmed">
                ({pkg ? t(`serviceOrderBilling.terms.sources.${pkg.paymentTermsSource}`) : sourceText})
              </Text>
            </Text>
          </Stack>
        </Paper>

        {!pkg && (
          <Paper withBorder radius="md" p="lg">
            <Stack gap="sm">
              <Text fw={600}>{t('serviceOrderBilling.terms.title')}</Text>
              <ChfInput
                label={t('serviceOrderBilling.costCeiling.label')}
                description={t('serviceOrderBilling.costCeiling.hint')}
                value={ceiling}
                onChange={(value) => setCeiling(typeof value === 'number' ? value : '')}
                min={0}
                disabled={!editable}
                data-testid="billing-cost-ceiling"
              />
              <Select
                label={t('serviceOrderBilling.terms.label')}
                description={
                  billing.paymentTerms.locked
                    ? t('serviceOrderBilling.terms.locked')
                    : t('serviceOrderBilling.terms.fromRecipient', {
                        terms: billing.paymentTerms.contactCode
                          ? t(`serviceOrderBilling.terms.codes.${billing.paymentTerms.contactCode}`)
                          : t('serviceOrderBilling.terms.dealershipDefault'),
                      })
                }
                data={[
                  { value: '', label: t('serviceOrderBilling.terms.fromRecipientOption') },
                  ...TERMS.map((code) => ({ value: code, label: t(`serviceOrderBilling.terms.codes.${code}`) })),
                ]}
                value={billing.paymentTerms.locked ? 'on_delivery' : terms}
                onChange={(value) => setTerms(value ?? '')}
                allowDeselect={false}
                disabled={!editable || billing.paymentTerms.locked}
                data-testid="billing-payment-terms"
              />
              {editable && (
                <Group justify="flex-end">
                  <Button variant="default" loading={busy === 'terms'} onClick={() => void saveTerms()}>
                    {t('serviceOrderBilling.terms.save')}
                  </Button>
                </Group>
              )}
            </Stack>
          </Paper>
        )}
      </SimpleGrid>

      {editable && (
        <Group justify="flex-end">
          {/* KAN-1300: outlined, as «Qualitätskontrolle» is on «Arbeit & Zeit» — the page's one filled
              step button is the header's due step (KAN-1173, ADR-061). */}
          <Button
            variant="default"
            leftSection={<ReceiptText size={16} />}
            loading={busy === 'ready' && !confirmOpen}
            ref={confirmButton}
            onClick={() => pressConfirm(billing)}
            data-testid="billing-confirm"
          >
            {t('serviceOrderBilling.confirm.button')}
          </Button>
        </Group>
      )}

      {billing.packageVersions.length > 0 && <PackageVersions versions={billing.packageVersions} locale={locale} />}

      <FormDialog
        opened={takeBackOpen}
        onClose={() => setTakeBackOpen(false)}
        title={t('serviceOrderBilling.takeBack.title')}
        onSubmit={() => void takeBack()}
        submitLabel={t('serviceOrderBilling.takeBack.submit')}
        cancelLabel={t('common.cancel')}
        submitting={busy === 'takeBack'}
      >
        <Stack gap="sm" data-testid="billing-take-back-dialog">
          <Text size="sm">{t('serviceOrderBilling.takeBack.body', { version: pkg?.version ?? 1 })}</Text>
          <Textarea
            label={t('serviceOrderBilling.takeBack.reason')}
            required
            error={takeBackMissing.error('reason')}
            value={takeBackReason}
            maxLength={500}
            autosize
            minRows={2}
            onChange={(e) => setTakeBackReason(e.currentTarget.value)}
          />
          {error !== null && takeBackOpen && (
            <RefusalAlert error={error} fallbackKey="serviceOrderBilling.takeBack.failed" onReload={() => { onReload(); void load() }} />
          )}
        </Stack>
      </FormDialog>

      <FormDialog
        opened={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title={t('serviceOrderBilling.confirm.title')}
        onSubmit={() => void confirm()}
        submitLabel={t('serviceOrderBilling.confirm.submit')}
        cancelLabel={t('common.cancel')}
        submitting={busy === 'ready'}
      >
        <Stack gap="sm">
          <Text size="sm">{t('serviceOrderBilling.confirm.body', { total: totals ? formatCurrencyChf(decimal(totals.roundedTotal)) : '—' })}</Text>
          <Findings kind="warnings" findings={billing.warnings} />
        </Stack>
      </FormDialog>
    </Stack>
  )
}
