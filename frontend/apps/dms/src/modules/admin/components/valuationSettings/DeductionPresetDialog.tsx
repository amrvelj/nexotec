import { useId, useRef, useState } from 'react'
import { Stack, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, FormDialog } from '@nexotec/ui-kit'
import { ApiError } from '../../../../api/client'
import type { DeductionPresetRead } from '../../../../api/types'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useOptionalNumberEntry } from '../../../../shared/useOptionalNumberEntry'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useRefusal } from '../../../../shared/useRefusal'

const LABEL_LENGTH = 200
/** The refusals said at «Bezeichnung»: the name is there already, or the list is full. */
const AT_THE_LABEL = ['valuation_deduction_preset_label_taken', 'valuation_deduction_preset_limit']

export interface DeductionPresetBody {
  label?: string
  amount?: string | null
}

/** The figure in the field as the API takes it; null when it is empty. */
function amountString(entry: NumberEntry): string | null {
  const figure = figureOf(entry)
  return figure === '' ? null : figure.toFixed(2)
}

/**
 * A deduction of the Betrieb's list (KAN-1435): its name and, where the Betrieb wants one, its usual
 * amount. The list is filled in one sitting, so after a new row the dialog stays for the next one, the focus
 * back in «Bezeichnung», until «Fertig» or Escape. An edit closes once saved and sends only what changed.
 */
export function DeductionPresetDialog({
  preset,
  onClose,
  onSave,
  onReload,
}: {
  preset: DeductionPresetRead | null
  onClose: () => void
  onSave: (body: DeductionPresetBody) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const [label, setLabel] = useState(preset?.label ?? '')
  const [amount, setAmount] = useState<NumberEntry>(preset?.amount != null ? Number(preset.amount) : '')
  const amountInput = useOptionalNumberEntry(amount, setAmount)
  const { refusal, refuse, clear, reloadLabel } = useRefusal('valuationSettings.saveError')
  const [atLabel, setAtLabel] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [added, setAdded] = useState(false)
  const labelRef = useRef<HTMLInputElement>(null)
  const formId = useId()

  const figure = amountString(amount)
  const missing = useMissingFields({
    label: label.trim() === '' ? t('valuationSettings.missingLabel') : undefined,
    amount: figure !== null && Number(figure) <= 0 ? t('valuationSettings.amountPositive') : undefined,
  })

  const changes = (): DeductionPresetBody => {
    const name = label.trim().replace(/\s+/g, ' ')
    if (!preset) return { label: name, amount: figure }
    return {
      ...(name !== preset.label && { label: name }),
      ...(figure !== (preset.amount != null ? Number(preset.amount).toFixed(2) : null) && { amount: figure }),
    }
  }

  const submit = async () => {
    if (!missing.guard()) return
    const body = changes()
    if (Object.keys(body).length === 0) return onClose()
    setSubmitting(true)
    clear()
    try {
      await onSave(body)
      if (preset) return onClose()
      setLabel('')
      setAmount('')
      missing.reset()
      setAdded(true)
      labelRef.current?.focus()
    } catch (err) {
      setAtLabel(err instanceof ApiError && AT_THE_LABEL.includes(String(err.details?.reason)))
      refuse(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t(preset ? 'valuationSettings.editTitle' : 'valuationSettings.add')}
      submitLabel={t('common.save')}
      cancelLabel={t(added ? 'valuationSettings.done' : 'common.cancel')}
      submitting={submitting}
      formId={formId}
      onSubmit={submit}
    >
      {/* A form, so that Enter in a field saves the row. */}
      <form
        id={formId}
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (!submitting) void submit()
        }}
      >
        <Stack gap="sm">
          <RefusalAlert refusal={atLabel ? null : refusal} reloadLabel={reloadLabel} onReload={onReload} />
          <TextInput
            ref={labelRef}
            label={t('valuationSettings.label')}
            required
            maxLength={LABEL_LENGTH}
            value={label}
            onChange={(event) => {
              setLabel(event.currentTarget.value)
              if (atLabel) clear()
            }}
            error={missing.error('label') ?? (atLabel ? refusal?.text : undefined)}
            data-autofocus
          />
          <ChfInput label={t('valuationSettings.amountOptional')} {...amountInput.field(missing.error('amount'))} />
        </Stack>
      </form>
    </FormDialog>
  )
}
