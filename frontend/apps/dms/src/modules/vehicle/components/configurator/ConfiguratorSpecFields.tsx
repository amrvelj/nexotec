import { memo, useState } from 'react'
import { Select, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, NumberInput } from '@nexotec/ui-kit'
import { unitSection } from './specUnit'
import type { Draft } from './configuratorDraft'
import { specRefOptionsOf, specRefRetiredOf, specRefWillBeSent, type RefLabelRows } from './configuratorFieldRules'
import { useDraftFigure } from '../../../../shared/useDraftFigure'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { unmappedCodeOf, unmappedCodeText, type UnmappedCodes } from '../../unmappedCodes'
import { formatYearMonth, parseYearMonth, specFieldLabelKey, type SpecFieldDef } from '../../configurationOptions'
import type { VehicleSpecBlockRead } from '../../../../api/types'

/** The configurator's spec-sheet field, memoised (KAN-335): moved out of `ConfiguratorOverlay.tsx`
 * as it stood (KAN-617's size limit, KAN-1208). */

// --- memoised fields (KAN-335) -------------------------------------
//
// The draft lives in one state, so every keystroke re-renders the overlay.
// The spec groups and the coded fields are memoised so that a keystroke
// re-renders only the group it lands in, and a coded pick only its own
// select (`ConfiguratorOverlay.renderCount.render.test.tsx`). What is shown,
// validated and saved is unchanged.

interface SpecFieldInputProps {
  field: SpecFieldDef
  value: VehicleSpecBlockRead[keyof VehicleSpecBlockRead] | undefined
  /** KAN-1604: the draft's empty coded fields the provider did send. */
  unmappedCodes: UnmappedCodes
  marked: boolean
  source: Draft['source']
  refLabels: RefLabelRows | undefined
  onSpecChange: (key: keyof VehicleSpecBlockRead, value: number | string | null) => void
}

/** Equal when nothing this field shows changed: its value and override
 * mark, the lists it labels from, the setter. Another field's keystroke
 * leaves all of these as they were. */
function specFieldInputPropsEqual(prev: SpecFieldInputProps, next: SpecFieldInputProps): boolean {
  return (
    prev.field === next.field &&
    prev.value === next.value &&
    prev.unmappedCodes === next.unmappedCodes &&
    prev.marked === next.marked &&
    prev.source === next.source &&
    prev.refLabels === next.refLabels &&
    prev.onSpecChange === next.onSpecChange
  )
}

/** KAN-917: a `YYYYMM` production month entered and shown as `MM.JJJJ` —
 * the grid shows its year (2026), the form once showed `202604` under the
 * same «Baujahr von». A text that is no month is said so and not sent. */
function YearMonthInput({
  label,
  value,
  onChange,
}: {
  label: string
  value: number | null
  onChange: (value: number | null) => void
}) {
  const { t } = useTranslation()
  const shown = value == null ? '' : formatYearMonth(value)
  const [text, setText] = useState(shown)
  const [invalid, setInvalid] = useState(false)
  const [lastShown, setLastShown] = useState(shown)
  if (shown !== lastShown) {
    // A new value from outside (a re-sync, another variant): show it.
    setLastShown(shown)
    setText(shown)
    setInvalid(false)
  }
  return (
    <TextInput
      label={label}
      value={text}
      onChange={(e) => {
        setText(e.currentTarget.value)
        setInvalid(false)
      }}
      onBlur={() => {
        const parsed = parseYearMonth(text)
        // A month that does not parse is never kept on screen: the field goes
        // back to the stored value (what a save sends) and says why.
        if (parsed === undefined) {
          setText(shown)
          setInvalid(true)
          return
        }
        setInvalid(false)
        if (parsed !== value) onChange(parsed)
      }}
      error={invalid ? t('configurator.spec.yearMonthInvalid') : undefined}
    />
  )
}

/** An amount or a figure of the spec sheet, typed key by key (`useDraftFigure`, KAN-1652). */
function SpecFigureInput({
  field: f,
  withMark,
  value,
  onSpecChange,
}: Pick<SpecFieldInputProps, 'field' | 'value' | 'onSpecChange'> & { withMark: string }) {
  const whole = f.kind === 'int'
  const input = useDraftFigure(
    value as string | number | null | undefined,
    // An amount and a decimal field go out as a decimal string, never a JSON number, which passes through
    // a float (KAN-827); a whole number as a number.
    (figure) => onSpecChange(f.key, figure === '' ? null : whole ? figure : String(figure)),
    { whole },
  )
  if (f.kind === 'chf') return <ChfInput label={withMark} {...input.field()} />
  return (
    <NumberInput
      label={withMark}
      {...input.field()}
      decimalScale={1}
      {...(f.unit ? { hideControls: true } : {})}
      {...unitSection(f.unit)}
    />
  )
}

export const SpecFieldInput = memo(function SpecFieldInput({
  field: f,
  value: stored,
  unmappedCodes,
  marked,
  source,
  refLabels,
  onSpecChange,
}: SpecFieldInputProps) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const label = t(specFieldLabelKey(f.key as string))
  const value = (stored ?? '') as string | number
  const withMark = marked ? `${label} • ${t('configurator.spec.overridden')}` : label
  if (f.kind === 'ref') {
    const current = (stored as string | null | undefined) ?? null
    // KAN-1604: empty because Nexotec has not mapped the provider's code — said in the empty field, never as a
    // value; a field the advisor set or cleared is theirs.
    const unmapped = current == null && !marked ? unmappedCodeOf(unmappedCodes, f.key as string) : undefined
    return (
      <Select
        {...hint(withMark, unmapped && t('configurator.unmapped.hint'))}
        placeholder={unmapped && unmappedCodeText(t, unmapped)}
        // KAN-1208: the process bar's early press focuses a retired value here.
        data-spec-field={f.key as string}
        data={specRefOptionsOf(refLabels, f.listCode!, current)}
        value={current}
        onChange={(v) => onSpecChange(f.key, v)}
        error={
          refLabels?.[f.listCode!] === null
            ? t('configurator.spec.listUnavailable')
            : specRefWillBeSent(source, marked ? new Set([f.key as string]) : new Set(), f.key as string) &&
                specRefRetiredOf(refLabels, f.listCode!, current)
              ? t('configurator.spec.retired')
              : undefined
        }
        clearable
      />
    )
  }
  if (f.kind === 'text') {
    return <TextInput label={withMark} value={value as string} onChange={(e) => onSpecChange(f.key, e.currentTarget.value)} />
  }
  if (f.display === 'yearMonth') {
    return <YearMonthInput label={withMark} value={value === '' ? null : Number(value)} onChange={(v) => onSpecChange(f.key, v)} />
  }
  return <SpecFigureInput field={f} withMark={withMark} value={stored} onSpecChange={onSpecChange} />
}, specFieldInputPropsEqual)
