/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { CHUNK_GROUPS, DEPENDENCY, ICONS, REACT } from '../../chunkGroups'

// KAN-991: the files every visit loads are grouped by kind (chunkGroups.ts).
// A pattern that catches one package too many moves that package into the
// first download of every visit, and a group without `$initial` pulls code
// only some screens use into it. The build would still pass; this does not.
// It holds the declaration, not the build's output: the file list of a build
// is measured in the PR that changes a group.

const APP = join(dirname(fileURLToPath(import.meta.url)), '..', '..')
const inNodeModules = (path: string) => `/repo/frontend/node_modules/${path}`

describe('the chunk groups of the production build', () => {
  it('the build uses the declared groups', () => {
    expect(readFileSync(join(APP, 'vite.config.ts'), 'utf-8')).toMatch(
      /output:\s*\{\s*codeSplitting:\s*\{\s*groups:\s*CHUNK_GROUPS\s*\}\s*\}/,
    )
  })

  it('names four groups, the narrower one first', () => {
    const byPriority = [...CHUNK_GROUPS].sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0))
    expect(byPriority.map((group) => group.name)).toEqual(['react', 'icons', 'vendor', 'start'])
    // No two groups compete at one priority, where the order in the list would decide.
    expect(new Set(CHUNK_GROUPS.map((group) => group.priority)).size).toBe(CHUNK_GROUPS.length)
  })

  it('only react and icons take modules the entry does not reach', () => {
    const whole = CHUNK_GROUPS.filter((group) => !group.tags?.includes('$initial'))
    expect(whole.map((group) => group.name)).toEqual(['react', 'icons'])
    // Both are held to one package family by a pattern, never open-ended.
    expect(whole.map((group) => group.test)).toEqual([REACT, ICONS])
  })

  it('the react pattern takes React and nothing named after it', () => {
    for (const path of ['react/index.js', 'react/jsx-runtime.js', 'react-dom/client.js', 'scheduler/index.js']) {
      expect(REACT.test(inNodeModules(path)), path).toBe(true)
    }
    expect(REACT.test('C:\\repo\\frontend\\node_modules\\react-dom\\client.js')).toBe(true)
    for (const path of [
      'react-i18next/dist/es/index.js',
      'react-router/dist/index.mjs',
      'react-router-dom/dist/index.mjs',
      '@tanstack/react-query/build/modern/index.js',
      '@tanstack/react-table/build/lib/index.mjs',
      'lucide-react/dist/esm/icons/car.js',
      '@mantine/core/esm/index.mjs',
    ]) {
      expect(REACT.test(inNodeModules(path)), path).toBe(false)
    }
  })

  it('the icons pattern takes lucide and nothing else', () => {
    expect(ICONS.test(inNodeModules('lucide-react/dist/esm/icons/car.js'))).toBe(true)
    expect(ICONS.test(inNodeModules('lucide-react/dist/esm/createLucideIcon.js'))).toBe(true)
    expect(ICONS.test('C:\\repo\\frontend\\node_modules\\lucide-react\\dist\\esm\\icons\\car.js')).toBe(true)
    for (const path of ['react/index.js', '@mantine/core/esm/index.mjs', 'lucide/dist/esm/icons/car.js']) {
      expect(ICONS.test(inNodeModules(path)), path).toBe(false)
    }
  })

  it("the vendor pattern takes dependencies, never the app's or the UI kit's own source", () => {
    expect(DEPENDENCY.test(inNodeModules('@mantine/core/esm/index.mjs'))).toBe(true)
    expect(DEPENDENCY.test('/repo/frontend/apps/dms/src/App.tsx')).toBe(false)
    expect(DEPENDENCY.test('/repo/frontend/packages/ui-kit/src/index.ts')).toBe(false)
  })
})
