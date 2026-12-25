import { useId, type ReactNode } from 'react'
import { Group, Paper, Stack } from '@mantine/core'
import { Check } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { purple, radius, semantic, slate, typography, white } from '@nexotec/ui-kit'

export type ClosingCardState = 'open' | 'done' | 'failed'

const BORDER: Record<ClosingCardState, string> = {
  open: semantic.warning.border,
  done: slate[2],
  failed: semantic.destructive.border,
}
const DOT: Record<ClosingCardState, { background: string; color: string }> = {
  open: { background: semantic.warning.surface, color: semantic.warning.ink },
  done: { background: purple[6], color: white },
  failed: { background: semantic.destructive.surface, color: semantic.destructive.ink },
}

/**
 * KAN-1266 — one numbered point of «Abschluss»: amber with its number while open, its tick once done,
 * red after a check that did not pass. The dot is drawn; a screen reader hears the state in words.
 */
export function ClosingCard({
  part,
  number,
  title,
  state,
  aside,
  children,
}: {
  /** `data-closing-part`, where the process bar takes the user. */
  part: string
  number: number
  title: string
  state: ClosingCardState
  /** Quiet actions at the right of the title. */
  aside?: ReactNode
  children: ReactNode
}) {
  const { t } = useTranslation()
  const titleId = useId()
  return (
    <Paper
      component="section"
      withBorder
      radius="md"
      p="lg"
      aria-labelledby={titleId}
      data-closing-part={part}
      data-state={state}
      tabIndex={-1}
      style={{ borderColor: BORDER[state], outline: 'none' }}
    >
      <Stack gap="sm">
        <Group gap="sm" justify="space-between">
          <Group gap="sm" wrap="nowrap">
            <span
              role="img"
              aria-label={t(`serviceOrderClosing.state.${state}`)}
              style={{
                flex: '0 0 auto',
                width: 24,
                height: 24,
                borderRadius: radius.full,
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: typography.badge.size,
                fontWeight: typography.microLabel.weight,
                ...DOT[state],
              }}
            >
              {state === 'done' ? <Check size={14} strokeWidth={3} aria-hidden="true" /> : number}
            </span>
            <h3 id={titleId} style={{ margin: 0, fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight }}>
              {title}
            </h3>
          </Group>
          {aside}
        </Group>
        {children}
      </Stack>
    </Paper>
  )
}
