import { useCallback, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { DiscardQuestion, useOverlayCloseGuard } from '@nexotec/ui-kit'

/**
 * KAN-1286 (ADR-401; Anto, 21.12.2026): a process's way out asks «Eingaben verwerfen?» · «Verwerfen» /
 * «Weiter bearbeiten» before it discards what was typed — and only then: nothing typed, it goes at
 * once. `leave(then)` runs `then` now or once the user chose «Verwerfen». Inside an overlay layer
 * the layer's own close button and Escape ask the same (`useOverlayCloseGuard`), and «Verwerfen»
 * then runs `closeOverlay`.
 */
export function useDiscardQuestion(
  dirty: boolean,
  closeOverlay?: () => void,
): { leave: (then: () => void) => void; question: ReactNode } {
  const { t } = useTranslation()
  const [opened, setOpened] = useState(false)
  const pending = useRef<(() => void) | null>(null)

  const leave = useCallback(
    (then: () => void) => {
      if (!dirty) {
        then()
        return
      }
      pending.current = then
      setOpened(true)
    },
    [dirty],
  )

  useOverlayCloseGuard(
    dirty && closeOverlay
      ? () => {
          leave(closeOverlay)
          return false
        }
      : null,
  )

  const question = (
    <DiscardQuestion
      opened={opened}
      title={t('common.discardQuestion.title')}
      discardLabel={t('common.discardQuestion.discard')}
      keepLabel={t('common.discardQuestion.keep')}
      onDiscard={() => {
        setOpened(false)
        const then = pending.current
        pending.current = null
        then?.()
      }}
      onKeep={() => {
        setOpened(false)
        pending.current = null
      }}
    />
  )
  return { leave, question }
}
