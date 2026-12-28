import { useCallback, useState, type ReactNode } from 'react'
import { Checkbox, Stack } from '@mantine/core'
import { KeyValueRow, purple, semantic } from '@nexotec/ui-kit'
import type { ContactUpdateInput } from '../../../../api/types'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'

/**
 * KAN-1699 — the contact page's fields that save at once (a box, the website,
 * the notes, the tags, the groups, the roles) say a refused save beside
 * themselves, in the words the kit's `InlineEditField` uses on the same page
 * (`useInlineEditRefusal`), and offer «Neu laden» on a stale version, as it
 * does. A refusal must never look like a saved change: «Nicht kontaktieren»
 * stops offers and contracts (ADR-065).
 */
export interface Refusal {
  text: string
  conflict: boolean
}

export type SaveField = (patch: Partial<ContactUpdateInput>) => Promise<unknown> | void

/** Wraps `onSaveField`: resolves `true` once saved, `false` once refused (the
 * refusal is then held for `FieldRefusal`). Never throws. */
export function useRefusableSave(onSaveField: SaveField, isConflict?: (err: unknown) => boolean) {
  const { describeError, reloadLabel } = useInlineEditRefusal()
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<Refusal | null>(null)
  const save = useCallback(
    async (patch: Partial<ContactUpdateInput>) => {
      setSaving(true)
      setRefusal(null)
      try {
        await onSaveField(patch)
        return true
      } catch (err) {
        setRefusal({ text: describeError(err), conflict: isConflict?.(err) ?? false })
        return false
      } finally {
        setSaving(false)
      }
    },
    [onSaveField, isConflict, describeError],
  )
  const clearRefusal = useCallback(() => setRefusal(null), [])
  return { save, saving, refusal, clearRefusal, reloadLabel }
}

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
      style={{ fontSize: 12, color: semantic.destructive.text, marginTop: 4, display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}
    >
      <span>{refusal.text}</span>
      {refusal.conflict && onReload && (
        <button
          type="button"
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
 * refusal says why a click did not change it. */
export function RefusableCheckboxRow({
  label,
  checked,
  patch,
  onSaveField,
  isConflict,
  onReload,
  children,
}: {
  label: string
  checked: boolean
  patch: (checked: boolean) => Partial<ContactUpdateInput>
  onSaveField: SaveField
  isConflict?: (err: unknown) => boolean
  onReload?: () => void
  children?: ReactNode
}) {
  const { save, saving, refusal, reloadLabel } = useRefusableSave(onSaveField, isConflict)
  return (
    <KeyValueRow label={label}>
      <Stack gap={2} align="flex-end">
        <Checkbox
          aria-label={label}
          checked={checked}
          disabled={saving}
          onChange={(e) => void save(patch(e.currentTarget.checked))}
          styles={{ root: { display: 'inline-flex' } }}
        />
        {children}
        <FieldRefusal refusal={refusal} onReload={onReload} reloadLabel={reloadLabel} />
      </Stack>
    </KeyValueRow>
  )
}
