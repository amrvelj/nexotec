import { useEffect, useState } from 'react'
import { Alert, Radio, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { ApiError } from '../../../../api/client'
import { isStaleVersion } from '../../../../shared/apiRefusal'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { holdersOf, type PlateHolder } from '../../../vehicle'
import { movesOf, PlateFields, PlateMoveQuestion, plateRefusalText, type TypedPlate } from './PlateFields'
import { useRegistrationRead } from './useContractRegistration'

/** What «Rechnung anfordern» sends (`POST /sales/contracts/{id}/request-invoice`):
 * nothing for «ohne Kontrollschild» or the plate the registration has already, else the plate
 * with its canton; and the moves the user confirmed. */
export interface RequestInvoiceBody {
  plate?: string
  canton?: string
  moveFrom?: { plateId: string; version: number }[]
}

type Choice = 'with' | 'without'
const NO_PLATE: TypedPlate = { canton: '', number: '' }

/**
 * KAN-523 — «Rechnung anfordern» with the plate the car leaves with (Anto, 2026-11-01). KAN-1379
 * (FR-S-16): the plate has one editor, «Einlösung». Typed there, it is shown here; empty there, this
 * step asks as before and the answer is on that list afterwards; «Ohne Einlösung» has none. When the
 * plate is current on another car of the group the API refuses and names that car; the dialog asks
 * «move it to this car?», exactly as Vehicle 360's «Kontrollschild erfassen» does.
 */
export function RequestInvoiceDialog({
  contractId,
  opened,
  onClose,
  onRequest,
}: {
  contractId: string
  opened: boolean
  onClose: () => void
  /** Sends the request; rejects with the API's refusal. `plate`: the one the car gets with it. */
  onRequest: (body: RequestInvoiceBody | undefined, plate: string | undefined) => Promise<void>
}) {
  const { t } = useTranslation()
  const registration = useRegistrationRead(contractId, opened)
  const [choice, setChoice] = useState<Choice | null>(null)
  const [typed, setTyped] = useState<TypedPlate>(NO_PLATE)
  const [holders, setHolders] = useState<PlateHolder[] | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const stored = registration.data?.points.find((point) => point.code === 'plates')?.plate ?? null
  const unregistered = registration.data?.mode === 'none'
  const asks = stored === null && !unregistered
  const withPlate = asks && choice === 'with'
  const number = typed.number.trim()
  // KAN-847: the submit is never held back; it says what is missing and sends nothing.
  const missing = useMissingFields({
    choice: asks && choice === null ? t('contractDetail.requestInvoice.missing.choice') : undefined,
    canton: withPlate && !typed.canton ? t('contractDetail.requestInvoice.missing.canton') : undefined,
    number: withPlate && number === '' ? t('contractDetail.requestInvoice.missing.plate') : undefined,
  })
  const resetMissing = missing.reset

  useEffect(() => {
    if (!opened) return
    setChoice(null)
    setTyped(NO_PLATE)
    setHolders(null)
    setError(null)
    resetMissing()
  }, [opened, resetMissing])

  const confirming = holders !== null && holders.length > 0
  const plate = stored ?? (withPlate ? `${typed.canton} ${number}`.trim() : undefined)

  const send = async () => {
    if (!missing.guard()) return
    setSubmitting(true)
    setError(null)
    const body: RequestInvoiceBody = {
      ...(withPlate ? { plate: number, canton: typed.canton } : {}),
      ...(confirming ? { moveFrom: movesOf(holders) } : {}),
    }
    try {
      // A plate the car has already is no news.
      await onRequest(Object.keys(body).length > 0 ? body : undefined, registration.data?.assignedPlate ? undefined : plate)
      onClose()
    } catch (err) {
      const found = holdersOf(err)
      if (found) setHolders(found)
      else {
        // The other car's assignment, or the contract, changed meanwhile: ask
        // the register again on the next click rather than resend old versions.
        if (isStaleVersion(err)) setHolders(null)
        setError(plateRefusalText(t, err, 'contractDetail.requestInvoice.error'))
      }
      // The list may have got its plate, or lost its points, since it was read.
      if (err instanceof ApiError && err.status === 409) void registration.refetch()
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('contractDetail.requestInvoice.title')}
      submitLabel={confirming ? t('contractDetail.requestInvoice.moveSubmit') : t('contractDetail.requestInvoice.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting || registration.isLoading}
      onSubmit={send}
    >
      <Stack gap="sm">
        {error && (
          <Alert color="red" role="alert">
            {error}
          </Alert>
        )}
        {registration.isError && <Text size="sm">{t('contractDetail.registration.loadFailed')}</Text>}
        {stored !== null && (
          <div data-testid="request-invoice-plate">
            <Text size="sm" c="dimmed">
              {t('contractDetail.registration.point.plates')}
            </Text>
            <Text fw={600}>{stored}</Text>
            <Text size="sm">{t('contractDetail.requestInvoice.plateFromRegistration')}</Text>
          </div>
        )}
        {unregistered && <Text size="sm">{t('contractDetail.requestInvoice.withoutRegistration')}</Text>}
        {asks && !registration.isLoading && (
          <>
            <Text size="sm">{t('contractDetail.requestInvoice.hint')}</Text>
            <Radio.Group
              value={choice}
              onChange={(value) => {
                setChoice(value as Choice)
                setHolders(null)
              }}
              error={missing.error('choice')}
            >
              <Stack gap="xs">
                <Radio value="with" label={t('contractDetail.requestInvoice.withPlate')} disabled={confirming} />
                <Radio value="without" label={t('contractDetail.requestInvoice.withoutPlate')} disabled={confirming} />
              </Stack>
            </Radio.Group>
            {withPlate && (
              <PlateFields
                value={typed}
                onChange={(next) => {
                  setTyped(next)
                  setHolders(null)
                }}
                required
                disabled={confirming}
                errors={{ canton: missing.error('canton'), number: missing.error('number') }}
              />
            )}
          </>
        )}
        {confirming && <PlateMoveQuestion plate={plate ?? ''} holders={holders} />}
      </Stack>
    </FormDialog>
  )
}
