import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Checkbox, Group, NumberInput, Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChfInput, FormDialog } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import type {
  LocationList,
  PartsArticleCreate,
  PartsArticleGroupRead,
  PartsArticleRead,
  PartsArticleUpdate,
  PartsStockArticleCreate,
  PartsSupplierPage,
  PartsUnitRead,
} from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useIdempotencyKey } from '../../../hooks/useIdempotencyKey'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useSettingArea } from '../../../components/settings/useSettings'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { pricesEnteredAt } from '../partsOptions'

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
  supplierContactId: string | null
  supplierNumber: string
  purchasePrice: Amount
  listPrice: Amount
  manualPrice: Amount
  minimum: Amount
  target: Amount
  storagePlace: string
  purchaseUnitName: string
  purchaseUnitContent: Amount
  inHouse: boolean
}

const blank = (value: Amount) => value === '' || value === null || value === undefined
/** A decimal for the API as a string (ADR-217), never a JSON number; empty is none. */
const decimal = (value: Amount): string | null => (blank(value) ? null : String(value))
const text = (value: string): string | null => (value.trim() === '' ? null : value.trim())

/**
 * T4 — the article dialog (KAN-963; slice 2, section 3.1): our number, the name, the article
 * group (a new article proposes the Betrieb's default, rulings 213 and 219), the unit, the kind,
 * manufacturer and number, a supplier with his article number, the prices at a location (net or
 * with VAT as P7 says there, ruling 189), and for a stock article its storage place, minimum and
 * target there (module Parts), the purchase unit, the tick «im Haus, wird nicht bestellt»
 * (ruling 192). A double is asked once (decision 94). Every refusal is said in its sentence.
 * Editing names only what changed; a stock article's shelf is changed through «keep on the
 * shelf» after the article's own fields, each with the version the previous answer gave.
 */
export function ArticleDialog({ opened, onClose, onSaved, article }: ArticleDialogProps) {
  const { t } = useTranslation()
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
    queryKey: ['parts-suppliers', dealershipId, 'choose'],
    queryFn: () => api.get<PartsSupplierPage>(`${base}/suppliers?limit=100`),
    enabled: opened && dealershipId !== '',
  })
  const locations = useQuery({
    queryKey: ['dealerships', dealershipId, 'locations', 'active'],
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations?active=true`),
    enabled: opened && dealershipId !== '',
  })
  const partsSettings = useSettingArea(opened ? dealershipId : '', 'parts')
  const activeLocations = useMemo(() => locations.data?.items ?? [], [locations.data])
  const [locationId, setLocationId] = useState<string | null>(null)
  const effectiveLocationId = locationId ?? activeLocations[0]?.id ?? null
  const entered = pricesEnteredAt(partsSettings.data, effectiveLocationId)

  const initial = (): Form => {
    const location = article?.locations.find((item) => item.locationId === effectiveLocationId)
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
      purchasePrice: location?.purchase?.price?.amount ?? '',
      listPrice: location?.listPrice?.amount ?? '',
      manualPrice: location?.manualPrice?.amount ?? '',
      minimum: location?.shelf?.minimum ?? '',
      target: location?.shelf?.target ?? '',
      storagePlace: location?.shelf?.storagePlace ?? '',
      purchaseUnitName: article?.purchaseUnitName ?? '',
      purchaseUnitContent: article?.purchaseUnitContent ?? '',
      inHouse: article?.inHouse ?? false,
    }
  }
  const [form, setForm] = useState<Form>(initial)
  const [error, setError] = useState<unknown>(null)
  const [askDouble, setAskDouble] = useState(false)
  // KAN-868: a save with nothing changed says so and sends nothing.
  const [unchanged, setUnchanged] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((prev) => ({ ...prev, [key]: value }))
  // Mirrors of the server's shape checks (KAN-847): said beside the field, nothing sent.
  const required = t('parts.dialog.required')
  const missing = useMissingFields({
    number: form.number.trim() === '' ? required : undefined,
    name: form.name.trim() === '' ? required : undefined,
    articleGroupId: form.articleGroupId === null ? required : undefined,
    unitId: form.unitId === null ? required : undefined,
    storagePlace: form.kind === 'stock' && form.storagePlace.trim() === '' ? required : undefined,
  })

  useEffect(() => {
    if (!opened) return
    setForm(initial())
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
    if (!opened || !article || effectiveLocationId === null) return
    const location = article.locations.find((item) => item.locationId === effectiveLocationId)
    setForm((prev) => ({
      ...prev,
      purchasePrice: location?.purchase?.price?.amount ?? '',
      listPrice: location?.listPrice?.amount ?? '',
      manualPrice: location?.manualPrice?.amount ?? '',
      minimum: location?.shelf?.minimum ?? '',
      target: location?.shelf?.target ?? '',
      storagePlace: location?.shelf?.storagePlace ?? '',
      supplierContactId: location?.shelf?.preferredSupplierContactId ?? prev.supplierContactId,
    }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, article?.id, article?.version, effectiveLocationId])

  // Rulings 213 and 219: a new article proposes the Betrieb's default article group.
  const defaultGroup = groups.data?.items.find((group) => group.isDefault)
  useEffect(() => {
    if (opened && !editing && form.articleGroupId === null && defaultGroup) set('articleGroupId', defaultGroup.id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, editing, defaultGroup?.id])

  const unit = units.data?.items.find((item) => item.id === form.unitId)
  const stock = form.kind === 'stock'
  // A reader without «see purchase prices» gets no purchase block: the field is not offered (check 153).
  const seesPurchase = !editing || article.locations.length === 0 || article.locations.some((item) => item.purchase !== null)

  const priceBlock = () => {
    const prices: Record<string, string | null> = {}
    const before = article?.locations.find((item) => item.locationId === effectiveLocationId)
    const changed = (now: Amount, was: string | undefined | null) => decimal(now) !== (was ?? null) && !(blank(now) && !was)
    if (seesPurchase && changed(form.purchasePrice, before?.purchase?.price?.amount)) prices.purchasePrice = decimal(form.purchasePrice)
    if (changed(form.listPrice, before?.listPrice?.amount)) prices.listPrice = decimal(form.listPrice)
    if (changed(form.manualPrice, before?.manualPrice?.amount)) prices.manualPrice = decimal(form.manualPrice)
    if (Object.keys(prices).length === 0 || effectiveLocationId === null) return []
    const needsBasis = 'listPrice' in prices || 'manualPrice' in prices
    return [{ locationId: effectiveLocationId, ...prices, ...(needsBasis && entered ? { entered } : {}) }]
  }
  const supplierNumbers = () =>
    form.supplierContactId && form.supplierNumber.trim()
      ? [{ supplierContactId: form.supplierContactId, number: form.supplierNumber.trim() }]
      : []
  const shelf = () => ({
    locationId: effectiveLocationId!,
    storagePlace: text(form.storagePlace),
    minimum: decimal(form.minimum),
    target: decimal(form.target),
    preferredSupplierContactId: form.supplierContactId,
  })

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
      const body: PartsStockArticleCreate = { ...common, locations: [shelf()] }
      return api.post<PartsArticleRead>(`${base}/stock-articles`, body, idempotency.headers(body))
    }
    return api.post<PartsArticleRead>(`${base}/articles`, common, idempotency.headers(common))
  }

  const change = async (confirmDouble: boolean): Promise<PartsArticleRead | null> => {
    const was = article!
    const body: PartsArticleUpdate = { confirmDouble }
    if (form.number !== was.number) body.number = form.number
    if (form.name !== was.name) body.name = form.name
    if (form.articleGroupId !== was.articleGroupId) body.articleGroupId = form.articleGroupId
    if (form.unitId !== was.unitId) body.unitId = form.unitId
    if (text(form.manufacturer) !== was.manufacturer) body.manufacturer = text(form.manufacturer)
    if (text(form.manufacturerNumber) !== was.manufacturerNumber) body.manufacturerNumber = text(form.manufacturerNumber)
    if (form.inHouse !== was.inHouse) body.inHouse = form.inHouse
    if (text(form.purchaseUnitName) !== was.purchaseUnitName) body.purchaseUnitName = text(form.purchaseUnitName)
    if (decimal(form.purchaseUnitContent) !== was.purchaseUnitContent) body.purchaseUnitContent = decimal(form.purchaseUnitContent)
    // More than one supplier number is shown, not edited here: the list is sent only where the dialog holds it whole.
    if (was.supplierNumbers.length <= 1) {
      const now = supplierNumbers()
      const before = was.supplierNumbers.map((item) => ({ supplierContactId: item.supplierContactId, number: item.number }))
      if (JSON.stringify(now) !== JSON.stringify(before)) body.supplierNumbers = now
    }
    const prices = priceBlock()
    if (prices.length > 0) body.prices = prices
    // Nothing of the article's own changed (only its shelf, say): no request for it.
    const ownChanged = Object.keys(body).some((key) => key !== 'confirmDouble')
    let saved = ownChanged
      ? await api.patch<PartsArticleRead>(`${base}/articles/${was.id}`, body, { 'If-Match': String(was.version) })
      : was
    const location = was.locations.find((item) => item.locationId === effectiveLocationId)
    const now = shelf()
    const shelfChanged =
      stock &&
      location?.shelf != null &&
      (now.storagePlace !== location.shelf.storagePlace ||
        now.minimum !== location.shelf.minimum ||
        now.target !== location.shelf.target ||
        now.preferredSupplierContactId !== location.shelf.preferredSupplierContactId)
    if (!ownChanged && !shelfChanged) return null
    if (shelfChanged) {
      saved = await api.put<PartsArticleRead>(
        `${base}/articles/${was.id}/stock-keeping`,
        { locations: [now] },
        { 'If-Match': String(saved.version) },
      )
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

  const options = (items: { id: string; name: string }[] | undefined) => (items ?? []).map((item) => ({ value: item.id, label: item.name }))

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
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
              ...(shelfModule ? [{ value: 'stock', label: t('parts.article.kind.stock') }] : []),
            ]}
            value={form.kind}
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
            label={t(stock ? 'parts.dialog.preferredSupplier' : 'parts.dialog.supplier')}
            placeholder="–"
            data={(suppliers.data?.items ?? []).filter((item) => item.isSupplier).map((item) => ({ value: item.contactId, label: item.name }))}
            value={form.supplierContactId}
            onChange={(value) => set('supplierContactId', value)}
            searchable
            clearable
            disabled={editing && article.supplierNumbers.length > 1}
          />
          <TextInput
            label={t('parts.dialog.supplierNumber')}
            value={form.supplierNumber}
            onChange={(e) => set('supplierNumber', e.currentTarget.value)}
            disabled={editing && article.supplierNumbers.length > 1}
          />
        </SimpleGrid>
        {editing && article.supplierNumbers.length > 1 && (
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
            onChange={(value) => setLocationId(value)}
            allowDeselect={false}
          />
        )}
        <SimpleGrid cols={2}>
          {seesPurchase && (
            <ChfInput label={t('parts.dialog.purchasePrice')} value={form.purchasePrice} onChange={(value) => set('purchasePrice', value)} />
          )}
          <ChfInput
            label={t('parts.dialog.listPrice', { entered: entered ? t(`parts.article.prices.entered.${entered}`) : '…' })}
            value={form.listPrice}
            onChange={(value) => set('listPrice', value)}
          />
          <ChfInput
            label={t('parts.dialog.manualPrice', { entered: entered ? t(`parts.article.prices.entered.${entered}`) : '…' })}
            value={form.manualPrice}
            onChange={(value) => set('manualPrice', value)}
          />
        </SimpleGrid>
        {!entered && (
          <Text fz="xs" c="dimmed">
            {t('parts.dialog.basisNotSet')}
          </Text>
        )}

        {stock && (
          <>
            <Text fz="xs" fw={600} c="dimmed" tt="uppercase">
              {t('parts.dialog.shelf')}
            </Text>
            <SimpleGrid cols={2}>
              <NumberInput label={t('parts.dialog.minimum')} value={form.minimum} onChange={(value) => set('minimum', value)} min={0} decimalScale={unit?.takesDecimals ? 3 : 0} />
              <NumberInput label={t('parts.dialog.target')} value={form.target} onChange={(value) => set('target', value)} min={0} decimalScale={unit?.takesDecimals ? 3 : 0} />
              <TextInput label={t('parts.dialog.storagePlace')} required error={missing.error('storagePlace')} value={form.storagePlace} onChange={(e) => set('storagePlace', e.currentTarget.value)} />
            </SimpleGrid>
          </>
        )}
        <SimpleGrid cols={2}>
          <TextInput label={t('parts.dialog.purchaseUnitName')} value={form.purchaseUnitName} onChange={(e) => set('purchaseUnitName', e.currentTarget.value)} />
          <NumberInput
            label={t('parts.dialog.purchaseUnitContent')}
            value={form.purchaseUnitContent}
            onChange={(value) => set('purchaseUnitContent', value)}
            min={0}
            decimalScale={unit?.takesDecimals ? 3 : 0}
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
              <span>{apiRefusalText(t, error, 'parts.dialog.error')}</span>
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
