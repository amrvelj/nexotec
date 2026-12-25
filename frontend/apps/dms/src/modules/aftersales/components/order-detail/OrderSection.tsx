import { useState, type ReactNode } from 'react'
import { FoldableSection } from '@nexotec/ui-kit'

/**
 * KAN-1266 — one section of the order page (the kit's `FoldableSection` as a page section). What it
 * holds is mounted when it is first open, so a folded section that reads for itself (the clocks, the
 * billing) asks nothing; it then stays mounted, so nothing half typed is lost by folding it.
 */
export function OrderSection({
  id,
  title,
  state,
  open,
  onOpenChange,
  children,
}: {
  id: string
  title: string
  /** Where it stands, in one line, while it is folded. */
  state: string
  open: boolean
  /** Omitted, the section does not fold: the positions, and the section of the step that is due. */
  onOpenChange?: (open: boolean) => void
  children: ReactNode
}) {
  const [shown, setShown] = useState(open)
  if (open && !shown) setShown(true)
  return (
    <FoldableSection scope="page" sectionId={id} title={title} state={state} open={open} alwaysOpen={onOpenChange === undefined} onOpenChange={onOpenChange}>
      {shown || open ? children : null}
    </FoldableSection>
  )
}
