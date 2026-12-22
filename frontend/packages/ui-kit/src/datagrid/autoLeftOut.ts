import { createContext } from "react";

/** The automatic columns the grid's width leaves out right now (ADR-377 (6)), handed by `DataGrid`
 * to what its toolbar holds: «Ansicht» shows them unticked with a hint, and a tick pins one on
 * (Anto, 22.12.2026, KAN-1305). Outside a `DataGrid`, none. */
export const AutoLeftOutContext = createContext<ReadonlySet<string>>(new Set());
