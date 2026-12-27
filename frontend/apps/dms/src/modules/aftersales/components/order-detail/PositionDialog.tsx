import { useEffect, useId, useMemo, useState } from 'react'
import { Anchor, Checkbox, Group, NumberInput, SegmentedControl, Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ChfInput, FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type {
  DealershipRead,
  LabourRateCategoryList,
  LabourRateProposalRead,
  LabourTimeUnit,
  PositionKind,
  PriceEntry,
  ServiceOrderPositionCreate,
  ServiceOrderPositionRead,
  ServiceOrderPositionUpdate,
  ServiceOrderRead,
  ServicePackageList,
  ServicePackageRead,
} from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'
import { useMayAdministerBetrieb } from '../../../../auth/administrationAccess'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { useOptionalNumberEntry } from '../../../../shared/useOptionalNumberEntry'
import { formatDateOnly, formatNumber } from '../../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { useOrderTurns } from '../../orderTurns'
import { decimal, formatLabourTime } from '../../serviceOrderOptions'
import { RefusalAlert } from './RefusalAlert'
import { useArticleLine } from './ArticleLineFields'

interface PositionDialogProps {
  opened: boolean
  order: Pick<ServiceOrderRead, 'id' | 'version'>
  jobId: string
  /** The position to change; absent for a new one. */
  position?: ServiceOrderPositionRead | null
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}

// KAN-818: «Aus dem Katalog» — a package from the service catalogue, copied onto the job.
// KAN-964 PR-5: «Artikel» — an article line (slice 2, section 3.3; `ArticleLineFields`).
type KindTab = 'labour' | 'text' | 'package' | 'article'

/** A price as the advisor typed it: what the field holds and which of the two it is (decision 15).
 * An emptied field is `''`: the advisor is typing, nothing is proposed into it. */
interface TypedPrice {
  amount: NumberEntry
  entered: PriceEntry
}

const round2 = (value: number) => Math.round(value * 100) / 100

/** The other figure of a typed price, shown only (the server keeps the typed one and works out the other). */
function otherFigure(price: TypedPrice, vatRate: number | null): number | '' {
  const amount = figureOf(price.amount)
  if (vatRate === null || amount === '') return ''
  const factor = 1 + vatRate / 100
  return round2(price.entered === 'net' ? amount * factor : amount / factor)
}

/**
 * D13 «Position» (KAN-810 criterion 3): labour at a fixed price, labour by
 * time («Nach gestempelter Zeit verrechnen»), or text. Every rule is the
 * server's:
 *
 * - labour by time proposes the rate «which applies here» and names its source
 *   (`GET …/labour-rate-proposal`, check 11); left as proposed, no price is
 *   sent and the server takes the proposal and keeps where it came from;
 * - a fixed price is always typed (Anto, Q2): no proposal for it;
 * - the price typed last leads, net or gross (check 12): it is sent as
 *   `unitPrice` with `priceEntered`; the other field shows the other figure
 *   as a preview only, never sent; it survives choosing or changing the
 *   category (KAN-851) — «Vorschlag übernehmen» and toggling «nach Zeit» (a
 *   rate is not a fixed price) drop it;
 * - the time is typed in the unit in force at the order's location (hours
 *   or work units, O18/O19, which the proposal endpoint names); a position
 *   keeps the unit it was entered with while its time is not changed (check
 *   48); a changed time is typed and sent in the unit in force, and the dialog
 *   says so when the two differ (the server refuses any other unit,
 *   `service_order_time_unit_changed`);
 * - «Aus dem Katalog» (KAN-818, check 44) lists the active service packages,
 *   named in the UI language else as typed (ruling 176), and copies the chosen
 *   one into the job (`POST …/jobs/{jobId}/service-packages`): the server
 *   prices its labour with the rate which applies here; nothing is typed;
 * - the submit is never disabled for an incomplete form (UI/UX Specification,
 *   Forms): a submit says what is missing, field by field, and sends nothing.
 */
export function PositionDialog({ opened, order, jobId, position, onClose, onSaved, onReload }: PositionDialogProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const idempotency = useIdempotencyKey()
  const turns = useOrderTurns()
  const hint = useFieldHint()
  // KAN-987 (Anto, 2026-12-15, option B): a link into Verwaltung is not rendered for a session
  // without the Betriebs-Admin flag; the text around it stays.
  const mayAdminister = useMayAdministerBetrieb()
  const checkNeededHintId = useId()
  const editing = Boolean(position)
  // KAN-891 (Anto, Q3 option A): «Prüfung nötig» on a position holding a failed check open is not
  // unticked — the server refuses it (`service_order_check_failed_open`); the dialog says so up front.
  const checkNeededHeld = Boolean(position?.holdsFailedCheck)

  const [kindTab, setKindTab] = useState<KindTab>('labour')
  const [packageId, setPackageId] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [categoryId, setCategoryId] = useState<string | null>(null)
  const [byTime, setByTime] = useState(true)
  const [timeEntry, setTime] = useState<NumberEntry>('')
  const time = figureOf(timeEntry)
  // At a fixed price the time may stay empty: a lone «-» is refused, not left out (KAN-1652).
  const timeInput = useOptionalNumberEntry(timeEntry, setTime)
  // KAN-815 (section 3.6): «Prüfung nötig» on a labour position.
  const [checkNeeded, setCheckNeeded] = useState(false)
  const [typed, setTyped] = useState<TypedPrice | null>(null)
  const typedAmount = typed ? figureOf(typed.amount) : ''
  // Editing labour by time: «Vorschlag übernehmen» sends `unitPrice: null`, the proposal again.
  const [backToProposal, setBackToProposal] = useState(false)
  // The advisor clicked «Vorschlag übernehmen» (KAN-867): a choice of theirs, which a later
  // category change keeps — unlike a re-proposal the category change itself brought.
  const [proposalChosen, setProposalChosen] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [showMissing, setShowMissing] = useState(false)

  useEffect(() => {
    if (!opened) return
    idempotency.renew()
    setError(null)
    setShowMissing(false)
    setTyped(null)
    setBackToProposal(false)
    setProposalChosen(false)
    setKindTab(position?.kind === 'text' ? 'text' : position?.kind === 'article' ? 'article' : 'labour')
    setPackageId(null)
    setText(position?.text ?? '')
    setCategoryId(position?.labourCategoryId ?? null)
    setByTime(position ? position.kind === 'labour_time' : true)
    setTime(position?.time ? decimal(position.time.quantity) : '')
    setCheckNeeded(position?.checkNeeded ?? false)
  }, [opened, position, idempotency])

  const labour = kindTab === 'labour'
  const fromCatalogue = kindTab === 'package'
  const ofArticle = kindTab === 'article'
  const kind: PositionKind = !labour ? 'text' : byTime ? 'labour_time' : 'labour_fixed'

  const categories = useQuery({
    queryKey: ['dealerships', dealershipId, 'labour-rate-categories', 'active'],
    queryFn: () => api.get<LabourRateCategoryList>(`/dealerships/${dealershipId}/labour-rate-categories?includeInactive=false`),
    enabled: opened && labour && dealershipId !== '',
  })
  const proposal = useQuery({
    queryKey: ['service-order', order.id, 'labour-rate-proposal', categoryId],
    queryFn: () =>
      api.get<LabourRateProposalRead>(
        `/service-orders/${order.id}/labour-rate-proposal?${new URLSearchParams({ labourCategoryId: categoryId! }).toString()}`,
      ),
    enabled: opened && labour && categoryId !== null,
  })
  // Check 45: only an active package is offered.
  const packages = useQuery({
    queryKey: ['service-catalogue', dealershipId, 'packages', 'active'],
    queryFn: () => api.get<ServicePackageList>(`/dealerships/${dealershipId}/aftersales/service-packages?active=true`),
    enabled: opened && fromCatalogue && dealershipId !== '',
  })
  const packageName = (pkg: ServicePackageRead) => {
    const translated = pkg.nameTranslations[i18n.language.slice(0, 2)]
    return translated && translated.trim() !== '' ? translated : pkg.name
  }
  const packageOptions = (packages.data?.items ?? []).map((pkg) => ({ value: pkg.id, label: packageName(pkg) }))
  const chosenPackage = (packages.data?.items ?? []).find((pkg) => pkg.id === packageId) ?? null
  const dealership = useQuery({
    queryKey: ['dealership', dealershipId],
    queryFn: () => api.get<DealershipRead>(`/dealerships/${dealershipId}`),
    enabled: opened && (labour || ofArticle) && dealershipId !== '',
  })

  const categoryOptions = useMemo(() => {
    const language = i18n.language
    const options = (categories.data?.items ?? []).map((category) => ({
      value: category.id,
      label: (category.nameTranslations as Record<string, string>)[language] ?? category.name,
    }))
    // A position may name a category deactivated since; it stays readable.
    if (position?.labourCategoryId && !options.some((o) => o.value === position.labourCategoryId)) {
      options.push({ value: position.labourCategoryId, label: position.labourCategoryLabel ?? position.labourCategoryId })
    }
    return options
  }, [categories.data, i18n.language, position])

  // The unit (check 48): an unchanged time keeps the unit it was entered with; a new or changed
  // time is typed in the unit in force here, the only one the server takes.
  const entryUnit: LabourTimeUnit | null = position?.time?.unit ?? null
  const unitInForce: LabourTimeUnit | null = proposal.data?.timeUnit ?? null
  const timeBefore: number | '' = position?.time ? decimal(position.time.quantity) : ''
  const timeChanged = !editing || time !== timeBefore
  const unit: LabourTimeUnit | null = timeChanged || entryUnit === null ? (unitInForce ?? entryUnit) : entryUnit
  const unitMoved = editing && entryUnit !== null && unitInForce !== null && entryUnit !== unitInForce
  const workUnitsPerHour =
    !timeChanged && position?.time ? position.time.workUnitsPerHour : (proposal.data?.workUnitsPerHour ?? null)
  const vatRate =
    position?.unitPrice?.vatRate != null
      ? decimal(position.unitPrice.vatRate)
      : proposal.data?.unitPrice?.vatRate != null
        ? decimal(proposal.data.unitPrice.vatRate)
        : dealership.data?.vatRate != null
          ? decimal(dealership.data.vatRate)
          : null

  // What the two price fields show: the typed price leads; else, by time, the proposal
  // (a new position, or «Vorschlag übernehmen»); else the position's own price as saved.
  const proposed = byTime && proposal.data?.found ? proposal.data.unitPrice : null
  const showsProposal = typed === null && byTime && (!editing || backToProposal)
  const saved = editing && !backToProposal && typed === null ? position?.unitPrice : null
  const netShown: NumberEntry = typed
    ? typed.entered === 'net'
      ? typed.amount
      : otherFigure(typed, vatRate)
    : saved
      ? round2(decimal(saved.net))
      : showsProposal && proposed
        ? round2(decimal(proposed.net))
        : ''
  const grossShown: NumberEntry = typed
    ? typed.entered === 'gross'
      ? typed.amount
      : otherFigure(typed, vatRate)
    : saved
      ? round2(decimal(saved.gross))
      : showsProposal && proposed
        ? round2(decimal(proposed.gross))
        : ''

  const typePrice = (entered: PriceEntry) => (amount: NumberEntry) => {
    setBackToProposal(false)
    setProposalChosen(false)
    setTyped({ amount, entered })
  }

  // Mirrors of the server's own shape checks (`service_order_position_incomplete`): a submit
  // that would be refused says what is missing instead; the server still decides. An emptied
  // price field needs a price («Vorschlag übernehmen» brings the proposal back).
  const priceKnown =
    typed !== null
      ? typedAmount !== ''
      : (editing && !backToProposal && position?.unitPrice != null) || (byTime && proposal.data?.found === true)
  // KAN-964 PR-5: the article line's own fields; its VAT rate for the preview is the line's, else the Betrieb's.
  const article = useArticleLine({
    opened: opened && ofArticle,
    orderId: order.id,
    position: position?.kind === 'article' ? position : null,
    vatRate:
      position?.unitPrice?.vatRate != null
        ? decimal(position.unitPrice.vatRate)
        : dealership.data?.vatRate != null
          ? decimal(dealership.data.vatRate)
          : null,
    showMissing,
  })
  const missing = {
    package: fromCatalogue && packageId === null,
    // An empty name on an article line is the article's own name (the server's rule).
    text: !fromCatalogue && !ofArticle && text.trim() === '',
    article: ofArticle && article.missing.article,
    quantity: ofArticle && article.missing.quantity,
    articlePrice: ofArticle && article.missing.price,
    category: labour && categoryId === null,
    time: labour && byTime && time === '',
    price: labour && categoryId !== null && !priceKnown,
  }
  const missingText = (field: keyof typeof missing) =>
    showMissing && missing[field] ? t(`serviceOrder.positionDialog.missing.${field}`) : undefined

  // `confirmed`: sent again after «Trotzdem ändern» while somebody is clocked on the job (check 6).
  const submit = async (confirmed = false) => {
    if (Object.values(missing).some(Boolean)) {
      setShowMissing(true)
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await turns.takeTurn('position', async () => {
        let updated: ServiceOrderRead
        const headers = { 'If-Match': String(order.version) }
        if (ofArticle) {
          if (!position) {
            const body = article.createBody()
            if (confirmed) body.confirmWhileClocked = true
            const path = `/service-orders/${order.id}/jobs/${jobId}/positions`
            updated = await api.post<ServiceOrderRead>(path, body, { ...headers, ...idempotency.headers([path, body]) })
            idempotency.renew()
          } else {
            const body = article.updateBody()
            if (confirmed) body.confirmWhileClocked = true
            updated = await api.patch<ServiceOrderRead>(`/service-orders/${order.id}/positions/${position.id}`, body, headers)
          }
        } else if (fromCatalogue && packageId !== null) {
          const path = `/service-orders/${order.id}/jobs/${jobId}/service-packages`
          const body = confirmed ? { servicePackageId: packageId, confirmWhileClocked: true } : { servicePackageId: packageId }
          updated = await api.post<ServiceOrderRead>(path, body, { ...headers, ...idempotency.headers([path, body]) })
          idempotency.renew()
        } else if (!position) {
          const body: ServiceOrderPositionCreate = { kind, text: text.trim() }
          if (confirmed) body.confirmWhileClocked = true
          if (labour) {
            body.labourCategoryId = categoryId
            if (time !== '' && unit) {
              body.time = String(time)
              body.timeUnit = unit
            }
            if (typed && typedAmount !== '') {
              body.unitPrice = String(typedAmount)
              body.priceEntered = typed.entered
            }
            if (checkNeeded) body.checkNeeded = true
          }
          const path = `/service-orders/${order.id}/jobs/${jobId}/positions`
          updated = await api.post<ServiceOrderRead>(path, body, { ...headers, ...idempotency.headers([path, body]) })
          idempotency.renew()
        } else {
          const body: ServiceOrderPositionUpdate = {}
          if (confirmed) body.confirmWhileClocked = true
          if (text.trim() !== position.text) body.text = text.trim()
          if (labour) {
            if (categoryId !== position.labourCategoryId) body.labourCategoryId = categoryId
            if (time !== timeBefore) {
              body.time = time === '' ? null : String(time)
              if (time !== '' && unit) body.timeUnit = unit
            }
            if (typed && typedAmount !== '') {
              body.unitPrice = String(typedAmount)
              body.priceEntered = typed.entered
            } else if (backToProposal) {
              body.unitPrice = null
            }
            if (checkNeeded !== position.checkNeeded) body.checkNeeded = checkNeeded
          }
          updated = await api.patch<ServiceOrderRead>(`/service-orders/${order.id}/positions/${position.id}`, body, headers)
        }
        onSaved(updated)
      })
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  const proposalLine = () => {
    if (!byTime || categoryId === null) return null
    if (proposal.isError) {
      return (
        <Text size="xs" c="red">
          {t('serviceOrder.positionDialog.proposalError')}
        </Text>
      )
    }
    if (!proposal.data) return null
    if (!proposal.data.found || !proposal.data.source) {
      return (
        <Text size="xs" c="dimmed" data-testid="rate-proposal">
          {t('serviceOrder.positionDialog.noProposal')}
        </Text>
      )
    }
    const source = t(`serviceOrder.rateSource.${proposal.data.source}`)
    return (
      <Group gap="xs">
        <Text size="xs" c="dimmed" data-testid="rate-proposal">
          {proposal.data.validFrom
            ? t('serviceOrder.positionDialog.proposalFrom', { source, date: formatDateOnly(proposal.data.validFrom, locale) })
            : t('serviceOrder.positionDialog.proposal', { source })}
        </Text>
        {(typed !== null || (editing && position?.rateSource === 'typed' && !backToProposal)) && (
          <Anchor
            component="button"
            type="button"
            size="xs"
            onClick={() => {
              setTyped(null)
              setBackToProposal(editing)
              setProposalChosen(editing)
            }}
          >
            {t('serviceOrder.positionDialog.useProposal')}
          </Anchor>
        )}
      </Group>
    )
  }

  const unitShort = unit ? t(`serviceOrder.timeUnit.${unit}`) : null
  // A labour time in hours or work units, never money (no-bare-money-number-input.test.ts).
  const labourTimeLabel = unitShort
    ? t('serviceOrder.positionDialog.quantityIn', { unit: unitShort })
    : t('serviceOrder.positionDialog.quantity')

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={editing ? t('serviceOrder.positionDialog.editTitle') : t('serviceOrder.positionDialog.addTitle')}
      onSubmit={() => void submit()}
      submitLabel={t('serviceOrder.positionDialog.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
      size="lg"
    >
      {!editing && (
        <SegmentedControl
          aria-label={t('serviceOrder.positionDialog.kindLabel')}
          value={kindTab}
          onChange={(value) => {
            // KAN-950: what a submit found missing belongs to the type it was sent as; another type
            // starts clean, its fields red only after its own submit.
            setShowMissing(false)
            setKindTab(value as KindTab)
          }}
          data={[
            { value: 'labour', label: t('serviceOrder.positionDialog.kinds.labour') },
            { value: 'article', label: t('serviceOrder.positionDialog.kinds.article') },
            { value: 'text', label: t('serviceOrder.positionDialog.kinds.text') },
            { value: 'package', label: t('serviceOrder.positionDialog.kinds.package') },
          ]}
          style={{ alignSelf: 'flex-start' }}
        />
      )}
      {fromCatalogue && (
        <Stack gap="xs">
          <Select
            label={t('serviceOrder.positionDialog.package')}
            data={packageOptions}
            value={packageId}
            onChange={setPackageId}
            required
            searchable
            allowDeselect={false}
            error={packages.isError ? t('serviceOrder.positionDialog.packagesError') : missingText('package')}
            data-autofocus
          />
          {packages.isSuccess && packageOptions.length === 0 && (
            // KAN-950: the message names where to fix it, as the planner does («Planer-Ressourcen»).
            <Text size="xs" c="dimmed">
              {t('serviceOrder.positionDialog.noPackages')}
              {mayAdminister && (
                <>
                  {' '}
                  <Anchor component={Link} to="/administration/workshop/service-catalogue" size="xs">
                    {t('serviceOrder.positionDialog.openServiceCatalogue')}
                  </Anchor>
                </>
              )}
            </Text>
          )}
          {chosenPackage && (
            <Stack gap={2} data-testid="package-positions">
              <Text size="xs" c="dimmed">
                {t('serviceOrder.positionDialog.packagePositions')}
              </Text>
              {chosenPackage.positions.map((item) => (
                <Text key={item.id} size="sm">
                  {item.time
                    ? `${item.text} · ${formatLabourTime(t, item.time.quantity, item.time.unit)}`
                    : item.article
                      ? `${item.article.number} · ${item.text || item.article.name} · ${formatNumber(decimal(item.article.quantity))}${item.article.unitName ? ` ${item.article.unitName}` : ''}`
                      : item.text}
                </Text>
              ))}
            </Stack>
          )}
        </Stack>
      )}
      {ofArticle && article.fields}
      {!fromCatalogue && !ofArticle && (
      <TextInput
        label={t('serviceOrder.positionDialog.text')}
        value={text}
        onChange={(e) => setText(e.currentTarget.value)}
        maxLength={1000}
        required
        error={missingText('text')}
        data-autofocus
      />
      )}
      {labour && (
        <Stack gap="sm">
          <Select
            label={t('serviceOrder.positionDialog.labourCategory')}
            data={categoryOptions}
            value={categoryId}
            onChange={(value) => {
              setCategoryId(value)
              // KAN-851: a price typed in this dialog survives the category: a fixed price is
              // always typed (Anto, KAN-810 Q2), and a typed rate is kept by the server too.
              // A field typed and emptied again holds no price: the proposal may come back.
              if (typedAmount !== '') return
              setTyped(null)
              // The server's rule (positions.change_position): a changed category takes that
              // category's rate for a proposed price and keeps a typed one. Show what it will do;
              // «Vorschlag übernehmen» already chosen stays chosen (KAN-867).
              setBackToProposal(
                editing &&
                  byTime &&
                  (proposalChosen || (position?.rateSource !== 'typed' && value !== position?.labourCategoryId)),
              )
            }}
            required
            allowDeselect={false}
            searchable
            error={categories.isError ? t('serviceOrder.positionDialog.categoriesError') : missingText('category')}
          />
          {categories.isSuccess && categoryOptions.length === 0 && (
            // KAN-950: labour categories are kept under «Stundenansätze».
            <Text size="xs" c="dimmed">
              {t('serviceOrder.positionDialog.noCategories')}
              {mayAdminister && (
                <>
                  {' '}
                  <Anchor component={Link} to="/administration/workshop/labour-rates" size="xs">
                    {t('serviceOrder.positionDialog.openLabourRates')}
                  </Anchor>
                </>
              )}
            </Text>
          )}
          <Checkbox
            label={t('serviceOrder.positionDialog.byTime')}
            checked={byTime}
            disabled={editing}
            onChange={(e) => {
              setShowMissing(false)
              setByTime(e.currentTarget.checked)
              // KAN-851: a typed figure does not carry across this toggle — a rate per hour and a
              // fixed price are different amounts of money, so it no longer applies (Anto,
              // 2026-11-28: emptied on the switch, the advisor types the other one).
              setTyped(null)
            }}
          />
          <SimpleGrid cols={3} spacing="sm">
            <NumberInput
              {...hint(
                labourTimeLabel,
                unit === null
                  ? categoryId === null
                    ? t('serviceOrder.positionDialog.chooseCategoryFirst')
                    : proposal.isError
                      ? t('serviceOrder.positionDialog.proposalError')
                      : // KAN-851: the category is chosen; the unit arrives with the proposal.
                        undefined
                  : !byTime
                    ? t('serviceOrder.positionDialog.quantityHint')
                    : undefined,
              )}
              {...timeInput.field(missingText('time'))}
              min={0}
              decimalScale={2}
              decimalSeparator="."
              thousandSeparator="'"
              disabled={unit === null}
              required={byTime}
            />
            <ChfInput
              {...hint(
                byTime ? t('serviceOrder.positionDialog.rateNet') : t('serviceOrder.positionDialog.fixedNet'),
                byTime
                  ? t('serviceOrder.positionDialog.priceLeads')
                  : `${t('serviceOrder.positionDialog.fixedTyped')} ${t('serviceOrder.positionDialog.priceLeads')}`,
              )}
              value={netShown}
              onChange={typePrice('net')}
              min={0}
              error={missingText('price')}
            />
            <ChfInput
              {...hint(
                byTime ? t('serviceOrder.positionDialog.rateGross') : t('serviceOrder.positionDialog.fixedGross'),
                t('serviceOrder.positionDialog.grossPreview'),
              )}
              value={grossShown}
              onChange={typePrice('gross')}
              min={0}
            />
          </SimpleGrid>
          {unit === 'work_units' && workUnitsPerHour && (
            <Text size="xs" c="dimmed">
              {t('serviceOrder.positionDialog.workUnitsPerHour', { count: decimal(workUnitsPerHour) })}
            </Text>
          )}
          {editing && position?.time && (
            <Text size="xs" c="dimmed">
              {unitMoved && unitInForce
                ? t('serviceOrder.positionDialog.unitMoved', {
                    entry: t(`serviceOrder.unitName.${position.time.unit}`),
                    now: t(`serviceOrder.unitName.${unitInForce}`),
                  })
                : t('serviceOrder.positionDialog.keepsUnit', { unit: t(`serviceOrder.unitName.${position.time.unit}`) })}
            </Text>
          )}
          {proposalLine()}
          <Checkbox
            {...hint(
              t('serviceOrder.positionDialog.checkNeeded'),
              t(checkNeededHeld ? 'serviceOrder.positionDialog.checkNeededHeld' : 'serviceOrder.positionDialog.checkNeededHint'),
              { descriptionId: checkNeededHintId },
            )}
            checked={checkNeeded}
            disabled={checkNeededHeld}
            onChange={(e) => setCheckNeeded(e.currentTarget.checked)}
            data-testid="position-check-needed"
          />
        </Stack>
      )}
      {error !== null && (
        <RefusalAlert
          error={error}
          fallbackKey="serviceOrder.positionDialog.error"
          onReload={() => {
            onReload()
            onClose()
          }}
          onConfirmClocked={() => void submit(true)}
        />
      )}
    </FormDialog>
  )
}
