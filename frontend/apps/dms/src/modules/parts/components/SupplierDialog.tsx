import { useEffect, useState } from 'react'
import { SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog, NumberInput } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import type { PartsSupplierRead, PartsSupplierUpdate } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useOptionalNumberEntry } from '../../../shared/useOptionalNumberEntry'
import { useMissingFields } from '../../../shared/useMissingFields'
import { refusedField } from '../../../shared/apiRefusal'
import { ArticleRefusal } from './ArticleRefusal'

interface SupplierDialogProps {
  opened: boolean
  supplier: PartsSupplierRead
  onClose: () => void
  onSaved: (supplier: PartsSupplierRead) => void
  /** Reads the supplier again after a stale version. */
  onReload: () => void
}

type TextKey = 'accountNumber' | 'shopUrl' | 'orderEmail' | 'deliveryTimes' | 'orderCutoff'
type DaysKey = 'returnDays' | 'oldPartsReturnDays'
const TEXT_KEYS: TextKey[] = ['accountNumber', 'shopUrl', 'orderEmail', 'deliveryTimes', 'orderCutoff']
const FIELD_ERRORS = ['shopUrl', 'orderEmail', 'returnDays', 'oldPartsReturnDays'] as const
const DAYS_KEYS: DaysKey[] = ['returnDays', 'oldPartsReturnDays']

interface Form {
  accountNumber: string
  shopUrl: string
  orderEmail: string
  deliveryTimes: string
  orderCutoff: string
  returnDays: string | number
  oldPartsReturnDays: string | number
}

/** Mirrors of the server's checks (`schemas/supplier.py`), said beside the field (KAN-847). */
const shopAddressFits = (value: string) => {
  if (value.trim() === '') return true
  try {
    const url = new URL(value.trim())
    return /^https?:$/.test(url.protocol) && url.hostname !== '' && url.username === '' && url.password === '' && !/\s/.test(value.trim())
  } catch {
    return false
  }
}
const emailFits = (value: string) => value.trim() === '' || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim())
/** The server's bounds of a period in days (`app/parts/models/supplier.py`, `PERIOD_DAYS_MAXIMUM`). */
const PERIOD_DAYS_MINIMUM = 1
const PERIOD_DAYS_MAXIMUM = 3650
const daysFit = (value: string | number) =>
  value === '' || (Number.isInteger(Number(value)) && Number(value) >= PERIOD_DAYS_MINIMUM && Number(value) <= PERIOD_DAYS_MAXIMUM)
/** The API's field (camelCase or snake_case in a 422's location) → the dialog's. */
const FIELD_OF: Record<string, keyof Form> = {
  shopUrl: 'shopUrl',
  shop_url: 'shopUrl',
  orderEmail: 'orderEmail',
  order_email: 'orderEmail',
  returnDays: 'returnDays',
  return_days: 'returnDays',
  oldPartsReturnDays: 'oldPartsReturnDays',
  old_parts_return_days: 'oldPartsReturnDays',
}

const fill = (supplier: PartsSupplierRead): Form => ({
  accountNumber: supplier.accountNumber ?? '',
  shopUrl: supplier.shopUrl ?? '',
  orderEmail: supplier.orderEmail ?? '',
  deliveryTimes: supplier.deliveryTimes ?? '',
  orderCutoff: supplier.orderCutoff ?? '',
  returnDays: supplier.returnDays ?? '',
  oldPartsReturnDays: supplier.oldPartsReturnDays ?? '',
})

/**
 * What Parts keeps about a supplier (KAN-963, T15; section 3.2, ruling 204): our customer number
 * there, the shop's address, the e-mail for orders, the usual delivery times, «order by», the
 * return period and the period for old parts. Only what changed is sent, with the version shown
 * (0 while Parts keeps nothing yet: the first save makes the row). A save with nothing changed
 * says so; a refusal is said in its sentence.
 */
export function SupplierDialog({ opened, supplier, onClose, onSaved, onReload }: SupplierDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const [form, setForm] = useState<Form>(() => fill(supplier))
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [unchanged, setUnchanged] = useState(false)
  // A field the server refused as malformed (a schema 422): said beside it, as the mirrors are.
  const [refused, setRefused] = useState<keyof Form | null>(null)

  useEffect(() => {
    if (!opened) return
    setForm(fill(supplier))
    setError(null)
    setUnchanged(false)
    setRefused(null)
    missing.reset()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, supplier.contactId, supplier.version])

  const set = <K extends keyof Form>(key: K, value: Form[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }))
    if (refused === key) setRefused(null)
  }
  const returnDaysInput = useOptionalNumberEntry(form.returnDays, (value) => set('returnDays', value), { whole: true })
  const oldPartsReturnDaysInput = useOptionalNumberEntry(form.oldPartsReturnDays, (value) => set('oldPartsReturnDays', value), { whole: true })
  const was = fill(supplier)
  const days = t('parts.supplier.invalid.days', { max: PERIOD_DAYS_MAXIMUM })
  const MESSAGE: Record<(typeof FIELD_ERRORS)[number], string> = {
    shopUrl: t('parts.supplier.invalid.shopUrl'),
    orderEmail: t('parts.supplier.invalid.orderEmail'),
    returnDays: days,
    oldPartsReturnDays: days,
  }
  const missing = useMissingFields({
    shopUrl: shopAddressFits(form.shopUrl) ? undefined : MESSAGE.shopUrl,
    orderEmail: emailFits(form.orderEmail) ? undefined : MESSAGE.orderEmail,
    returnDays: daysFit(form.returnDays) ? undefined : days,
    oldPartsReturnDays: daysFit(form.oldPartsReturnDays) ? undefined : days,
  })
  // The mirror's sentence beside the field, or the same sentence for a field the server refused.
  const errorOf = (key: (typeof FIELD_ERRORS)[number]) => (refused === key ? MESSAGE[key] : missing.error(key))

  const submit = async () => {
    if (!missing.guard()) return
    const body: PartsSupplierUpdate = {}
    for (const key of TEXT_KEYS) {
      if (form[key].trim() !== was[key].trim()) body[key] = form[key].trim() === '' ? null : form[key].trim()
    }
    for (const key of DAYS_KEYS) {
      if (String(form[key]) !== String(was[key])) body[key] = form[key] === '' ? null : Number(form[key])
    }
    setError(null)
    setUnchanged(false)
    if (Object.keys(body).length === 0) {
      setUnchanged(true)
      return
    }
    setSubmitting(true)
    try {
      onSaved(
        await api.patch<PartsSupplierRead>(`/dealerships/${activeDealership?.id ?? ''}/parts/suppliers/${supplier.contactId}`, body, {
          'If-Match': String(supplier.version),
        }),
      )
    } catch (err) {
      const field = err instanceof ApiError && err.status === 422 ? FIELD_OF[refusedField(err) ?? ''] : undefined
      if (field) {
        setRefused(field)
      } else {
        setError(err)
      }
    } finally {
      setSubmitting(false)
    }
  }

  const fieldError = (key: keyof Form) =>
    (FIELD_ERRORS as readonly string[]).includes(key) ? errorOf(key as (typeof FIELD_ERRORS)[number]) : undefined
  const text = (key: TextKey, label: string, type?: string) => (
    <TextInput label={label} type={type} error={fieldError(key)} value={form[key]} onChange={(e) => set(key, e.currentTarget.value)} />
  )
  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('parts.supplier.editTitle', { name: supplier.name })}
      onSubmit={submit}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      size="lg"
    >
      <Stack gap="sm">
        <SimpleGrid cols={2}>
          {text('accountNumber', t('parts.supplier.accountNumber'))}
          {text('shopUrl', t('parts.supplier.shopUrl'), 'url')}
          {text('orderEmail', t('parts.supplier.orderEmail'), 'email')}
          {text('deliveryTimes', t('parts.supplier.deliveryTimes'))}
          {text('orderCutoff', t('parts.supplier.orderCutoff'))}
          {/* Whole days, 1 to 3650: what the server allows. A figure outside is refused at the field, which
              names the bounds once it is left (KAN-1714, KAN-1810); the dialog then sends nothing. */}
          <NumberInput
            label={t('parts.supplier.returnDays')}
            min={PERIOD_DAYS_MINIMUM}
            max={PERIOD_DAYS_MAXIMUM}
            {...returnDaysInput.field(errorOf('returnDays'))}
          />
          <NumberInput
            label={t('parts.supplier.oldPartsReturnDays')}
            min={PERIOD_DAYS_MINIMUM}
            max={PERIOD_DAYS_MAXIMUM}
            {...oldPartsReturnDaysInput.field(errorOf('oldPartsReturnDays'))}
          />
        </SimpleGrid>
        {unchanged && (
          <Text fz="sm" c="dimmed">
            {t('common.noChanges')}
          </Text>
        )}
        {error !== null && (
          <ArticleRefusal
            error={error}
            fallbackKey="parts.supplier.saveError"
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
