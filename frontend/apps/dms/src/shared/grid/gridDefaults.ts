import bundledSchemas from '../../api/gridSchemas.json'
import type { GridSchemaRead } from '../../api/types'

// KAN-946 (ADR-446): a grid shows its default columns from the first paint. Which columns
// those are is the endpoint's served registry (`GET …/grid-schema`, ADR-179); until it has
// answered, the copy generated from the same registry (`make generate-frontend-types`, kept
// current by tests/test_kan461_grid_schemas_file.py) says it. Only the default visibility: what
// sorts and filters waits for the served schema, which may withhold a figure (ADR-370).
//
// A file of its own, not part of gridSchema.ts: the `*Options.ts` files import that one, and
// screens without a grid load them — the bundled copy (61 kB built, 6 kB gzipped) goes only where a
// grid reads its defaults, and never into the start-up files (chunk-groups.test.ts).

/** The list endpoint a grid reads, as `api/gridSchemas.json` names it. */
export type GridSchemaPath = keyof typeof bundledSchemas

/** Each field of the endpoint's registry, and whether its column shows by default. */
export function defaultVisibilityOf(served: GridSchemaRead | undefined, path: GridSchemaPath): ReadonlyMap<string, boolean> {
  const fields = served?.fields ?? bundledSchemas[path].fields
  return new Map(fields.map((field) => [field.field, field.defaultVisible]))
}
