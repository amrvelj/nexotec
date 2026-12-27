import { useCallback, useState } from 'react'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'
import { isStaleVersion } from '../../../../shared/apiRefusal'

export { entryName } from '../../../../shared/displayNames'

export interface Refusal {
  text: string
  /** A stale If-Match 409: the screen offers a reload (ui-forms.md). */
  stale: boolean
}

/**
 * KAN-808 — a refused write as the planner-resources screen shows it: the
 * refusal in the UI language through the app's one helper (`apiRefusalText`,
 * by way of `useInlineEditRefusal`), and whether only a reload can help.
 */
export function useRefusal(fallbackKey = 'plannerResources.saveError') {
  const { describeError, reloadLabel } = useInlineEditRefusal(fallbackKey)
  const [refusal, setRefusal] = useState<Refusal | null>(null)
  const refuse = useCallback(
    (err: unknown) => setRefusal({ text: describeError(err), stale: isStaleVersion(err) }),
    [describeError],
  )
  const clear = useCallback(() => setRefusal(null), [])
  return { refusal, refuse, clear, reloadLabel }
}
