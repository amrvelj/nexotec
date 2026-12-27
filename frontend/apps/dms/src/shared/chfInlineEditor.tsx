import type { ReactNode } from 'react'
import { ChfInput, type ChfInputProps, type EditorRenderProps } from '@nexotec/ui-kit'
import { useInlineNumberEntry } from './useInlineNumberEntry'

function ChfEditor({ editor, ...props }: Partial<ChfInputProps> & { editor: EditorRenderProps }) {
  return <ChfInput {...props} {...useInlineNumberEntry(editor)} />
}

/**
 * The `renderEditor` of an `InlineEditField` that holds a CHF amount (KAN-168): grouped as it is typed
 * (`CHF 42'500`), never the API's raw `42500.00`; the two fixed decimals are the display value's. The draft
 * stays a decimal string («12500»; untouched, the API's own), so `onSave` receives what a plain text editor
 * gives it. A lone «-» or «.» is refused at the field, never saved as no amount (KAN-1797).
 */
export function chfInlineEditor(props: Partial<ChfInputProps> = {}): (editor: EditorRenderProps) => ReactNode {
  return (editor) => <ChfEditor {...props} editor={editor} />
}
