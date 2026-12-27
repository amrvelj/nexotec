import { memo } from 'react'
import { Select, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { slate } from '@nexotec/ui-kit'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { unmappedCodeOf, unmappedCodeText, type UnmappedCodes } from '../../unmappedCodes'
import { useReferenceLabelLookup } from '../../hooks/useReferenceLabelLookup'
import { CODED_REF_LIST_CODES, type CodedFieldKey } from '../../configurationOptions'
import {
  codedOptionsOf,
  codedValueRetiredOf,
  type CodedFieldDef,
  type CodedValueRows,
  type LabelField,
} from './configuratorFieldRules'

interface CodedSelectProps {
  field: CodedFieldDef
  value: string | null
  codedValues: CodedValueRows | undefined
  labelField: LabelField
  onPick: (key: CodedFieldKey, value: string) => void
}

/** KAN-96 — one of a manual configuration's five coded fields. */
export const CodedSelect = memo(function CodedSelect({ field, value, codedValues, labelField, onPick }: CodedSelectProps) {
  const { t } = useTranslation()
  const error =
    codedValues?.[field.listCode] === null
      ? t('configurator.spec.listUnavailable')
      : codedValueRetiredOf(codedValues, field.listCode, value)
        ? t('configurator.spec.retired')
        : undefined
  return (
    <Select
      label={t(field.labelKey)}
      // KAN-1208: the process bar's early press focuses the first one still missing.
      data-coded-field={field.key}
      data={codedOptionsOf(codedValues, labelField, field.listCode, value)}
      value={value}
      onChange={(v) => {
        if (v != null) onPick(field.key, v)
      }}
      error={error}
      // Anto, 2026-10-12 — all five are required on a manual
      // configuration and none can be cleared (the API answers
      // an explicit null with 422 `coded_field_required`): a
      // field can be changed, never emptied.
      required
      clearable={false}
      allowDeselect={false}
    />
  )
})

/** A provider configuration's coded value, shown read-only — the same
 * shared lookup the summary card reads (KAN-260). Anto, 2026-10-12: they are
 * the catalogue's, never editable (the API refuses a change,
 * `coded_field_locked`); FR-C-16's re-sync is the one way they change. The
 * spec sheet says so once, at the head of their section (KAN-923). A code
 * Nexotec has not mapped reads «Unbekannt (Code 11)», muted, with its hint
 * (KAN-1604); a value the provider did not send, the dash. */
export const ProviderCodedField = memo(function ProviderCodedField({
  field,
  code,
  unmappedCodes,
}: {
  field: CodedFieldDef
  code: string | null
  unmappedCodes: UnmappedCodes
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const codedLabels = useReferenceLabelLookup(CODED_REF_LIST_CODES)
  const unmapped = code == null ? unmappedCodeOf(unmappedCodes, field.key) : undefined
  return (
    <TextInput
      {...hint(t(field.labelKey), unmapped && t('configurator.unmapped.hint'))}
      value={code != null ? codedLabels.label(field.listCode, code) : unmapped ? unmappedCodeText(t, unmapped) : '—'}
      styles={unmapped ? { input: { color: slate[5] } } : undefined}
      readOnly
      variant="filled"
    />
  )
})
