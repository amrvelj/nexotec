import { useState } from 'react'
import { Button, Group, Loader, Select, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, focusRefusedEntry, OverviewCard } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { BillingRead, BillingTermsUpdate, OrderPaymentTerms, ServiceOrderRead } from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useOptionalNumberEntry } from '../../../../shared/useOptionalNumberEntry'
import { decimal } from '../../serviceOrderOptions'
import { useOrderBilling, type OrderBilling } from '../order-closing/useOrderBilling'
import { RefusalAlert } from './RefusalAlert'

const TERMS: OrderPaymentTerms[] = ['prepayment', 'net_10', 'net_30', 'net_60', 'on_delivery']

function TermsForm({ orderId, read, billing, editable }: { orderId: string; read: BillingRead; billing: OrderBilling; editable: boolean }) {
  const { t } = useTranslation()
  const [ceilingEntry, setCeiling] = useState<NumberEntry>(read.costCeiling != null ? decimal(read.costCeiling) : '')
  const ceiling = figureOf(ceilingEntry)
  const ceilingInput = useOptionalNumberEntry(ceilingEntry, setCeiling)
  const [terms, setTerms] = useState<string>(read.paymentTerms.orderCode ?? '')
  const save = () => {
    const body: BillingTermsUpdate = {}
    if ((ceiling === '' ? null : ceiling) !== (read.costCeiling != null ? decimal(read.costCeiling) : null)) {
      body.costCeiling = ceiling === '' ? null : ceiling.toFixed(2)
    }
    if ((terms || null) !== (read.paymentTerms.orderCode ?? null)) body.paymentTerms = (terms || null) as OrderPaymentTerms | null
    // Nothing changed: nothing to send. The button is never held back for that (KAN-847), only while a change
    // is being saved or the terms of the order's newest version are being read (KAN-1686).
    if (Object.keys(body).length === 0) return
    void billing.write('terms', (version) =>
      api.patch<BillingRead>(`/service-orders/${orderId}/billing-terms`, body, { 'If-Match': String(version) }),
    )
  }
  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault()
        if (!focusRefusedEntry(event.currentTarget)) save()
      }}
    >
      <Stack gap="sm">
        <ChfInput
          label={t('serviceOrderBilling.costCeiling.label')}
          description={t('serviceOrderBilling.costCeiling.hint')}
          {...ceilingInput.field()}
          min={0}
          disabled={!editable}
          data-testid="billing-cost-ceiling"
        />
        <Select
          label={t('serviceOrderBilling.terms.label')}
          description={
            read.paymentTerms.locked
              ? t('serviceOrderBilling.terms.locked')
              : t('serviceOrderBilling.terms.fromRecipient', {
                  terms: read.paymentTerms.contactCode
                    ? t(`serviceOrderBilling.terms.codes.${read.paymentTerms.contactCode}`)
                    : t('serviceOrderBilling.terms.dealershipDefault'),
                })
          }
          data={[
            { value: '', label: t('serviceOrderBilling.terms.fromRecipientOption') },
            ...TERMS.map((code) => ({ value: code, label: t(`serviceOrderBilling.terms.codes.${code}`) })),
          ]}
          value={read.paymentTerms.locked ? 'on_delivery' : terms}
          onChange={(value) => setTerms(value ?? '')}
          allowDeselect={false}
          disabled={!editable || read.paymentTerms.locked}
          data-testid="billing-payment-terms"
        />
        {editable && (
          <Group justify="flex-end">
            <Button type="submit" size="xs" variant="default" disabled={billing.pending} loading={billing.busy === 'terms'}>
              {t('serviceOrderBilling.terms.save')}
            </Button>
          </Group>
        )}
      </Stack>
    </form>
  )
}

/**
 * KAN-1266 (Anto, 24.12.2026) — the cost ceiling «Kostendach» and the payment terms (KAN-816, decision
 * 74) are changed in «Übersicht», beside the invoice recipient; «Abschluss» only shows them. Saved
 * under the order's version; locked under a Kreditsperre. None once the order is «Rechnungsbereit»:
 * the package keeps its own.
 */
export function BillingTermsCard({ order, editable, reloadOrder }: { order: ServiceOrderRead; editable: boolean; reloadOrder: () => Promise<unknown> }) {
  const { t } = useTranslation()
  const billing = useOrderBilling(order, reloadOrder)
  const read = billing.billing
  if (read?.package) return null
  const error = billing.errorAt('terms')
  return (
    <OverviewCard title={t('serviceOrderBilling.terms.title')}>
      <Stack gap="sm">
        {billing.loadError !== null && (
          <RefusalAlert error={billing.loadError} fallbackKey="serviceOrderBilling.loadError" onReload={() => void billing.reload()} />
        )}
        {error !== null && (
          <RefusalAlert error={error} fallbackKey="serviceOrder.saveError" onReload={() => void billing.reload()} onDismiss={billing.clearError} />
        )}
        {read ? (
          // Anew only when the saved values changed: any other change of the order keeps what is typed.
          <TermsForm
            key={`${read.costCeiling ?? ''}|${read.paymentTerms.orderCode ?? ''}`}
            orderId={order.id}
            read={read}
            billing={billing}
            editable={editable}
          />
        ) : (
          billing.loadError === null && <Loader size="sm" />
        )}
      </Stack>
    </OverviewCard>
  )
}
