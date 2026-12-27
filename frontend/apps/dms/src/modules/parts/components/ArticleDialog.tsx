import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Checkbox, Group, SegmentedControl, Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChfInput, FormDialog, NumberInput } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import { fetchEveryPage } from '../../../api/fetchEveryPage'
import type {
  DealershipRead,
  LocationList,
  PartsArticleCreate,
  PartsArticleGroupRead,
  PartsArticleLocationRead,
  PartsArticleRead,
  PartsArticleUpdate,
  PartsPriceEntryRead,
  PartsStockArticleCreate,
  PartsSupplierRead,
  PartsUnitRead,
  PriceEntry,
} from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { figureOf } from '../../../shared/numberEntry'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useOptionalNumberEntry } from '../../../shared/useOptionalNumberEntry'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { formatCurrencyChf, formatDate } from '../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { decimalOrNull, formatUnitPrice, otherSide, plainQuantity, priceToRappen } from '../partsOptions'

interface ArticleDialogProps {
  opened: boolean
  onClose: () => void
  onSaved: (article: PartsArticleRead) => void
  /** The article to change; absent, the dialog creates one. */
  article?: PartsArticleRead
}

type Kind = 'without_stock' | 'stock'
type Amount = string | number

interface Form {
  number: string
  name: string
  articleGroupId: string | null
  unitId: string | null
  kind: Kind
  manufacturer: string
  manufacturerNumber: string
  // The supplier whose article number this is — not the preferred supplier at a location.
  supplierContactId: string | null
  supplierNumber: string
  purchasePrice: Amount
  listPrice: Amount
  manualPrice: Amount
  // KAN-1268: the side each was typed on; null follows P7 at the location (its preset side).
  listPriceSide: PriceEntry | null
  manualPriceSide: PriceEntry | null
  minimum: Amount
  target: Amount
  storagePlace: string
  preferredSupplierContactId: string | null
  purchaseUnitName: string
  purchaseUnitContent: Amount
  inHouse: boolean
}

const blank = (value: Amount) => value === '' || value === null || value === undefined
const decimal = decimalOrNull
const text = (value: string): string | null => (value.trim() === '' ? null : value.trim())
/** The fields holding a figure: «12.50», 12.5 and «12.5» are one value there. */
const FIGURES: ReadonlySet<string> = new Set(['purchasePrice', 'listPrice', 'manualPrice', 'minimum', 'target', 'purchaseUnitContent'])
/** One spelling per value: a figure without trailing zeros; any other field as trimmed text, so a
 * storage place «3.10» is not «3.1». «» and null are the same. */
const canon = (key: string, value: Amount | boolean | null): string => {
  if (value === null || value === undefined || typeof value === 'boolean') return String(value ?? '')
  const written = String(value).trim()
  return FIGURES.has(key) && /^-?\d+(\.\d+)?$/.test(written) ? plainQuantity(written) : written
}

/** The article's own fields: one PATCH. */
const OWN = ['number', 'name', 'articleGroupId', 'unitId', 'manufacturer', 'manufacturerNumber', 'inHouse', 'purchaseUnitName', 'purchaseUnitContent'] as const
const PRICES = ['purchasePrice', 'listPrice', 'manualPrice'] as const
/** The two prices kept on P7's basis, each typed on a side the user chooses (KAN-1268). */
const SIDED = ['listPrice', 'manualPrice'] as const
type Sided = (typeof SIDED)[number]
const SIDE_OF = { listPrice: 'listPriceSide', manualPrice: 'manualPriceSide' } as const
const ENTERED_FIELD = { listPrice: 'listPriceEntered', manualPrice: 'manualPriceEntered' } as const
/** The shelf at the chosen location: «keep on the shelf» (PUT), only the fields changed. */
const SHELF = ['storagePlace', 'minimum', 'target', 'preferredSupplierContactId'] as const
const SHELF_API = { storagePlace: text, minimum: decimal, target: decimal, preferredSupplierContactId: (v: string | null) => v } as const

/** What the dialog shows for the chosen location of an article. */
const locationFields = (location: PartsArticleLocationRead | undefined) => ({
  purchasePrice: location?.purchase?.price ? priceToRappen(location.purchase.price.amount) : '',
  listPrice: location?.listPrice ? priceToRappen(location.listPrice.amount) : '',
  manualPrice: location?.manualPrice ? priceToRappen(location.manualPrice.amount) : '',
  // A stored price shows on the side it is kept on.
  listPriceSide: location?.listPrice?.entered ?? null,
  manualPriceSide: location?.manualPrice?.entered ?? null,
  minimum: location?.shelf?.minimum != null ? plainQuantity(location.shelf.minimum) : '',
  target: location?.shelf?.target != null ? plainQuantity(location.shelf.target) : '',
  storagePlace: location?.shelf?.storagePlace ?? '',
  preferredSupplierContactId: location?.shelf?.preferredSupplierContactId ?? null,
})

const fill = (article: PartsArticleRead | undefined, locationId: string | null): Form => {
  const supplier = article?.supplierNumbers.length === 1 ? article.supplierNumbers[0] : null
  return {
    number: article?.number ?? '',
    name: article?.name ?? '',
    articleGroupId: article?.articleGroupId ?? null,
    unitId: article?.unitId ?? null,
    kind: article?.kind ?? 'without_stock',
    manufacturer: article?.manufacturer ?? '',
    manufacturerNumber: article?.manufacturerNumber ?? '',
    supplierContactId: supplier?.supplierContactId ?? null,
    supplierNumber: supplier?.number ?? '',
    ...locationFields(article?.locations.find((item) => item.locationId === locationId)),
    purchaseUnitName: article?.purchaseUnitName ?? '',
    purchaseUnitContent: article?.purchaseUnitContent != null ? plainQuantity(article.purchaseUnitContent) : '',
    inHouse: article?.inHouse ?? false,
  }
}

/** The article's own fields were saved, its shelf was refused: said as such, the next save sends the shelf only. */
class ShelfNotSaved extends Error {
  readonly refusal: unknown
  constructor(refusal: unknown) {
    super('shelf not saved')
    this.refusal = refusal
  }
}

/**
 * T4 — the article dialog (KAN-963; slice 2, section 3.1): our number, the name, the article
 * group (a new article proposes the Betrieb's default, rulings 213 and 219), the unit, the kind,
 * manufacturer and number, a supplier with his article number, the prices at a location (kept net or
 * with VAT as P7 says there, ruling 189; each list price and price by hand typed on the side the
 * user chooses, preset to P7's, the other side previewed — KAN-1268), and for a stock article its storage place, minimum,
 * target and preferred supplier there (module Parts), the purchase unit, the tick «im Haus, wird
 * nicht bestellt» (ruling 192). A double is asked once (decision 94). Every refusal is said in its
 * sentence. Editing sends only what differs from what the dialog showed: the article's own fields
 * and prices in one PATCH, then the shelf through «keep on the shelf» with the version that answer
 * gave. A stored price shows to the Rappen, as T3 shows it, and is not sent unless changed.
 */
export function ArticleDialog({ opened, onClose, onSaved, article }: ArticleDialogProps) {
  const { t, i18n } = useTranslation()
  const { activeDealership, entitlements } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const base = `/dealerships/${dealershipId}/parts`
  const editing = article !== undefined
  const shelfModule = entitlements.includes('parts')
  const idempotency = useIdempotencyKey()

  const units = useQuery({
    queryKey: ['parts-admin', dealershipId, 'units', null],
    queryFn: () => api.get<{ items: PartsUnitRead[] }>(`${base}/units`),
    enabled: opened && dealershipId !== '',
  })
  const groups = useQuery({
    queryKey: ['parts-admin', dealershipId, 'article-groups', null],
    queryFn: () => api.get<{ items: PartsArticleGroupRead[] }>(`${base}/article-groups`),
    enabled: opened && dealershipId !== '',
  })
  const suppliers = useQuery({
    queryKey: ['parts-suppliers', dealershipId, 'every'],
    queryFn: () => fetchEveryPage<PartsSupplierRead>(`${base}/suppliers`),
    enabled: opened && dealershipId !== '',
  })
  const locations = useQuery({
    queryKey: ['dealerships', dealershipId, 'locations', 'active'],
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations?active=true`),
    enabled: opened && dealershipId !== '',
  })
  // KAN-1268: the Betrieb's VAT rate, for the preview of a price's other side.
  const dealership = useQuery({
    queryKey: ['dealership', dealershipId],
    queryFn: () => api.get<DealershipRead>(`/dealerships/${dealershipId}`),
    enabled: opened && dealershipId !== '',
  })
  const activeLocations = useMemo(() => locations.data?.items ?? [], [locations.data])
  const [locationId, setLocationId] = useState<string | null>(null)
  const effectiveLocationId = locationId ?? activeLocations[0]?.id ?? null
  // KAN-914: P7 at the location, through Parts' own read — the settings store is the Betriebs-Admin's.
  // Keyed under the store's area «parts», so a change on Verwaltung's page «Teile» reads it again.
  // Null until it has arrived: the server then keeps the price on the side in force.
  const priceEntry = useQuery({
    queryKey: ['dealerships', dealershipId, 'setting-areas', 'parts', 'price-entry', effectiveLocationId],
    queryFn: () =>
      api.get<PartsPriceEntryRead>(`${base}/price-entry${effectiveLocationId ? `?locationId=${effectiveLocationId}` : ''}`),
    enabled: opened && dealershipId !== '' && !locations.isPending,
  })
  const entered = priceEntry.data?.entered ?? null

  // `shown` is what the dialog showed (or what a save has since stored): a field is sent when it differs.
  const [form, setForm] = useState<Form>(() => fill(article, effectiveLocationId))
  const [shown, setShown] = useState<Form>(() => fill(article, effectiveLocationId))
  // The article as the last answer gave it: its own fields saved while its shelf was refused.
  const [partial, setPartial] = useState<PartsArticleRead | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [askDouble, setAskDouble] = useState(false)
  // KAN-868: a save with nothing changed says so and sends nothing.
  const [unchanged, setUnchanged] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((prev) => ({ ...prev, [key]: value }))
  const differs = (key: keyof Form) => canon(key, form[key]) !== canon(key, shown[key])
  // KAN-1268: the side a price is typed on — chosen, else P7's at the location — and whether that
  // price changed: its figure, or the side its figure is said to be on.
  const sideIn = (values: Form, key: Sided): PriceEntry | null => values[SIDE_OF[key]] ?? entered
  const priceChanged = (key: (typeof PRICES)[number]) =>
    differs(key) || (key !== 'purchasePrice' && !blank(form[key]) && sideIn(form, key) !== sideIn(shown, key))

  const current = partial ?? article
  const location = current?.locations.find((item) => item.locationId === effectiveLocationId)
  const stock = form.kind === 'stock'
  // A stock article's shelf is changed here where it is kept and the module Parts is on (ADR-258);
  // keeping it at another location is «Ins Lager nehmen», its own action.
  // Prices and the shelf are kept per location: none until the Betrieb's locations have arrived.
  const noLocation = locations.isSuccess && activeLocations.length === 0
  const showShelf = stock && effectiveLocationId !== null && (!editing || (shelfModule && location?.shelf != null))
  const supplierLocked = editing && article.supplierNumbers.length > 1

  // Mirrors of the server's shape checks (KAN-847): said beside the field, nothing sent.
  const required = t('parts.dialog.required')
  const unit = units.data?.items.find((item) => item.id === form.unitId)
  // KAN-1797: a quantity in a unit without decimals is a whole one. It stays as typed and is refused; here too,
  // for a figure typed before the unit was chosen.
  const whole = unit !== undefined && !unit.takesDecimals
  const fraction = (key: 'minimum' | 'target' | 'purchaseUnitContent') => {
    const figure = figureOf(form[key])
    return whole && figure !== '' && !Number.isInteger(figure) && (differs(key) || differs('unitId')) ? t('common.wholeNumber') : undefined
  }
  const missing = useMissingFields({
    number: form.number.trim() === '' ? required : undefined,
    name: form.name.trim() === '' ? required : undefined,
    articleGroupId: form.articleGroupId === null ? required : undefined,
    unitId: form.unitId === null ? required : undefined,
    storagePlace: showShelf && form.storagePlace.trim() === '' ? required : undefined,
    // A new stock article is kept at a location: there must be one.
    kind:
      !editing && stock && effectiveLocationId === null
        ? t(locations.isError ? 'parts.dialog.locationsError' : noLocation ? 'parts.dialog.noLocation' : 'parts.dialog.locationsLoading')
        : undefined,
    // A supplier's article number is the pair: one without the other would be dropped.
    supplierContactId: !supplierLocked && form.supplierContactId === null && form.supplierNumber.trim() !== '' ? required : undefined,
    supplierNumber: !supplierLocked && form.supplierContactId !== null && form.supplierNumber.trim() === '' ? required : undefined,
    minimum: showShelf ? fraction('minimum') : undefined,
    target: showShelf ? fraction('target') : undefined,
    purchaseUnitContent: fraction('purchaseUnitContent'),
  })
  const minimumInput = useOptionalNumberEntry(form.minimum, (value) => set('minimum', value), { whole })
  const targetInput = useOptionalNumberEntry(form.target, (value) => set('target', value), { whole })
  const contentInput = useOptionalNumberEntry(form.purchaseUnitContent, (value) => set('purchaseUnitContent', value), { whole })

  useEffect(() => {
    if (!opened) return
    setForm(fill(article, effectiveLocationId))
    setShown(fill(article, effectiveLocationId))
    setPartial(null)
    setError(null)
    setAskDouble(false)
    setUnchanged(false)
    missing.reset()
    idempotency.renew()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, article?.id, article?.version])

  // The prices and the shelf are the chosen location's: filled once the locations have arrived, and
  // again when another location is chosen (the article's own fields stay as typed).
  useEffect(() => {
    if (!opened || !current || effectiveLocationId === null) return
    const fields = locationFields(current.locations.find((item) => item.locationId === effectiveLocationId))
    setForm((prev) => ({ ...prev, ...fields }))
    setShown((prev) => ({ ...prev, ...fields }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, article?.id, article?.version, effectiveLocationId])

  // Rulings 213 and 219: a new article proposes the Betrieb's default article group.
  const defaultGroup = groups.data?.items.find((group) => group.isDefault)
  useEffect(() => {
    if (opened && !editing && form.articleGroupId === null && defaultGroup) set('articleGroupId', defaultGroup.id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, editing, defaultGroup?.id])

  // Check 153: a reader without «see purchase prices» gets no purchase block, and the field is not
  // offered. A new article has none to read: every role that writes articles holds the right (ruling 204).
  const seesPurchase = !editing || article.locations.length === 0 || article.locations.some((item) => item.purchase !== null)

  const priceBlock = () => {
    const prices: Record<string, string | null> = {}
    for (const key of PRICES) {
      if (key === 'purchasePrice' && !seesPurchase) continue
      if (editing ? priceChanged(key) : !blank(form[key])) prices[key] = decimal(form[key])
    }
    if (Object.keys(prices).length === 0 || effectiveLocationId === null) return []
    // Each price says the side it was typed on; the server keeps it on P7's side (KAN-1268).
    const sides: Record<string, PriceEntry> = {}
    for (const key of SIDED) {
      const side = sideIn(form, key)
      if (prices[key] != null && side) sides[ENTERED_FIELD[key]] = side
    }
    return [{ locationId: effectiveLocationId, ...prices, ...sides }]
  }
  const supplierNumbers = () =>
    form.supplierContactId && form.supplierNumber.trim()
      ? [{ supplierContactId: form.supplierContactId, number: form.supplierNumber.trim() }]
      : []

  const create = async (confirmDouble: boolean) => {
    const common: PartsArticleCreate = {
      number: form.number,
      name: form.name,
      articleGroupId: form.articleGroupId ?? '',
      unitId: form.unitId ?? '',
      manufacturer: text(form.manufacturer),
      manufacturerNumber: text(form.manufacturerNumber),
      inHouse: !stock && form.inHouse,
      purchaseUnitName: text(form.purchaseUnitName),
      purchaseUnitContent: decimal(form.purchaseUnitContent),
      supplierNumbers: supplierNumbers(),
      prices: priceBlock(),
      confirmDouble,
    }
    if (stock) {
      const shelf = {
        locationId: effectiveLocationId!,
        storagePlace: text(form.storagePlace),
        minimum: decimal(form.minimum),
        target: decimal(form.target),
        preferredSupplierContactId: form.preferredSupplierContactId,
      }
      const body: PartsStockArticleCreate = { ...common, locations: [shelf] }
      return api.post<PartsArticleRead>(`${base}/stock-articles`, body, idempotency.headers(body))
    }
    return api.post<PartsArticleRead>(`${base}/articles`, common, idempotency.headers(common))
  }

  const change = async (confirmDouble: boolean): Promise<PartsArticleRead | null> => {
    const was = current!
    const body: PartsArticleUpdate = { confirmDouble }
    if (differs('number')) body.number = form.number
    if (differs('name')) body.name = form.name
    if (differs('articleGroupId')) body.articleGroupId = form.articleGroupId
    if (differs('unitId')) body.unitId = form.unitId
    if (differs('manufacturer')) body.manufacturer = text(form.manufacturer)
    if (differs('manufacturerNumber')) body.manufacturerNumber = text(form.manufacturerNumber)
    if (differs('inHouse')) body.inHouse = form.inHouse
    if (differs('purchaseUnitName')) body.purchaseUnitName = text(form.purchaseUnitName)
    if (differs('purchaseUnitContent')) body.purchaseUnitContent = decimal(form.purchaseUnitContent)
    // More than one supplier number is shown, not edited here: the list is sent only where the dialog holds it whole.
    if (!supplierLocked && (differs('supplierContactId') || differs('supplierNumber'))) body.supplierNumbers = supplierNumbers()
    const prices = priceBlock()
    if (prices.length > 0) body.prices = prices
    const ownChanged = Object.keys(body).some((key) => key !== 'confirmDouble')
    const shelfBody: Record<string, string | null> = {}
    if (showShelf) {
      for (const key of SHELF) {
        if (differs(key)) shelfBody[key] = (SHELF_API[key] as (v: never) => string | null)(form[key] as never)
      }
    }
    const shelfChanged = Object.keys(shelfBody).length > 0
    if (!ownChanged && !shelfChanged) return null

    let saved = was
    if (ownChanged) {
      saved = await api.patch<PartsArticleRead>(`${base}/articles/${was.id}`, body, { 'If-Match': String(was.version) })
      // What was sent is stored: a shelf refused next leaves only the shelf to send again.
      setPartial(saved)
      setShown((prev) => ({ ...prev, ...Object.fromEntries([...OWN, ...PRICES, ...SIDED.map((key) => SIDE_OF[key]), 'supplierContactId', 'supplierNumber'].map((key) => [key, form[key as keyof Form]])) }))
    }
    if (shelfChanged) {
      try {
        saved = await api.put<PartsArticleRead>(
          `${base}/articles/${was.id}/stock-keeping`,
          { locations: [{ locationId: effectiveLocationId!, ...shelfBody }] },
          { 'If-Match': String(saved.version) },
        )
      } catch (err) {
        throw ownChanged ? new ShelfNotSaved(err) : err
      }
    }
    return saved
  }

  const submit = async (confirmDouble = false) => {
    if (!missing.guard()) return
    setSubmitting(true)
    setError(null)
    setUnchanged(false)
    try {
      const saved = editing ? await change(confirmDouble) : await create(confirmDouble)
      if (saved === null) {
        setUnchanged(true)
        return
      }
      idempotency.renew()
      onSaved(saved)
    } catch (err) {
      setError(err)
      // Decision 94: a double is asked once; the answer resends the request confirmed.
      setAskDouble(err instanceof ApiError && err.details?.reason === 'parts_article_double')
    } finally {
      setSubmitting(false)
    }
  }
  // Closed after the article's own fields were saved: the page learns the article as stored.
  const close = () => (partial ? onSaved(partial) : onClose())

  // T4's help line: the sales price a new line proposes. Worked out by the server only (ruling 69):
  // shown as stored while no price is changed, otherwise the rule it will follow.
  const pricesTouched = PRICES.some((key) => (editing ? priceChanged(key) : !blank(form[key])))
  const salesPriceLine = pricesTouched
    ? t('parts.dialog.salesPriceAfterSave')
    : location?.salesPrice
      ? t('parts.dialog.salesPriceFrom', {
          amount: formatUnitPrice(location.salesPrice.amount),
          entered: t(`parts.article.prices.entered.${location.salesPrice.entered}`),
          source: t(`parts.dialog.salesSource.${location.salesPrice.source}`),
          date: formatDate(location.salesPrice.since, toSwissLocale(i18n.language as SupportedLanguage)),
        })
      : seesPurchase
        ? // KAN-1077: the text names itself («Kein Preis: weder …»); wrapped in «Verkaufspreis: …» it read
          // two colons in a row.
          t('parts.article.prices.noSalesPrice')
        : null

  const supplierOptions = (suppliers.data?.items ?? []).filter((item) => item.isSupplier).map((item) => ({ value: item.contactId, label: item.name }))
  const options = (items: { id: string; name: string }[] | undefined) => (items ?? []).map((item) => ({ value: item.id, label: item.name }))

  return (
    <FormDialog
      opened={opened}
      onClose={close}
      title={t(editing ? 'parts.dialog.editTitle' : 'parts.dialog.newTitle')}
      onSubmit={() => submit(false)}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      size="lg"
    >
      <Stack gap="sm">
        <TextInput label={t('parts.dialog.number')} required error={missing.error('number')} value={form.number} onChange={(e) => set('number', e.currentTarget.value)} />
        <TextInput label={t('parts.dialog.name')} required error={missing.error('name')} value={form.name} onChange={(e) => set('name', e.currentTarget.value)} />
        <SimpleGrid cols={2}>
          <Select
            label={t('parts.dialog.articleGroup')}
            required
            error={missing.error('articleGroupId')}
            placeholder={t('parts.dialog.choose')}
            data={options(groups.data?.items)}
            value={form.articleGroupId}
            onChange={(value) => set('articleGroupId', value)}
            searchable
          />
          <Select
            label={t('parts.dialog.unit')}
            required
            error={missing.error('unitId')}
            placeholder={t('parts.dialog.choose')}
            data={options(units.data?.items)}
            value={form.unitId}
            onChange={(value) => set('unitId', value)}
          />
          <Select
            label={t('parts.dialog.kind')}
            data={[
              { value: 'without_stock', label: t('parts.article.kind.without_stock') },
              // A stock article is the module Parts' (ADR-258); keeping or ending it later is its own action.
              ...(shelfModule && !noLocation ? [{ value: 'stock', label: t('parts.article.kind.stock') }] : []),
            ]}
            value={form.kind}
            error={missing.error('kind')}
            onChange={(value) => set('kind', (value as Kind) ?? 'without_stock')}
            disabled={editing}
            allowDeselect={false}
          />
          <TextInput label={t('parts.dialog.manufacturer')} value={form.manufacturer} onChange={(e) => set('manufacturer', e.currentTarget.value)} />
          <TextInput
            label={t('parts.dialog.manufacturerNumber')}
            value={form.manufacturerNumber}
            onChange={(e) => set('manufacturerNumber', e.currentTarget.value)}
          />
          <Select
            label={t('parts.dialog.supplier')}
            placeholder="–"
            error={missing.error('supplierContactId')}
            data={supplierOptions}
            value={form.supplierContactId}
            onChange={(value) => {
              set('supplierContactId', value)
              // A new stock article proposes the supplier of its number as the preferred one at the location.
              if (!editing && value && form.preferredSupplierContactId === null) set('preferredSupplierContactId', value)
            }}
            searchable
            clearable
            disabled={supplierLocked}
          />
          <TextInput
            label={t('parts.dialog.supplierNumber')}
            error={missing.error('supplierNumber')}
            value={form.supplierNumber}
            onChange={(e) => set('supplierNumber', e.currentTarget.value)}
            disabled={supplierLocked}
          />
        </SimpleGrid>
        {supplierLocked && (
          <Text fz="xs" c="dimmed">
            {t('parts.dialog.severalSupplierNumbers')}
          </Text>
        )}

        <Text fz="xs" fw={600} c="dimmed" tt="uppercase">
          {t('parts.dialog.prices')}
        </Text>
        {activeLocations.length > 1 && (
          <Select
            label={t('parts.dialog.location')}
            data={activeLocations.map((item) => ({ value: item.id, label: item.name }))}
            value={effectiveLocationId}
            onChange={(value) => {
              // What was said concerned the location left; its figures are dropped with it.
              setLocationId(value)
              setError(null)
              setUnchanged(false)
            }}
            allowDeselect={false}
          />
        )}
        {effectiveLocationId !== null ? (
          <>
            <SimpleGrid cols={2}>
              {seesPurchase && (
                <ChfInput label={t('parts.dialog.purchasePrice')} value={form.purchasePrice} onChange={(value) => set('purchasePrice', value)} />
              )}
              {SIDED.map((key) => {
                const side = sideIn(form, key)
                const other = side && entered && side !== entered ? otherSide(form[key], side, dealership.data?.vatRate) : null
                return (
                  <Stack key={key} gap={4}>
                    <ChfInput
                      label={t(`parts.dialog.${key}`, { entered: side ? t(`parts.article.prices.entered.${side}`) : '…' })}
                      value={form[key]}
                      onChange={(value) => set(key, value)}
                    />
                    {side && (
                      <SegmentedControl
                        size="xs"
                        aria-label={t('parts.dialog.sideLabel', { price: t(`parts.dialog.${key}Name`) })}
                        data={(['net', 'gross'] as const).map((value) => ({ value, label: t(`parts.article.prices.entered.${value}`) }))}
                        value={side}
                        onChange={(value) => set(SIDE_OF[key], value as PriceEntry)}
                      />
                    )}
                    {other !== null && entered && (
                      <Text fz="xs" c="dimmed">
                        {t('parts.dialog.keptAs', { amount: formatCurrencyChf(other), entered: t(`parts.article.prices.entered.${entered}`) })}
                      </Text>
                    )}
                  </Stack>
                )
              })}
            </SimpleGrid>
            {salesPriceLine !== null && (
              <Text fz="xs" c="dimmed">
                {salesPriceLine}
              </Text>
            )}
          </>
        ) : locations.isError ? (
          // Said as what it is: the locations could not be read, not that there are none.
          <Text fz="xs" c="red">
            {apiRefusalText(t, locations.error, 'parts.dialog.locationsError')}
          </Text>
        ) : (
          noLocation && (
            <Text fz="xs" c="dimmed">
              {t('parts.dialog.noLocation')}
            </Text>
          )
        )}

        {stock && (
          <Text fz="xs" fw={600} c="dimmed" tt="uppercase">
            {t('parts.dialog.shelf')}
          </Text>
        )}
        {showShelf && (
          <SimpleGrid cols={2}>
            <NumberInput label={t('parts.dialog.minimum')} {...minimumInput.field(missing.error('minimum'))} min={0} decimalScale={3} />
            <NumberInput label={t('parts.dialog.target')} {...targetInput.field(missing.error('target'))} min={0} decimalScale={3} />
            <TextInput label={t('parts.dialog.storagePlace')} required error={missing.error('storagePlace')} value={form.storagePlace} onChange={(e) => set('storagePlace', e.currentTarget.value)} />
            <Select
              label={t('parts.dialog.preferredSupplier')}
              placeholder="–"
              data={supplierOptions}
              value={form.preferredSupplierContactId}
              onChange={(value) => set('preferredSupplierContactId', value)}
              searchable
              clearable
            />
          </SimpleGrid>
        )}
        {/* Without a location the price part above has said why already. */}
        {stock && !showShelf && effectiveLocationId !== null && (
          <Text fz="xs" c="dimmed">
            {t(shelfModule ? 'parts.dialog.notKeptHere' : 'parts.dialog.shelfNeedsParts')}
          </Text>
        )}
        <SimpleGrid cols={2}>
          <TextInput label={t('parts.dialog.purchaseUnitName')} value={form.purchaseUnitName} onChange={(e) => set('purchaseUnitName', e.currentTarget.value)} />
          <NumberInput
            label={t('parts.dialog.purchaseUnitContent')}
            {...contentInput.field(missing.error('purchaseUnitContent'))}
            min={0}
            decimalScale={3}
          />
        </SimpleGrid>
        {!stock && (
          <Checkbox label={t('parts.dialog.inHouse')} checked={form.inHouse} onChange={(e) => set('inHouse', e.currentTarget.checked)} />
        )}

        {unchanged && (
          <Text fz="sm" c="dimmed">
            {t('common.noChanges')}
          </Text>
        )}
        {error !== null && (
          <Alert color={askDouble ? 'yellow' : 'red'}>
            <Stack gap="xs">
              <span>
                {error instanceof ShelfNotSaved
                  ? `${t('parts.dialog.shelfNotSaved')} ${apiRefusalText(t, error.refusal, 'parts.dialog.error')}`
                  : apiRefusalText(t, error, 'parts.dialog.error')}
              </span>
              {askDouble && (
                <Group>
                  <Button size="xs" onClick={() => submit(true)} loading={submitting}>
                    {t('parts.dialog.saveAnyway')}
                  </Button>
                </Group>
              )}
            </Stack>
          </Alert>
        )}
      </Stack>
    </FormDialog>
  )
}
