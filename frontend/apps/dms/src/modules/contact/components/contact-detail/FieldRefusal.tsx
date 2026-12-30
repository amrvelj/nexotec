import type { ReactNode } from 'react'
import { Checkbox, Stack } from '@mantine/core'
import { KeyValueRow, RefusalLine, reloadOf } from '@nexotec/ui-kit'
import type { ContactUpdateInput } from '../../../../api/types'
import { YesNo } from './ReadOnlyValue'
import { useRefusableSave, type Refusal, type SaveField } from './useRefusableSave'

/**
 * KAN-1699 — the contact page's fields that save at once (a box, the website,
 * the notes, the tags, the groups, the roles) say a refused save beside
 * themselves, in the words the kit's `InlineEditField` uses on the same page
 * (`useInlineEditRefusal`), and offer «Neu laden» on a stale version, as it
 * does. A refusal must never look like a saved change: «Nicht kontaktieren»
 * stops offers and contracts (ADR-065).
 */
/** The refusal under a field, through the kit's `RefusalLine`; «Neu laden» on a stale version. */
export function FieldRefusal({
  refusal,
  onReload,
  reloadLabel,
}: {
  refusal: Refusal | null
  onReload?: () => void
  reloadLabel: string
}) {
  if (!refusal) return null
  // KAN-1825: the kit's own refusal line, the one `InlineEditField` draws.
  return <RefusalLine text={refusal.text} {...reloadOf(refusal.conflict ? onReload : undefined, reloadLabel)} />
}

/** A box of the contact that saves at once; the box shows what is stored, the
 * refusal says why a click did not change it. A user who may not write the
 * contact reads the answer in words, without a box (KAN-1649). */
export function RefusableCheckboxRow({
  label,
  checked,
  patch,
  onSaveField,
  isConflict,
  onReload,
  disabled = false,
  children,
}: {
  label: string
  checked: boolean
  patch: (checked: boolean) => Partial<ContactUpdateInput>
  onSaveField: SaveField
  isConflict?: (err: unknown) => boolean
  onReload?: () => void
  disabled?: boolean
  children?: ReactNode
}) {
  const { save, saving, refusal, reloadLabel } = useRefusableSave(onSaveField, isConflict)
  return (
    <KeyValueRow label={label}>
      <Stack gap={2} align="flex-end">
        {disabled ? (
          <YesNo value={checked} />
        ) : (
          <Checkbox
            aria-label={label}
            checked={checked}
            disabled={saving}
            onChange={(e) => void save(patch(e.currentTarget.checked))}
            styles={{ root: { display: 'inline-flex' } }}
          />
        )}
        {children}
        <FieldRefusal refusal={refusal} onReload={onReload} reloadLabel={reloadLabel} />
      </Stack>
    </KeyValueRow>
  )
}
