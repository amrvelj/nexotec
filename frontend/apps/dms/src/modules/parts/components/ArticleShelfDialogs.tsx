import { useEffect, useMemo, useState } from 'react'
import { Button, Group, Modal, Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog, NumberInput } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { fetchEveryPage } from '../../../api/fetchEveryPage'
import type { LocationList, PartsArticleRead, PartsSupplierRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { figureOf, type NumberEntry } from '../../../shared/numberEntry'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useOptionalNumberEntry } from '../../../shared/useOptionalNumberEntry'
import { decimalOrNull } from '../partsOptions'
import { ArticleRefusal } from './ArticleRefusal'

interface ShelfDialogProps {
  opened: boolean
  article: PartsArticleRead
  onClose: () => void
  onSaved: (article: PartsArticleRead) => void
  /** Reads the article again after a stale version; the dialog stays open on what stands. */
  onReload: () => void
}

/**
 * «Ins Lager nehmen» (KAN-963, T3; section 3.1, decision 93; module Parts, ADR-258): the article is
 * kept at one more location — a storage place (check 197), minimum and target, a preferred
 * supplier. Afterwards it is a stock article. Offered at the active locations it is not kept at
 * yet; «keep on the shelf» (PUT) adds to those it is kept at already.
 */
export function KeepOnShelfDialog({ opened, article, onClose, onSaved, onReload }: ShelfDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const locations = useQuery({
    queryKey: ['dealerships', dealershipId, 'locations', 'active'],
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations?active=true`),
    enabled: opened && dealershipId !== '',
  })
  // Every supplier, not the first page: a proposal is said «not among the suppliers» only when true.
  const suppliers = useQuery({
    queryKey: ['parts-suppliers', dealershipId, 'every'],
    queryFn: () => fetchEveryPage<PartsSupplierRead>(`/dealerships/${dealershipId}/parts/suppliers`),
    enabled: opened && dealershipId !== '',
  })
  const kept = useMemo(() => new Set(article.locations.filter((item) => item.shelf).map((item) => item.locationId)), [article])
  const free = (locations.data?.items ?? []).filter((item) => !kept.has(item.id))
  const supplierOptions = (suppliers.data?.items ?? []).filter((item) => item.isSupplier).map((item) => ({ value: item.contactId, label: item.name }))

  const [locationId, setLocationId] = useState<string | null>(null)
  const [storagePlace, setStoragePlace] = useState('')
  const [minimum, setMinimum] = useState<string | number>('')
  const [target, setTarget] = useState<string | number>('')
  // Proposed: the supplier of the article's one supplier number, as a new stock article does.
  const proposed = article.supplierNumbers.length === 1 ? article.supplierNumbers[0].supplierContactId : null
  const [supplierId, setSupplierId] = useState<string | null>(proposed)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const required = t('parts.dialog.required')
  const chosen = locationId ?? free[0]?.id ?? null
  // KAN-1797: a quantity in a unit without decimals is a whole one; a fraction stays as typed and is refused.
  const whole = !article.unitTakesDecimals
  const fraction = (entry: NumberEntry) => {
    const figure = figureOf(entry)
    return whole && figure !== '' && !Number.isInteger(figure) ? t('common.wholeNumber') : undefined
  }
  const missing = useMissingFields({
    locationId: chosen === null ? required : undefined,
    storagePlace: storagePlace.trim() === '' ? required : undefined,
    minimum: fraction(minimum),
    target: fraction(target),
  })
  const minimumInput = useOptionalNumberEntry(minimum, setMinimum, { whole })
  const targetInput = useOptionalNumberEntry(target, setTarget, { whole })

  useEffect(() => {
    if (!opened) return
    setLocationId(null)
    setStoragePlace('')
    setMinimum('')
    setTarget('')
    setSupplierId(proposed)
    setError(null)
    missing.reset()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, article.id])

  // A proposed supplier no longer listed (the role taken away) is neither shown nor sent.
  const supplierValue = supplierOptions.some((item) => item.value === supplierId) ? supplierId : null

  const submit = async () => {
    if (!missing.guard() || chosen === null) return
    setSubmitting(true)
    setError(null)
    try {
      onSaved(
        await api.put<PartsArticleRead>(
          `/dealerships/${dealershipId}/parts/articles/${article.id}/stock-keeping`,
          {
            locations: [
              {
                locationId: chosen,
                storagePlace: storagePlace.trim(),
                minimum: decimalOrNull(minimum),
                target: decimalOrNull(target),
                preferredSupplierContactId: supplierValue,
              },
            ],
          },
          { 'If-Match': String(article.version) },
        ),
      )
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  const everywhere = locations.isSuccess && free.length === 0
  // Nothing to keep it at — every active location has it, or the locations could not be read: a
  // notice saying why, with one button, not a form whose submit does nothing.
  if (opened && (everywhere || locations.isError)) {
    return (
      <Modal opened onClose={onClose} title={t('parts.shelf.keepTitle')}>
        <Stack gap="sm">
          {locations.isError ? (
            <ArticleRefusal error={locations.error} fallbackKey="parts.dialog.locationsError" onReload={() => void locations.refetch()} retry />
          ) : (
            <Text fz="sm">{t('parts.shelf.keptEverywhere')}</Text>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              {t('parts.shelf.close')}
            </Button>
          </Group>
        </Stack>
      </Modal>
    )
  }
  // The proposal from the article's supplier number, once the suppliers are read: said where it cannot be made.
  const proposalLost = proposed !== null && supplierId === proposed && suppliers.isSuccess && supplierValue === null
  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('parts.shelf.keepTitle')}
      onSubmit={submit}
      submitLabel={t('parts.articles.actions.keep')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <Stack gap="sm">
        <Text fz="sm">{t('parts.shelf.keepText', { number: article.number, name: article.name })}</Text>
        <Select
          label={t('parts.dialog.location')}
          required
          error={missing.error('locationId')}
          data={free.map((item) => ({ value: item.id, label: item.name }))}
          value={chosen}
          onChange={setLocationId}
          allowDeselect={false}
        />
        <SimpleGrid cols={2}>
          <TextInput
            label={t('parts.dialog.storagePlace')}
            required
            error={missing.error('storagePlace')}
            value={storagePlace}
            onChange={(e) => setStoragePlace(e.currentTarget.value)}
          />
          <Select
            label={t('parts.dialog.preferredSupplier')}
            placeholder="–"
            data={supplierOptions}
            value={supplierValue}
            onChange={setSupplierId}
            searchable
            clearable
          />
          <NumberInput label={t('parts.dialog.minimum')} {...minimumInput.field(missing.error('minimum'))} min={0} decimalScale={3} />
          <NumberInput label={t('parts.dialog.target')} {...targetInput.field(missing.error('target'))} min={0} decimalScale={3} />
        </SimpleGrid>
        {proposalLost && (
          <Text fz="xs" c="dimmed">
            {t('parts.shelf.proposalNotListed')}
          </Text>
        )}
        {error !== null && (
          <ArticleRefusal
            error={error}
            fallbackKey="parts.shelf.keepError"
            onReload={() => {
              setError(null)
              onReload()
            }}
          />
        )}
      </Stack>
    </FormDialog>
  )
}

const EVERYWHERE = 'everywhere'

/**
 * «Aus dem Lager nehmen» (KAN-963, T3; module Parts): the article is no longer kept at a location,
 * or at none. Kept nowhere, it is without stock keeping again; its storage place, minimum and
 * target there are gone. «Not while it has stock, holds or an open purchase» (decision 204)
 * arrives with those (KAN-965 on).
 */
export function TakeOffShelfDialog({ opened, article, onClose, onSaved, onReload }: ShelfDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const kept = article.locations.filter((item) => item.shelf)
  const [choice, setChoice] = useState<string>(EVERYWHERE)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (!opened) return
    setChoice(kept.length === 1 ? kept[0].locationId : EVERYWHERE)
    setError(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, article.id])

  const submit = async () => {
    setSubmitting(true)
    setError(null)
    const path = `/dealerships/${dealershipId}/parts/articles/${article.id}/stock-keeping`
    try {
      onSaved(
        await api.delete<PartsArticleRead>(choice === EVERYWHERE ? path : `${path}/${choice}`, { 'If-Match': String(article.version) }),
      )
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  const place = kept.find((item) => item.locationId === choice)
  const last = choice === EVERYWHERE || kept.length === 1
  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('parts.shelf.takeOffTitle')}
      onSubmit={submit}
      submitLabel={t('parts.articles.actions.takeOff')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      destructive
    >
      <Stack gap="sm">
        {kept.length > 1 && (
          <Select
            label={t('parts.dialog.location')}
            data={[
              { value: EVERYWHERE, label: t('parts.shelf.everywhere') },
              ...kept.map((item) => ({ value: item.locationId, label: item.locationName })),
            ]}
            value={choice}
            onChange={(value) => setChoice(value ?? EVERYWHERE)}
            allowDeselect={false}
          />
        )}
        <Text fz="sm">
          {place
            ? t('parts.shelf.takeOffText', { number: article.number, name: article.name, location: place.locationName, place: place.shelf?.storagePlace })
            : t('parts.shelf.takeOffAllText', { number: article.number, name: article.name })}
        </Text>
        {last && (
          <Text fz="sm" c="dimmed">
            {t('parts.shelf.withoutStockAfter')}
          </Text>
        )}
        {error !== null && (
          <ArticleRefusal
            error={error}
            fallbackKey="parts.shelf.takeOffError"
            onReload={() => {
              setError(null)
              onReload()
            }}
          />
        )}
      </Stack>
    </FormDialog>
  )
}
