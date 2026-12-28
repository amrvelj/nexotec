import type { ReactNode } from 'react'
import { Checkbox, Stack } from '@mantine/core'
import { KeyValueRow, purple, semantic } from '@nexotec/ui-kit'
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
/** The refusal under a field, in the kit's look; «Neu laden» on a stale version. */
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
  return (
    <div
      role="alert"
      data-field-refusal
      style={{ fontSize: 12, color: semantic.destructive.text, marginTop: 4, display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}
    >
      <span>{refusal.text}</span>
      {refusal.conflict && onReload && (
        <button
          type="button"
          // As the kit's InlineEditField: pressing it must not blur an open editor first, whose
          // blur would send the refused value again and take the button away before the click.
          onMouseDown={(e) => e.preventDefault()}
          onClick={onReload}
          style={{ border: 'none', background: 'none', color: purple[6], cursor: 'pointer', fontWeight: 600, padding: 0, whiteSpace: 'nowrap' }}
        >
          {reloadLabel}
        </button>
      )}
    </div>
  )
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
