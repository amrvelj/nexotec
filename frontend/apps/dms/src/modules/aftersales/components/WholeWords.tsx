import { Fragment } from 'react'

/** KAN-1228: a label shown so that no word of it breaks inside itself — a browser would break a
 * vehicle number («F-000037») or a make («Mercedes-Benz») at its hyphen. Each word is kept whole on
 * one line; a line breaks only between words, so a long label still wraps («NXTDRV… · F-000037»
 * between its parts). The text is unchanged. */
export function WholeWords({ text }: { text: string }) {
  return text.split(/(\s+)/).map((piece, index) =>
    piece === '' || /^\s+$/.test(piece) ? (
      <Fragment key={index}>{piece}</Fragment>
    ) : (
      <span key={index} data-whole-word="" style={{ whiteSpace: 'nowrap' }}>
        {piece}
      </span>
    ),
  )
}
