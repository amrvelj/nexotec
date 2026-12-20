import { Cog, FileText, Wrench } from 'lucide-react'
import type { PositionKind } from '../../../../api/types'

const ICONS = { labour: Wrench, article: Cog, text: FileText } as const

/** KAN-1254: one icon per kind of position, the same on «Positionen» and on the answered lines —
 * labour (by time or fixed) the wrench, an article the cog Parts names its articles with, a text
 * the page. Decorative: the kind's own word stands beside it. */
export function PositionKindIcon({ kind }: { kind: PositionKind }) {
  const family = kind === 'labour_time' || kind === 'labour_fixed' ? 'labour' : kind
  const Icon = ICONS[family]
  return <Icon size={14} aria-hidden data-testid="position-kind-icon" data-icon={family} />
}
