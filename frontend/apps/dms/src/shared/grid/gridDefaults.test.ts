import { describe, expect, it } from 'vitest'
import gridSchemas from '../../api/gridSchemas.json'
import type { GridSchemaRead } from '../../api/types'
import { defaultVisibilityOf } from './gridDefaults'

const PATH = '/v1/contacts'
const BUNDLED = gridSchemas[PATH].fields

describe('defaultVisibilityOf (KAN-946)', () => {
  it('says the bundled registry’s defaults while the served schema has not answered', () => {
    const defaults = defaultVisibilityOf(undefined, PATH)
    expect([...defaults]).toEqual(BUNDLED.map((f) => [f.field, f.defaultVisible]))
    // Both kinds are there, so the list shows a subset: neither every column nor none.
    expect(new Set(defaults.values())).toEqual(new Set([true, false]))
  })

  it('takes the served schema once it is there, also where a newer server disagrees with the bundle', () => {
    const [first] = BUNDLED
    const served = { fields: [{ ...first, defaultVisible: !first.defaultVisible }] } as GridSchemaRead
    // A field the served registry no longer has is unknown, never the bundle's.
    expect([...defaultVisibilityOf(served, PATH)]).toEqual([[first.field, !first.defaultVisible]])
  })

  it('refuses a list the bundle does not name, when it is compiled', () => {
    // @ts-expect-error — not a list endpoint of api/gridSchemas.json
    expect(() => defaultVisibilityOf(undefined, '/v1/contact')).toThrow()
  })
})
