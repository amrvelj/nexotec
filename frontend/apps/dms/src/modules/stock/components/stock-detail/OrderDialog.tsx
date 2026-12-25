import { useEffect, useState } from 'react'
import { Alert, Button, Group, Modal, Stack, Text, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog, Picker, type PickerRow } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { ContactPage, ContactRead, StockItemOrderUpdate } from '../../../../api/types'
import { orderKnown, type OrderedCar } from './useCarOrder'
import { ContactCreateDialog } from '../../../contact'
import { apiRefusalText } from '../../../../utils/apiRefusal'
import { useFieldHint } from '../../../../hooks/useFieldHint'
import { sellerRolesForType, supplierLabel } from './supplierContact'

interface OrderDialogProps {
  opened: boolean
  onClose: () => void
  order: OrderedCar
  /** Sends what changed (`PATCH …/order`); a rejection is said in the dialog, which stays open. */
  onSave: (change: StockItemOrderUpdate) => Promise<void>
}

/**
 * KAN-1265 PR 9a-2 (Anto, 24.12.2026, ruling e): «Bestellung erfassen» — whom the dealer ordered a car
 * not yet bought from, when, and the delivery date, which the screens show as its calendar week (ruling
 * b). The supplier is picked from the contacts or created inline as the car page's purchase does it (the
 * create presets «Lieferant» for a business, as there; the order itself needs no role and gives none). Only what changed is sent; a field emptied is sent as null, which
 * clears it. No date is checked against another (ruling g). A save that changes nothing says
 * «Keine Änderungen» and sends nothing (KAN-868).
 */
export function OrderDialog({ opened, onClose, order, onSave }: OrderDialogProps) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const [supplier, setSupplier] = useState<{ id: string; label: string } | null>(null)
  const [orderDate, setOrderDate] = useState('')
  const [expectedDelivery, setExpectedDelivery] = useState('')
  const [pickerOpen, setPickerOpen] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [unchanged, setUnchanged] = useState(false)
  const search = useQuery({
    queryKey: ['contact-search', debouncedQuery],
    queryFn: () => api.get<ContactPage>(`/contacts?q=${encodeURIComponent(debouncedQuery)}&limit=10`),
    enabled: pickerOpen && debouncedQuery.length > 0,
  })

  // Each opening starts from the order as the car carries it.
  useEffect(() => {
    if (!opened) return
    setSupplier(order.orderedFromContactId ? { id: order.orderedFromContactId, label: order.orderedFromLabel ?? '—' } : null)
    setOrderDate(order.orderDate ?? '')
    setExpectedDelivery(order.expectedDelivery ?? '')
    setError(null)
    setUnchanged(false)
    // The order is read once per opening; a re-read while open keeps what is typed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened])

  const pick = (contact: ContactRead) => {
    setSupplier({ id: contact.id, label: supplierLabel(contact) })
    setUnchanged(false)
  }

  const submit = async () => {
    const change: StockItemOrderUpdate = {}
    const supplierId = supplier?.id ?? null
    if (supplierId !== (order.orderedFromContactId ?? null)) change.orderedFromContactId = supplierId
    if ((orderDate || null) !== (order.orderDate ?? null)) change.orderDate = orderDate || null
    if ((expectedDelivery || null) !== (order.expectedDelivery ?? null)) change.expectedDelivery = expectedDelivery || null
    if (Object.keys(change).length === 0) {
      setUnchanged(true)
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await onSave(change)
      onClose()
    } catch (err) {
      setError(apiRefusalText(t, err, 'stockDetail.order.error'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <>
      <FormDialog
        opened={opened}
        onClose={onClose}
        title={t(orderKnown(order) ? 'stockDetail.order.change' : 'stockDetail.order.record')}
        onSubmit={submit}
        submitLabel={t('stockDetail.order.submit')}
        cancelLabel={t('common.cancel')}
        submitting={submitting}
      >
        <Stack gap="md">
          <Stack gap={4}>
            <Text size="sm" fw={500}>
              {t('stockDetail.order.fields.orderedFrom')}
            </Text>
            {supplier ? (
              <Group gap="xs">
                <Text size="sm" data-testid="order-supplier">
                  {supplier.label}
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
              </Group>
            )}
          </Stack>
          <TextInput
            type="date"
            label={t('stockDetail.order.fields.orderDate')}
            value={orderDate}
            onChange={(e) => setOrderDate(e.currentTarget.value)}
          />
          <TextInput
            type="date"
            {...hint(t('stockDetail.order.fields.expectedDelivery'), t('stockDetail.order.fields.expectedDeliveryHint'))}
            value={expectedDelivery}
            onChange={(e) => setExpectedDelivery(e.currentTarget.value)}
          />
          {unchanged && (
            <Text fz="sm" c="dimmed">
              {t('common.noChanges')}
            </Text>
          )}
          {error && (
            <Alert color="red" role="alert">
              {error}
            </Alert>
          )}
        </Stack>
      </FormDialog>
      <Modal opened={pickerOpen} onClose={() => setPickerOpen(false)} title={t('stockDetail.purchase.supplier.search')}>
        <Picker
          rows={(search.data?.items ?? []).map(
            (c: ContactRead): PickerRow => ({ id: c.id, identifier: c.contactNumber, label: supplierLabel(c) }),
          )}
          query={query}
          onQueryChange={setQuery}
          onSelect={(row) => {
            const contact = search.data?.items.find((c) => c.id === row.id)
            if (contact) pick(contact)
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
      <ContactCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        initialRoles={sellerRolesForType}
        onCreated={(contact) => {
          pick(contact)
          setCreateOpen(false)
        }}
      />
    </>
  )
}
