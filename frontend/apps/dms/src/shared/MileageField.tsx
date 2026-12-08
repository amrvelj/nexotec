import { forwardRef, type ReactNode } from 'react'
import { Checkbox, Stack, Text, TextInput } from '@mantine/core'
import { AlertTriangle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { EditorRenderProps } from '@nexotec/ui-kit'
import { formatKilometres } from '../utils/format'
import { MAX_MILEAGE_KM, isBelowLastKnown, parseMileage } from './mileage'
import { useMileageCheck } from './useMileageCheck'

/**
 * KAN-950 — the one field a mileage is typed into, on every screen that takes one (Anto's ruling,
 * 2026-12-03):
 *
 * - a «-» or a decimal is refused where it is typed, with a sentence — the text stays as typed,
 *   never stripped, and the form sends nothing (`useMileageCheck().guard()`);
 * - a value below the car's last known reading is allowed: the field names that reading and asks
 *   for an explicit «Ja, X km übernehmen» before the form sends it. No reason is asked.
 *
 * The caller keeps the text (`value`/`onChange`) and spreads `useMileageCheck(...).field`.
 */
export interface MileageFieldProps {
  label: ReactNode
  value: string
  onChange: (text: string) => void
  /** The car's last known reading on this screen; a lower value asks for a confirmation. */
  lastKnown: number | null | undefined
  confirmed: boolean
  onConfirmedChange: (confirmed: boolean) => void
  /** A submit was tried with a lower value not yet confirmed: said beside the confirmation. */
  confirmMissing: boolean
  /** The form's own sentence for the field (e.g. «missing»); a refused text's sentence wins. */
  error?: ReactNode
  required?: boolean
  size?: 'xs' | 'sm' | 'md'
  autoFocus?: boolean
  'data-autofocus'?: boolean
  disabled?: boolean
  onBlur?: () => void
  /** The accessible name where the label is drawn beside the field (an inline editor). */
  'aria-label'?: string
}

export const MileageField = forwardRef<HTMLInputElement, MileageFieldProps>(function MileageField(
  { label, value, onChange, lastKnown, confirmed, onConfirmedChange, confirmMissing, error, required, size, autoFocus, disabled, onBlur, ...rest },
  ref,
) {
  const { t } = useTranslation()
  const parsed = parseMileage(value)
  const refusal =
    parsed.kind === 'invalid'
      ? t('common.mileage.invalid')
      : parsed.kind === 'tooHigh'
        ? t('common.mileage.tooHigh', { limit: formatKilometres(MAX_MILEAGE_KM) })
        : undefined
  const km = parsed.kind === 'km' ? parsed.km : null
  const below = isBelowLastKnown(km, lastKnown)
  return (
    <Stack gap={6}>
      <TextInput
        ref={ref}
        label={label}
        value={value}
        onChange={(e) => onChange(e.currentTarget.value)}
        onBlur={onBlur}
        inputMode="numeric"
        autoComplete="off"
        rightSection={
          <Text size="sm" c="dimmed" aria-hidden="true">
            km
          </Text>
        }
        required={required}
        size={size}
        autoFocus={autoFocus}
        disabled={disabled}
        data-autofocus={rest['data-autofocus']}
        aria-label={rest['aria-label']}
        error={refusal ?? error}
        data-testid="mileage-input"
      />
      {below && km !== null && lastKnown != null && (
        <Stack gap={4} data-testid="mileage-below-last">
          <Text size="sm" c="orange" style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <AlertTriangle size={14} aria-hidden="true" />
            {t('common.mileage.belowLast', { last: formatKilometres(lastKnown) })}
          </Text>
          <Checkbox
            size={size === 'xs' ? 'xs' : 'sm'}
            label={t('common.mileage.confirmLower', { km: formatKilometres(km) })}
            checked={confirmed}
            onChange={(e) => onConfirmedChange(e.currentTarget.checked)}
            error={confirmMissing && !confirmed ? t('common.mileage.confirmMissing') : undefined}
          />
        </Stack>
      )}
    </Stack>
  )
})

/**
 * KAN-950 — the shared field as the kit's `InlineEditField` editor: `renderEditor={(editor) =>
 * <MileageInlineEditor {...editor} lastKnown={…} ariaLabel={…} />}`. Enter and
 * leaving the field save as everywhere, except while the text is refused or a lower value is not
 * confirmed: then nothing is saved, the editor stays open with what was typed and says why.
 * The caller's `onSave` reads the text with `parseMileage` and throws `MileageRefused` for a
 * refused one.
 */
export function MileageInlineEditor({
  value,
  onChange,
  autoFocus,
  lastKnown,
  ariaLabel,
}: EditorRenderProps & { lastKnown: number | null | undefined; ariaLabel: string }) {
  const check = useMileageCheck(value, onChange, lastKnown)
  return (
    <div
      // The kit's editor wrapper saves on Enter and when focus leaves it; both are held back
      // here, before they reach it, while the value may not be saved.
      onKeyDown={(e) => {
        if (e.key === 'Enter' && !check.guard()) {
          e.preventDefault()
          e.stopPropagation()
        }
      }}
      onBlur={(e) => {
        const next = e.relatedTarget as Node | null
        if (next && e.currentTarget.contains(next)) return
        if (!check.guard()) e.stopPropagation()
      }}
    >
      <MileageField label={undefined} aria-label={ariaLabel} size="xs" autoFocus={autoFocus} {...check.field} />
    </div>
  )
}
