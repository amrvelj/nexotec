import type { FocusEvent, KeyboardEvent } from 'react'
import type { EditorRenderProps } from '@nexotec/ui-kit'
import { entryText } from './numberEntry'
import { useOptionalNumberEntry } from './useOptionalNumberEntry'

/**
 * KAN-1712, KAN-1797 — a number field as the editor of an `InlineEditField`: `{...useInlineNumberEntry(editor)}`.
 * An emptied field saves «no figure», and the input empties a lone «-» or «.» as it is left. So such an entry
 * is refused at the field (`useOptionalNumberEntry`), and ends the edit neither with Enter nor by leaving it.
 */
export function useInlineNumberEntry(editor: EditorRenderProps, options?: { whole?: boolean }) {
  const entry = useOptionalNumberEntry(editor.value, (next) => editor.onChange(entryText(next)), options).field()
  return {
    ...entry,
    size: 'xs',
    autoFocus: editor.autoFocus,
    onKeyDown: (event: KeyboardEvent<HTMLInputElement>) => {
      entry.onKeyDown(event)
      if (!event.isPropagationStopped()) editor.onKeyDown(event)
    },
    onBlur: (event: FocusEvent) => {
      if (entry.onBlur()) event.stopPropagation()
      else editor.onBlur()
    },
  } as const
}
