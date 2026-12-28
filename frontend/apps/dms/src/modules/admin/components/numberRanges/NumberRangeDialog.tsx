import { useEffect, useState } from 'react'
import { Alert, Checkbox, Stack, Text, TextInput, Textarea } from '@mantine/core'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { FormDialog, NumberInput } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { NumberRangePreviewRead, NumberRangeRead } from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { numberPatternParts } from './numberPatternParts'

export interface NumberRangeChange {
  pattern: string
  startValue: number
  yearlyReset: boolean
  reason?: string
}

const PREVIEW_DELAY_MS = 300

/** An example number and the settings it was made from: the words beside it are read from these,
 * never from the fields, which may be ahead of the server's answer (KAN-1674). */
interface Example {
  nextNumber: string
  pattern: string
  startValue: number
  yearlyReset: boolean
}

/** KAN-1674 — the rule behind an example number in words: what the number is built of, and whether
 * it starts again every year. */
function ruleInWords(t: TFunction, { pattern, startValue, yearlyReset }: Example): string | null {
  const parts = numberPatternParts(pattern)?.map((part) => {
    if (part.kind === 'literal') return t('numberRanges.rule.literal', { text: part.text })
    if (part.kind === 'counter') return t('numberRanges.rule.counter', { count: part.digits })
    return part.kind === 'year' ? t('numberRanges.rule.year') : t('numberRanges.rule.location')
  })
  if (!parts) return null
  const inOrder = parts.reduce((before, next) => t('numberRanges.rule.then', { before, next }))
  return yearlyReset
    ? t('numberRanges.rule.yearly', { parts: inOrder, start: startValue })
    : t('numberRanges.rule.running', { parts: inOrder })
}

/**
 * KAN-207 — edit one number range: pattern, start value, yearly reset, with
 * the next number as a live example from the server (the same rules a save
 * applies, so a pattern the save would refuse says why before the save), and
 * its rule in words (KAN-1674).
 * A frozen range (A-RULE-3) reaches this dialog only for platform staff, who
 * must give a reason; the dialog says the range is frozen before anything.
 */
export function NumberRangeDialog({
  dealershipId,
  range,
  onClose,
  onSave,
}: {
  dealershipId: string
  range: NumberRangeRead | null
  onClose: () => void
  onSave: (range: NumberRangeRead, change: NumberRangeChange) => Promise<void>
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const [pattern, setPattern] = useState('')
  const [startEntry, setStartValue] = useState<NumberEntry>(1)
  // '' while no whole number from 1 is typed: a fraction is refused, for without its point «1.5» was 15
  // (KAN-1652), and no preview is asked for a start the field refuses (KAN-1714).
  const typedStart = figureOf(startEntry)
  const startValue = typedStart !== '' && Number.isInteger(typedStart) && typedStart >= 1 ? typedStart : ''
  const [yearlyReset, setYearlyReset] = useState(false)
  const [reason, setReason] = useState('')
  const [example, setExample] = useState<Example | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const frozen = range?.frozenAt != null
  // An emptied pattern (never the first render, before the range's own is in the field) says so
  // at once, and nothing else is said about it: there is no example to show.
  const emptied = pattern.trim() === '' && (example !== null || previewError !== null)
  const words = example && ruleInWords(t, example)
  // KAN-847: the submit says what is missing or wrong and sends nothing. A pattern the server's
  // preview refuses already says why below; it holds the save back too.
  const missing = useMissingFields({
    pattern: pattern.trim() === '' ? t('numberRanges.missing.pattern') : undefined,
    startValue: startValue !== '' ? undefined : t('numberRanges.missing.startValue'),
    reason: frozen && reason.trim() === '' ? t('numberRanges.missing.reason') : undefined,
    preview: previewError ?? undefined,
  })
  const resetMissing = missing.reset

  useEffect(() => {
    if (!range) return
    setPattern(range.pattern)
    setStartValue(range.startValue)
    setYearlyReset(range.yearlyReset)
    setReason('')
    setExample(range)
    setPreviewError(null)
    setError(null)
    resetMissing()
  }, [range, resetMissing])

  useEffect(() => {
    if (!range || pattern.trim() === '' || startValue === '') return
    let cancelled = false
    const settings = { pattern: pattern.trim(), startValue, yearlyReset }
    const timer = setTimeout(() => {
      api
        .post<NumberRangePreviewRead>(`/dealerships/${dealershipId}/number-range-previews`, {
          documentType: range.documentType,
          ...settings,
        }, undefined, { readOnly: true }) // KAN-1037: the preview writes nothing (rolled back)
        .then((preview) => {
          if (cancelled) return
          setExample({ ...settings, nextNumber: preview.nextNumber })
          setPreviewError(null)
        })
        .catch((err: unknown) => {
          if (cancelled) return
          setExample(null)
          setPreviewError(apiRefusalText(t, err, 'numberRanges.previewError'))
        })
    }, PREVIEW_DELAY_MS)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [dealershipId, range, pattern, startValue, yearlyReset, t])

  return (
    <FormDialog
      opened={range !== null}
      onClose={onClose}
      title={range ? t('numberRanges.editTitle', { type: t(`numberRanges.documentType.${range.documentType}`) }) : ''}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={async () => {
        if (!missing.guard() || !range || startValue === '') return
        setSubmitting(true)
        setError(null)
        try {
          await onSave(range, { pattern: pattern.trim(), startValue, yearlyReset, ...(frozen ? { reason: reason.trim() } : {}) })
          onClose()
        } catch (err) {
          setError(apiRefusalText(t, err, 'numberRanges.saveError'))
        } finally {
          setSubmitting(false)
        }
      }}
    >
      <Stack gap="sm">
        {frozen && (
          <Alert color="orange" role="status">
            {t('numberRanges.frozenStaffNotice')}
          </Alert>
        )}
        {error && (
          <Alert color="red" role="alert">
            {error}
          </Alert>
        )}
        <TextInput
          {...hint(t('numberRanges.pattern'), t('numberRanges.patternHint'))}
          value={pattern}
          onChange={(e) => setPattern(e.currentTarget.value)}
          error={emptied ? t('numberRanges.missing.pattern') : missing.error('pattern')}
          required
        />
        <NumberInput
          label={t('numberRanges.startValue')}
          value={startEntry}
          min={1}
          onChange={setStartValue}
          error={missing.error('startValue')}
          required
        />
        <Checkbox
          label={t('numberRanges.yearlyReset')}
          checked={yearlyReset}
          onChange={(e) => setYearlyReset(e.currentTarget.checked)}
        />
        {frozen && (
          <Textarea
            label={t('numberRanges.reason')}
            value={reason}
            onChange={(e) => setReason(e.currentTarget.value)}
            error={missing.error('reason')}
            required
            autosize
            minRows={2}
          />
        )}
        <div aria-live="polite">
          {previewError && !emptied && (
            <Text size="sm" c="red">
              {previewError}
            </Text>
          )}
          {!previewError && !emptied && (
            <>
              <Text size="sm">
                {t('numberRanges.example')}: <strong>{example?.nextNumber ?? '—'}</strong>
              </Text>
              {words && (
                <Text size="sm" data-testid="number-rule">
                  {words}
                </Text>
              )}
            </>
          )}
        </div>
      </Stack>
    </FormDialog>
  )
}
