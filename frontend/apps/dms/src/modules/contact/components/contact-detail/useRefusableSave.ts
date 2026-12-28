import { useCallback, useState, type FocusEvent } from 'react'
import type { ContactUpdateInput } from '../../../../api/types'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'

/** KAN-1699 — the save of a contact field that saves at once, holding a refusal for `FieldRefusal`. */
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

/** True when focus moves from an editor that saves on blur into its own refusal (inside the same
 * `[data-field-editor]`) («Neu laden»): no save
 * then, or the refused value would be sent again before the reload. */
export function leavesForTheRefusal(e: FocusEvent): boolean {
  const next = e.relatedTarget
  const editor = e.currentTarget.closest('[data-field-editor]')
  return next instanceof Element && editor !== null && editor.contains(next) && next.closest('[data-field-refusal]') !== null
}
