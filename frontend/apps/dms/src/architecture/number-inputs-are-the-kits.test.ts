/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1718 — a number field is the kit's `NumberInput` or `ChfInput`. Mantine's own reads a pasted «0,5»
// as 5 and «1.234,50» as 1.23; the kit's reads what the text stands for, or refuses it in words.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const KIT_ROOT = join(APP_ROOT, '../../../packages/ui-kit/src')

/** Where Mantine's own belongs: the theme's defaults for it, and the kit's field built on it. */
const BUILT_ON_IT = ['theme.ts', 'format/NumberInput.tsx']

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'node_modules' ? [] : sources(path)
    return /\.tsx?$/.test(name) && !name.includes('.test.') ? [path] : []
  })
}

/** Whether `source` takes Mantine's `NumberInput` itself; its types alone are no field. */
function takesMantines(source: string): boolean {
  return [...source.matchAll(/import\s+(type\s+)?\{([^}]*)\}\s*from\s*['"]@mantine\/core['"]/g)].some(
    ([, typeOnly, names]) => !typeOnly && names.split(',').some((name) => /^NumberInput(\s+as\s|$)/.test(name.trim())),
  )
}

describe("every number field is the kit's (KAN-1718)", () => {
  it("neither the app nor the kit imports Mantine's NumberInput", () => {
    const app = sources(APP_ROOT).filter((path) => takesMantines(readFileSync(path, 'utf8')))
    expect(app.map((path) => relative(APP_ROOT, path))).toEqual([])
    const kit = sources(KIT_ROOT).filter((path) => takesMantines(readFileSync(path, 'utf8')))
    expect(kit.map((path) => relative(KIT_ROOT, path)).sort()).toEqual([...BUILT_ON_IT].sort())
  })

  it('sees the import however it is written', () => {
    expect(takesMantines("import { Group, NumberInput, Stack } from '@mantine/core'")).toBe(true)
    expect(takesMantines('import {\n  Group,\n  NumberInput as Field,\n} from "@mantine/core";')).toBe(true)
    expect(takesMantines("import { type NumberInputProps, Group } from '@mantine/core'")).toBe(false)
    expect(takesMantines("import { NumberInput } from '@nexotec/ui-kit'")).toBe(false)
  })
})
