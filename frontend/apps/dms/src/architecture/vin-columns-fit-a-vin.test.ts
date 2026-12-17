import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-1178 exit criterion 2: a VIN column is wide enough for its 17 characters by default
// (`meta.fitChars: VIN_LENGTH`). The review found two VIN columns the first cut missed
// (Valuations, the Stock list's trade-in VIN): every grid column whose id names a VIN is held
// to it here, a new one included.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return productionTsx(path)
    return /\.tsx$/.test(name) && !/\.test\.tsx$/.test(name) ? [path] : []
  })
}

/** Each column object (`{ id: '…vin…', … meta: { … } }`) whose id names a VIN, with the text up
 * to the end of its `meta`. */
function vinColumns(source: string): { id: string; text: string }[] {
  const found: { id: string; text: string }[] = []
  const pattern = /id:\s*'([A-Za-z]*(?:vin|Vin))'/g
  for (let match = pattern.exec(source); match; match = pattern.exec(source)) {
    const rest = source.slice(match.index, match.index + 600)
    const meta = /meta:\s*\{[^}]*\}/.exec(rest)
    const nextColumn = rest.slice(1).search(/\bid:\s*'/)
    const text = meta && (nextColumn < 0 || meta.index < nextColumn + 1) ? meta[0] : ''
    found.push({ id: match[1], text })
  }
  return found
}

describe('a VIN column fits a VIN', () => {
  const columns = productionTsx(join(APP_ROOT, 'modules')).flatMap((file) =>
    vinColumns(readFileSync(file, 'utf8')).map((column) => ({ ...column, file: relative(APP_ROOT, file) })),
  )

  it('finds the VIN columns it guards', () => {
    expect(columns.length).toBeGreaterThanOrEqual(6)
  })

  it.each(columns.map((c) => [`${c.file} · ${c.id}`, c] as const))('%s sizes for VIN_LENGTH', (_name, column) => {
    expect(column.text, `${column.file} ${column.id}: meta`).toMatch(/fitChars:\s*VIN_LENGTH/)
  })
})
