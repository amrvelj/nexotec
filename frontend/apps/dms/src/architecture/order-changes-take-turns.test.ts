/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1689 — a page of a workshop order has one version, and its changes take turns
// (`modules/aftersales/orderTurns.ts`). A control that sends the order's version beside them has the user's own
// next press refused as «in der Zwischenzeit geändert». So each file of the module that sends `If-Match` sends it
// in a turn (`takeTurn`, or `write` of the order's billing), or says here why it needs none.

const MODULE = join(dirname(fileURLToPath(import.meta.url)), '..', 'modules', 'aftersales')

const OUTSIDE_THE_TURNS: Record<string, string> = {
  'components/ServiceOrderCreateDialog.tsx': 'the order was only just created: no page of it is open',
  'components/order-detail/PositionsTab.tsx': 'hands its requests to the two dialogs of OrderDialogs.tsx, which take the turn',
  'pages/ServiceOrderDetailPage.tsx': 'hands its one request to JobNameDialog, which takes the turn',
  'pages/WorkshopJobPage.tsx': "the technician's phone is a page of its own and holds its own buttons (KAN-1690)",
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : sources(path)
    return /\.tsx?$/.test(name) && !name.includes('.test.') ? [path] : []
  })
}

const sending = sources(MODULE)
  .map((path) => ({ file: relative(MODULE, path), text: readFileSync(path, 'utf8') }))
  .filter(({ text }) => text.includes("'If-Match'"))

describe('every change of a workshop order takes its turn (KAN-1689)', () => {
  it('reads files that send the version', () => {
    expect(sending.length).toBeGreaterThan(15)
  })

  it('sends the version in a turn, or is listed with its reason', () => {
    const beside = sending.filter(({ text }) => !/\.(takeTurn|write)\(|\.write$/m.test(text)).map(({ file }) => file)
    expect(beside.sort()).toEqual(Object.keys(OUTSIDE_THE_TURNS).sort())
  })
})
