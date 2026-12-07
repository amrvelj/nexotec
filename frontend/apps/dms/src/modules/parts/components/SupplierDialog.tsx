import { useEffect, useState } from 'react'
import { NumberInput, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsSupplierRead, PartsSupplierUpdate } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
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

  useEffect(() => {
    if (!opened) return
    setForm(fill(supplier))
    setError(null)
    setUnchanged(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, supplier.contactId, supplier.version])

  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((prev) => ({ ...prev, [key]: value }))
  const was = fill(supplier)

  const submit = async () => {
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
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  const text = (key: TextKey, label: string, type?: string) => (
    <TextInput label={label} type={type} value={form[key]} onChange={(e) => set(key, e.currentTarget.value)} />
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
          {/* Whole days, 1 to 3650: what the server allows; a figure outside it is refused there with its reason. */}
          <NumberInput
            label={t('parts.supplier.returnDays')}
            value={form.returnDays}
            onChange={(value) => set('returnDays', value)}
            clampBehavior="none"
            allowDecimal={false}
          />
          <NumberInput
            label={t('parts.supplier.oldPartsReturnDays')}
            value={form.oldPartsReturnDays}
            onChange={(value) => set('oldPartsReturnDays', value)}
            clampBehavior="none"
            allowDecimal={false}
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
