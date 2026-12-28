import type { ReactNode } from "react";
import type { EditorRenderProps } from "../detail/InlineEditField";
import { ChfInput, type ChfInputProps } from "../format/ChfInput";

/** A `ChfInput` as the editor of an `InlineEditField`, for the kit's tests. The app's is
 * `shared/chfInlineEditor.tsx`, which also refuses a lone «-». */
export function chfEditor(props: Partial<ChfInputProps> = {}): (editor: EditorRenderProps) => ReactNode {
  return ({ value, onChange, onKeyDown, onBlur, autoFocus }) => (
    <ChfInput {...props} value={value} autoFocus={autoFocus} onChange={(next) => onChange(String(next))} onKeyDown={onKeyDown} onBlur={() => onBlur()} />
  );
}
