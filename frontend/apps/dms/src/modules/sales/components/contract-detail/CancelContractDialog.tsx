import { useState } from 'react'
import { Stack, Text, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { useMissingFields } from '../../../../shared/useMissingFields'
import type { SalesContractRead } from '../../../../api/types'
import { hasTradeInCar } from '../../tradeInCar'
import { RegistrationDone } from './RegistrationDone'

/** As long as the server takes (`ContractCancelRequest.reason`). */
const REASON_MAX_LENGTH = 500

/** What cancelling this contract undoes, from the contract itself (`cancel_contract`): the car's
 * reservation where it holds one, and an unsigned contract's trade-in valuation; a signed one's
 * stays used (ADR-066). A configured car's reservation is Stock's own, made at the signing, so the
 * contract names no `reservationId` for it (KAN-158). A signed one's trade-in is on Stock's books, and
 * Stock deletes that car or keeps it (KAN-1694); what holds it the contract cannot know, so the
 * sentence names the exceptions. */
function effectsOf(contract: SalesContractRead): string[] {
  const isSigned = contract.status === 'confirmed'
  const holdsCar = contract.reservationId != null || (isSigned && contract.vehicleSource === 'manual')
  return [
    isSigned ? 'whatSigned' : 'whatPending',
    ...(holdsCar ? ['whatReservation'] : []),
    ...(contract.tradeInValuationId != null ? [isSigned ? 'whatValuationUsed' : 'whatValuationFreed'] : []),
    ...(isSigned && hasTradeInCar(contract) ? ['whatTradeInItem'] : []),
  ]
}

/**
 * KAN-1330 (PRD Sales FR-S-11: «Cancel Contract (confirm dialog)») — «Stornieren …» says what it
 * undoes on this contract and asks for the reason. The page says a refusal itself, as for
 * «Vertrag bestätigen»; the reason typed is offered again then, and sent unchanged it is the same
 * request. «Abbrechen» drops it. What of the registration is done already is listed (KAN-1379).
 */
export function CancelContractDialog({
  contract,
  opened,
  onClose,
  onCancelContract,
}: {
  contract: SalesContractRead
  opened: boolean
  onClose: () => void
  /** Sends the cancellation and answers whether it went through; never rejects. */
  onCancelContract: (reason: string) => Promise<boolean>
}) {
  const { t } = useTranslation()
  const [reason, setReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const missing = useMissingFields({ reason: reason.trim() ? undefined : t('contractDetail.cancelDialog.reasonRequired') })

  const send = async () => {
    if (!missing.guard()) return
    setSubmitting(true)
    const cancelled = await onCancelContract(reason.trim())
    setSubmitting(false)
    missing.reset()
    if (cancelled) setReason('')
    onClose()
  }

  return (
    <FormDialog
      opened={opened}
      destructive
      onClose={() => {
        // Escape while the request is on its way closes the dialog, but the reason may be needed again.
        if (!submitting) {
          setReason('')
          missing.reset()
        }
        onClose()
      }}
      title={t('contractDetail.cancelDialog.title', { contractNumber: contract.contractNumber })}
      submitLabel={t('contractDetail.cancelDialog.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={send}
    >
      <Stack gap="sm">
        {effectsOf(contract).map((effect) => (
          <Text key={effect} size="sm">
            {t(`contractDetail.cancelDialog.${effect}`)}
          </Text>
        ))}
        {opened && contract.status === 'confirmed' && <RegistrationDone contractId={contract.id} />}
        <Textarea
          label={t('contractDetail.cancelDialog.reason')}
          required
          autosize
          minRows={2}
          maxLength={REASON_MAX_LENGTH}
          value={reason}
          onChange={(event) => setReason(event.currentTarget.value)}
          error={missing.error('reason')}
          data-autofocus
        />
      </Stack>
    </FormDialog>
  )
}
