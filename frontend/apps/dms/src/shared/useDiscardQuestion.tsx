import { useCallback, useRef, useState, type ReactNode, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { DiscardQuestion, hasOpenEntry, useOverlayCloseGuard } from '@nexotec/ui-kit'
import { useTypedEntries } from './typedEntries'

/**
 * KAN-1286 (ADR-401; Anto, 21.12.2026): a process's way out asks «Eingaben verwerfen?» · «Verwerfen» /
 * «Weiter bearbeiten» before it discards what was typed — and only then: nothing typed, it goes at
 * once. `leave(then)` runs `then` now or once the user chose «Verwerfen». Inside an overlay layer
 * the layer's own close button and Escape ask the same (`useOverlayCloseGuard`), and «Verwerfen»
 * then runs `closeOverlay`. `form`: where the date and time fields are; a text in one of them that
 * the caller does not have yet (half typed, or refused) counts as typed too (KAN-1045).
 *
 * A switch of the Betrieb asks the same question (KAN-1655), from the shell: `useTypedEntries`.
 */
export function useDiscardQuestion(
  dirty: boolean,
  closeOverlay?: () => void,
  form?: RefObject<HTMLElement | null>,
): { leave: (then: () => void) => void; question: ReactNode } {
  useTypedEntries(dirty)
  // Asked in the moment of leaving: what stands in a field is known to the field alone.
  const isTyped = useCallback(() => dirty || hasOpenEntry(form?.current), [dirty, form])
  const { leave, question } = useQuestionBefore(isTyped)

  useOverlayCloseGuard(
    closeOverlay
      ? () => {
          if (!isTyped()) return true
          leave(closeOverlay)
          return false
        }
      : null,
  )
  return { leave, question }
}

/** The question itself, for a way out that `isTyped` judges in the moment it is taken. */
export function useQuestionBefore(isTyped: () => boolean): { leave: (then: () => void) => void; question: ReactNode } {
  const { t } = useTranslation()
  const [opened, setOpened] = useState(false)
  const pending = useRef<(() => void) | null>(null)

  const leave = useCallback(
    (then: () => void) => {
      if (!isTyped()) {
        then()
        return
      }
      pending.current = then
      setOpened(true)
    },
    [isTyped],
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
