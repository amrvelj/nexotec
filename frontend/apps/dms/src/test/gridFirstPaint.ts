import { expect } from 'vitest'
import { act, screen, waitFor } from '@testing-library/react'
import gridSchemas from '../api/gridSchemas.json'
import type { GridSchemaPath } from '../shared/grid/gridDefaults'
import { installFakeBackend, unansweredFakeRequests, type FakeRoute } from './fakeBackend'

// KAN-946 — a grid shows its default columns from the first paint, not only its locked ones until
// `…/grid-schema` answers. One check for every list on the list-query layer: the served schema is
// held back, the headings are read, then it is let go and the headings must not have moved.

/** The headings' texts, without the place in the order that a heading of a two-column sort shows. */
function headings(): string[] {
  return screen
    .getAllByRole('columnheader')
    .map((heading) => (heading.textContent ?? '').replace(/\d+$/, '').trim())
    .filter((text) => text !== '')
}

/** `path` is the list as `api/gridSchemas.json` names it, `listPath` its requests' pathname and
 * `defaults` headings of columns that show by default without being locked. `open` renders the
 * grid (and opens its tab, if it has one) and may wait for anything but the schema. */
export async function expectDefaultColumnsFromTheFirstPaint({
  path,
  schemaPath,
  listPath,
  routes,
  open,
  defaults,
}: {
  path: GridSchemaPath
  schemaPath: RegExp
  listPath: RegExp
  routes: FakeRoute[]
  open: () => void | Promise<void>
  defaults: string[]
}) {
  let answer: (schema: unknown) => void = () => {}
  const held = new Promise((resolve) => {
    answer = resolve
  })
  const backend = installFakeBackend([{ method: 'GET', match: schemaPath, handler: () => held }, ...routes])
  // The rows' own reads: not a tab's one-row count, nor the Users screen's colleagues, 100 a page.
  const listReads = () => backend.callsTo(listPath, 'GET').filter((call) => !['1', '100'].includes(call.params.get('limit') ?? ''))
  await open()
  await screen.findAllByRole('columnheader')
  await waitFor(() => expect(backend.callsTo(schemaPath, 'GET')).toHaveLength(1))

  const before = headings()
  expect(before).toEqual(expect.arrayContaining(defaults))
  // The rows still wait for the served schema: it decides what may be sorted and filtered.
  expect(listReads()).toEqual([])

  await act(async () => {
    answer(gridSchemas[path])
    await held
  })
  await waitFor(() => expect(listReads()).not.toEqual([]))
  await waitFor(() => expect(unansweredFakeRequests()).toEqual([]))
  expect(headings()).toEqual(before)
}
