/**
 * KAN-578 (Anto, 2026-11-07, option A) — the «Fahrzeug» column is the stock
 * grids' primary column (UI/UX Specification § Anatomy: the name, never
 * hideable), so it opens wide enough for make + model + version («Škoda
 * Octavia Combi 2.0 TDI RS 4x4») instead of an even share of the row
 * (~140 px at 1440 px). The same width as the Users list's primary column.
 * A width the user set in the column panel still wins (the kit's
 * `columnLayout.widths` override `meta.width`).
 */
export const STOCK_VEHICLE_COLUMN_WIDTH = 300


/** KAN-1205 (Anto, 22.12.2026: «Fahrzeug starts at 240 px», then «Whole values, small scroll»): the
 * own stock list on the new grid starts its «Fahrzeug» narrower than KAN-578's 300 px and grows from
 * here into any spare width; a long name ends in «…» with its full text on hover. Every other column
 * holds its longest value and heading, so at 1600 px with the sidebar open the grid scrolls sideways.
 * The group grid keeps 300 px. */
export const STOCK_LIST_VEHICLE_COLUMN_WIDTH = 240
