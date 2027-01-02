import { columnIdOf } from "./columnLayout";
import { FILTER_SIGN_ROOM, HEADER_PADDING_X } from "./DataGridHeader";
import { type GridColumnDef } from "./types";

// A sized column is never narrower than its heading, in whatever language (KAN-1833; the rule KAN-578 gave the
// columns without a width). An unsized column's heading is measured once it is drawn; a sized one's width is part of
// the layout before that (the frozen columns' offsets, which automatic columns fit), so it is worked out from the text.

/** A heading as `DataGridHeader` draws it: bold capitals at 11 px, 0.7 px between them, the sort sign (14 px) after a 4 px gap. */
const FONT_SIZE = 11;
const LETTER_SPACING = 0.7;
const SORT_SIGN_ROOM = 18;
/** What a long heading may need beyond the table below: 1 px was the least room left over in Liberation Sans. */
const SLACK = 3;

/** A bold capital's advance in em, by its letter without its accent: Arial's, which a computer without the stack's other
 * fonts draws (Liberation Sans has the same widths); M and the digits are Inter's, which draws them wider. Measured
 * in those two (KAN-1833); a much wider fallback (DejaVu Sans) still cuts a long heading. */
const CAPITAL_EM = new Map<string, number>(
  (
    [
      [" .,:;/|'’·ªI", 0.28],
      ["-()°", 0.4],
      ["J", 0.56],
      ["FLTZ", 0.62],
      ["EPSVXY0123456789", 0.67],
      ["ABCDHKNRU", 0.73],
      ["GOQ", 0.78],
      ["M", 0.9],
      ["W%", 0.95],
    ] as const
  ).flatMap(([letters, em]) => [...letters].map((letter) => [letter, em] as const)),
);
const OTHER_EM = 0.78;

/** The width a sized column needs for its heading to stand whole inside its own cell. On a right-aligned column the
 * filter sign's room lies before the text; on a left-aligned one the text may run under it. */
export function columnWidthForHeading(
  label: string,
  { align = "left", sortable = false, filterable = false }: { align?: "left" | "right"; sortable?: boolean; filterable?: boolean } = {},
): number {
  const letters = [...label.toUpperCase().normalize("NFD").replace(/\p{M}/gu, "")];
  const text = letters.reduce((sum, letter) => sum + (CAPITAL_EM.get(letter) ?? OTHER_EM) * FONT_SIZE + LETTER_SPACING, 0);
  const before = HEADER_PADDING_X / 2 + (align === "right" && filterable ? FILTER_SIGN_ROOM : 0);
  return Math.ceil(before + text + (sortable ? SORT_SIGN_ROOM : 0) + SLACK);
}

/** The columns, a sized one widened to its heading where its `meta.width` is less. The user's own width
 * (the column layout) is applied after this and stands as it was dragged. */
export function withWholeHeadings<T>(
  columns: GridColumnDef<T>[],
  { sortable, filterable }: { sortable: (column: GridColumnDef<T>) => boolean; filterable: (columnId: string) => boolean },
): GridColumnDef<T>[] {
  return columns.map((column) => {
    const width = column.meta?.width;
    if (width === undefined || typeof column.header !== "string") return column;
    const needed = columnWidthForHeading(column.header, {
      align: column.meta?.align,
      sortable: sortable(column),
      filterable: filterable(columnIdOf(column)),
    });
    return needed > width ? { ...column, meta: { ...column.meta, width: needed } } : column;
  });
}
