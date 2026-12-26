import type { ReactNode } from 'react'
import { SlidersHorizontal } from 'lucide-react'
import { Link } from 'react-router-dom'
import { purple, radius, slate, spacing, white } from '@nexotec/ui-kit'

export interface HintLineProps {
  /** What is set elsewhere, in one line. */
  children: ReactNode
  /** The screen that changes it. */
  to: string
  linkLabel: string
}

/**
 * One read-only line on a screen of «Verwaltung» saying what another screen sets, with the way
 * there (KAN-910, artboards «Betrieb» and «Werkstatt»): the Grundwerte under «Stundenansätze» and
 * «Planer-Ressourcen», the company data under «Adresse und Kontakt».
 */
export function HintLine({ children, to, linkLabel }: HintLineProps) {
  return (
    <div
      data-hint-line=""
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: spacing.sm,
        padding: `10px ${spacing.md}`,
        fontSize: 13,
        color: slate[6],
        background: white,
        border: `1px dashed ${slate[3]}`,
        borderRadius: radius.lg,
      }}
    >
      <SlidersHorizontal size={16} color={slate[4]} aria-hidden="true" style={{ flexShrink: 0 }} />
      <span>{children}</span>
      <Link to={to} style={{ color: purple[7], fontWeight: 600, textDecoration: 'none' }}>
        {linkLabel}
      </Link>
    </div>
  )
}
