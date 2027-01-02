import { useQueryClient } from '@tanstack/react-query'
import { worktimeKey } from '../absenceQueries'
import type { AfterStamp } from '../myStamp'
import { MissingEndDialog } from './MissingEndDialog'
import { StampNotice } from './StampNotice'

/** What stands after a «Kommen», which is written already: the notice, then each «Gehen» that is missing, the latest
 * first (FR-Z-05). «Später» leaves the rest for the next «Kommen»; each stays in its day on «Meine Zeit». */
export function AfterStampDialogs({
  dealershipId,
  after,
  onChange,
}: {
  dealershipId: string
  after: AfterStamp
  onChange: (after: AfterStamp | null) => void
}) {
  const queryClient = useQueryClient()
  const [asked, ...others] = after.missing
  const refresh = () => void queryClient.invalidateQueries({ queryKey: worktimeKey(dealershipId) })
  if (after.noticeDue) {
    return <StampNotice dealershipId={dealershipId} onClose={() => onChange(asked ? { ...after, noticeDue: false } : null)} />
  }
  return (
    <MissingEndDialog
      key={asked.id}
      dealershipId={dealershipId}
      missing={asked}
      onClose={() => onChange(null)}
      onSaved={() => {
        refresh()
        onChange(others.length > 0 ? { ...after, missing: others } : null)
      }}
      onReload={() => {
        refresh()
        onChange(null)
      }}
    />
  )
}
