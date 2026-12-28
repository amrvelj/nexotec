import { useState } from 'react'
import { Group, MultiSelect, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge, KeyValueRow } from '@nexotec/ui-kit'
import { useContactGroups } from '../../hooks/useContactGroups'
import { FieldRefusal } from './FieldRefusal'
import { ReadOnlyBadges } from './ReadOnlyValue'
import { useRefusableSave, type SaveField } from './useRefusableSave'

/**
 * KAN-466 — the contact groups picker (full replace, like tags). It offers
 * the groups the active Betrieb has switched on; a group the contact carries
 * that is not on here — switched off since, withdrawn by Nexotec, or set by a
 * sister Betrieb — is shown beside it, read-only, and every change keeps it
 * (the API refuses dropping it, `contact_group_read_only`).
 *
 * KAN-951: the one picker of the create dialog and of the 360 (the create
 * form is the edit form) — `label` shows above it when `withLabel`, as a form
 * field; inline on the 360 the row names it and the label is its accessible name.
 */
export function ContactGroupsPicker({
  label,
  value,
  onChange,
  withLabel = false,
}: {
  label: string
  value: string[]
  onChange: (next: string[]) => void
  withLabel?: boolean
}) {
  const { t } = useTranslation()
  const groups = useContactGroups()
  const editable = value.filter((code) => groups.offered.has(code))
  const readOnly = value.filter((code) => !groups.offered.has(code))
  const data = groups.items
    .filter((item) => groups.offered.has(item.valueCode))
    .map((item) => ({ value: item.valueCode, label: groups.label(item.valueCode) }))

  return (
    <Stack gap={4}>
      {readOnly.length > 0 && (
        <Group gap={4} title={t('contactGroups.field.readOnlyHint')}>
          {readOnly.map((code) => (
            <Badge key={code} tone="slate">
              {groups.label(code)}
            </Badge>
          ))}
        </Group>
      )}
      {groups.query.data && data.length === 0 ? (
        <>
          {withLabel && (
            <Text size="sm" fw={500}>
              {label}
            </Text>
          )}
          <Text fz="xs" c="dimmed">
            {t('contactGroups.field.noneOffered')}
          </Text>
        </>
      ) : (
        <MultiSelect
          size={withLabel ? 'sm' : 'xs'}
          // KAN-1046: as a form field the label is the MultiSelect's own (tied to its input);
          // inline on the 360 the row names it and the label is the accessible name only.
          {...(withLabel ? { label } : { 'aria-label': label })}
          data={data}
          value={editable}
          placeholder={editable.length === 0 ? t('contactGroups.field.placeholder') : undefined}
          onChange={(next) => onChange([...readOnly, ...next])}
          comboboxProps={{ withinPortal: true }}
        />
      )}
    </Stack>
  )
}

/** The 360's inline row: every change is saved at once. */
export function ContactGroupsField({
  label,
  value,
  onSaveField,
  isConflict,
  onReload,
  disabled = false,
}: {
  label: string
  value: string[]
  onSaveField: SaveField
  isConflict?: (err: unknown) => boolean
  onReload?: () => void
  /** The user may not write the contact: its groups alone (KAN-1649). */
  disabled?: boolean
}) {
  const groups = useContactGroups()
  // KAN-1699: a refused change keeps the picked groups beside the refusal; once saved, or on
  // «Neu laden», the field shows the stored groups again.
  const { save, refusal, clearRefusal, reloadLabel } = useRefusableSave(onSaveField, isConflict)
  const [refused, setRefused] = useState<string[] | null>(null)
  const change = async (next: string[]) => {
    setRefused(next)
    if (await save({ contactGroups: next })) setRefused(null)
  }
  const reload = () => {
    clearRefusal()
    setRefused(null)
    onReload?.()
  }
  return (
    <KeyValueRow label={label}>
      {disabled ? (
        <ReadOnlyBadges labels={value.map(groups.label)} />
      ) : (
        <>
          <ContactGroupsPicker label={label} value={refusal && refused ? refused : value} onChange={(next) => void change(next)} />
          <FieldRefusal refusal={refusal} onReload={onReload && reload} reloadLabel={reloadLabel} />
        </>
      )}
    </KeyValueRow>
  )
}
