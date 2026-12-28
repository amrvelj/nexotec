import { useState } from 'react'
import { Alert, Button, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { SalesContractRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { formatDate } from '../../../../shared/format'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'

export interface TradeInArrivalProps {
  contract: SalesContractRead
  /** The signed-in user may write contracts; otherwise the line only says where the car stands. */
  canWrite: boolean
  onWritten: (contract: SalesContractRead) => void
  /** Reads the contract again: a refused write may have met a newer one. */
  onRefused: () => void
}

/** The line belongs to a signed contract with a trade-in that Nexotec itself handled. */
export function showsTradeInArrival(contract: SalesContractRead): boolean {
  const signed = contract.status === 'confirmed' || contract.status === 'invoiced'
  // The server's own rule (`has_trade_in`): a linked record, a configuration or a VIN.
  const tradeIn = contract.tradeInVehicleId || contract.tradeInConfigurationId || contract.tradeInVin
  return signed && !contract.isLegacy && Boolean(tradeIn)
}

/**
 * KAN-1566 (UIR-37; PRD Sales v2 FR-S-33): whether the trade-in is in the house. One click notes it
 * and asks nothing, because a seller's note can be taken back; one that came with the invoice request
 * or the handover stays. UIR-25 (KAN-1359) moves the line into the trade-in's own card.
 */
export function TradeInArrival({ contract, canWrite, onWritten, onRefused }: TradeInArrivalProps) {
  const { t, i18n } = useTranslation()
  const idempotencyKey = useIdempotencyKey()
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)

  const write = async (path: string) => {
    setSaving(true)
    setRefusal(null)
    try {
      const updated = await api.post<SalesContractRead>(path, undefined, {
        'If-Match': String(contract.version),
        ...idempotencyKey.headers([path, contract.version]),
      })
      idempotencyKey.renew()
      onWritten(updated)
    } catch (err) {
      setRefusal(apiRefusalText(t, err, 'contractDetail.tradeInArrival.failed'))
      onRefused()
    } finally {
      setSaving(false)
    }
  }

  const path = `/sales/contracts/${contract.id}/trade-in-received`
  const { tradeInReceivedAt: receivedAt, tradeInReceivedSource: source, tradeInReceivedByLabel: name } = contract
  const mayNote = canWrite && contract.status === 'confirmed'

  const noted = () => {
    const date = formatDate(receivedAt!, toSwissLocale(i18n.language as SupportedLanguage))
    if (source === 'invoice_request') return t('contractDetail.tradeInArrival.withInvoiceRequest', { date })
    if (source === 'handover') return t('contractDetail.tradeInArrival.withHandover', { date })
    return name ? t('contractDetail.tradeInArrival.notedBy', { date, name }) : t('contractDetail.tradeInArrival.noted', { date })
  }

  return (
    <Stack gap={4} data-testid="trade-in-arrival">
      <Group gap="sm">
        <Text size="sm">
          {receivedAt
            ? noted()
            : t('contractDetail.tradeInArrival.withContact', { vehicle: contract.tradeInLabel ?? contract.tradeInVin ?? '' })}
        </Text>
        {mayNote && !receivedAt && (
          <Button size="xs" variant="default" loading={saving} onClick={() => void write(path)}>
            {t('contractDetail.tradeInArrival.note')}
          </Button>
        )}
        {mayNote && receivedAt && source === 'seller' && (
          <Button size="xs" variant="subtle" loading={saving} onClick={() => void write(`${path}/take-back`)}>
            {t('contractDetail.tradeInArrival.takeBack')}
          </Button>
        )}
      </Group>
      {refusal && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setRefusal(null)}>
          {refusal}
        </Alert>
      )}
    </Stack>
  )
}
