/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build, type Rolldown } from 'vite'
import { CHUNK_GROUPS, DEPENDENCY, ICONS, LOCALE, REACT, VENDOR } from '../../chunkGroups'

// KAN-991 (ADR-280): the code every visit loads is grouped by kind
// (chunkGroups.ts). Two things go wrong silently, and the build still passes:
// a pattern or group that catches too much moves code into the first download
// of every visit, and a group the bundler merges into the entry makes every
// screen's file import the entry, so that one edited screen renames most of
// the build and every browser downloads it again. The first half of this
// file holds the declaration; the second builds the app (in memory, about two
// seconds) and holds what came out.

const APP = join(dirname(fileURLToPath(import.meta.url)), '..', '..')
const inNodeModules = (path: string) => `/repo/frontend/node_modules/${path}`
const group = (name: string) => CHUNK_GROUPS.find((candidate) => candidate.name === name)

describe('the declared chunk groups', () => {
  it('names four groups, the narrower one first', () => {
    const byPriority = [...CHUNK_GROUPS].sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0))
    expect(byPriority.map((entry) => entry.name)).toEqual(['react', 'icons', 'vendor', 'shared'])
    // No two groups compete at one priority, where the order in the list would decide.
    expect(new Set(CHUNK_GROUPS.map((entry) => entry.priority)).size).toBe(CHUNK_GROUPS.length)
  })

  it('only react takes modules the entry does not reach', () => {
    const whole = CHUNK_GROUPS.filter((entry) => !entry.tags?.includes('$initial'))
    expect(whole.map((entry) => entry.name)).toEqual(['react'])
    // Held to one package family by a pattern, never open-ended.
    expect(whole.map((entry) => entry.test)).toEqual([REACT])
  })

  it('every group but shared is held to its pattern', () => {
    expect(group('icons')?.test).toBe(ICONS)
    expect(group('vendor')?.test).toBe(VENDOR)
    expect(group('shared')?.test).toBeUndefined()
  })

  it('icons and shared take only what a lazily loaded screen uses too', () => {
    // Without it, icons only the shell shows join the group, and a new icon
    // in the shell renames every file that imports `icons`.
    expect(group('icons')?.minShareCount).toBe(2)
    // Without it, the bundler merges the group into the entry.
    expect(group('shared')?.minShareCount).toBe(2)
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

  it("the vendor pattern takes dependencies, never the icons, the app's or the UI kit's own source", () => {
    for (const pattern of [DEPENDENCY, VENDOR]) {
      expect(pattern.test(inNodeModules('@mantine/core/esm/index.mjs'))).toBe(true)
      expect(pattern.test('C:\\repo\\frontend\\node_modules\\@mantine\\core\\esm\\index.mjs')).toBe(true)
      expect(pattern.test('/repo/frontend/apps/dms/src/App.tsx')).toBe(false)
      expect(pattern.test('/repo/frontend/packages/ui-kit/src/index.ts')).toBe(false)
    }
    // An icon only the entry uses must stay in the entry, not land in vendor:
    // there a new icon in the shell would rename every file that imports vendor.
    expect(DEPENDENCY.test(inNodeModules('lucide-react/dist/esm/icons/car.js'))).toBe(true)
    expect(VENDOR.test(inNodeModules('lucide-react/dist/esm/icons/car.js'))).toBe(false)
    expect(VENDOR.test('C:\\repo\\frontend\\node_modules\\lucide-react\\dist\\esm\\icons\\car.js')).toBe(false)
    expect(VENDOR.test(inNodeModules('lucide/dist/esm/icons/car.js'))).toBe(true)
  })

  it('no group takes the texts, and the locale pattern is the text bundles and nothing else of the app', () => {
    // KAN-992: no language is start-up code, so none is in a group.
    expect(CHUNK_GROUPS.filter((entry) => entry.test === LOCALE || entry.name === 'locale')).toEqual([])
    expect(LOCALE.test('/repo/frontend/apps/dms/src/i18n/locales/en.ts')).toBe(true)
    expect(LOCALE.test('/repo/frontend/apps/dms/src/i18n/locales/en/common.json')).toBe(true)
    expect(LOCALE.test('/repo/frontend/apps/dms/src/i18n/index.ts')).toBe(false)
    expect(LOCALE.test('/repo/frontend/apps/dms/src/pages/LoginPage.tsx')).toBe(false)
  })
})

describe('the chunks of a production build', () => {
  let chunks: Rolldown.OutputChunk[]
  let html: string
  const named = (name: string) => chunks.filter((chunk) => chunk.name === name)
  const only = (name: string) => {
    const found = named(name)
    expect(found.map((chunk) => chunk.fileName), name).toHaveLength(1)
    return found[0]
  }
  const fromApp = (id: string) => !DEPENDENCY.test(id) && !id.startsWith('\0')

  beforeAll(async () => {
    // The test runner sets NODE_ENV to "test", and a build follows NODE_ENV:
    // without this it would bundle React's development code, which is not
    // what ships.
    vi.stubEnv('NODE_ENV', 'production')
    let result: Awaited<ReturnType<typeof build>>
    try {
      result = await build({ root: APP, configFile: join(APP, 'vite.config.ts'), logLevel: 'silent', build: { write: false } })
    } finally {
      vi.unstubAllEnvs()
    }
    const output = (Array.isArray(result) ? result[0] : (result as Rolldown.RolldownOutput)).output
    chunks = output.filter((file): file is Rolldown.OutputChunk => file.type === 'chunk')
    const page = output.find((file) => file.type === 'asset' && file.fileName === 'index.html')
    html = String(page && page.type === 'asset' ? page.source : '')
  })

  it('is the build that ships, not a development build', () => {
    const modules = chunks.flatMap((chunk) => chunk.moduleIds)
    expect(modules.filter((id) => /\.development\.[cm]?js$/.test(id))).toEqual([])
    expect(modules.some((id) => /[\\/]react[\\/]cjs[\\/]react\.production\.js$/.test(id))).toBe(true)
  })

  it('nothing imports the entry file', () => {
    // The entry names every lazily loaded screen's file, so it is renamed
    // whenever one of them changes. A file that imports it is renamed with it.
    const entries = chunks.filter((chunk) => chunk.isEntry)
    expect(entries).toHaveLength(1)
    const importers = chunks.filter((chunk) => chunk.imports.includes(entries[0].fileName))
    expect(importers.map((chunk) => chunk.fileName)).toEqual([])
  })

  it('the page preloads the four groups and the bundler runtime, nothing else', () => {
    const preloaded = [...html.matchAll(/<link rel="modulepreload"[^>]*href="\/([^"]+)"/g)].map((match) => match[1])
    const names = preloaded.map((fileName) => chunks.find((chunk) => chunk.fileName === fileName)?.name)
    expect([...names].sort()).toEqual(['icons', 'react', 'rolldown-runtime', 'shared', 'vendor'])
  })

  it('each group is one file and holds its own kind', () => {
    expect(only('react').moduleIds.filter((id) => !REACT.test(id))).toEqual([])
    expect(only('icons').moduleIds.filter((id) => !ICONS.test(id))).toEqual([])
    expect(only('vendor').moduleIds.filter(fromApp)).toEqual([])
    expect(only('shared').moduleIds.filter((id) => DEPENDENCY.test(id))).toEqual([])
  })

  it('React is in no other file, and no icon is in vendor or shared', () => {
    const reactElsewhere = chunks.filter((chunk) => chunk.name !== 'react').flatMap((chunk) => chunk.moduleIds.filter((id) => REACT.test(id)))
    expect(reactElsewhere).toEqual([])
    // An icon is in `icons` (the entry and a screen use it), in the entry
    // (only the shell shows it) or with the screens that use it.
    const misplaced = [...named('vendor'), ...named('shared')].flatMap((chunk) => chunk.moduleIds.filter((id) => ICONS.test(id)))
    expect(misplaced).toEqual([])
  })

  it('no language is start-up code: each is one file of its own, fetched on demand', () => {
    // KAN-992: English, the fallback, included. What the page loads before
    // any code of ours runs is the entry and every file it imports, directly
    // or through another.
    const byFileName = new Map(chunks.map((chunk) => [chunk.fileName, chunk]))
    const startUp = new Set<Rolldown.OutputChunk>()
    const reach = (chunk: Rolldown.OutputChunk | undefined) => {
      if (!chunk || startUp.has(chunk)) return
      startUp.add(chunk)
      chunk.imports.forEach((fileName) => reach(byFileName.get(fileName)))
    }
    chunks.filter((chunk) => chunk.isEntry).forEach(reach)
    expect([...startUp].map((chunk) => chunk.name).sort()).toEqual(['icons', 'index', 'react', 'rolldown-runtime', 'shared', 'vendor'])
    const texts = (chunk: Rolldown.OutputChunk) => chunk.moduleIds.filter((id) => LOCALE.test(id))
    expect([...startUp].flatMap(texts)).toEqual([])

    const withTexts = chunks.filter((chunk) => texts(chunk).length > 0)
    expect(withTexts.map((chunk) => chunk.name).sort()).toEqual(['de', 'en', 'fr', 'it'])
    for (const chunk of withTexts) {
      // Its own language and nothing else, …
      const language = new RegExp(`[\\\\/]locales[\\\\/]${chunk.name}([\\\\/]|\\.ts$)`)
      expect(chunk.moduleIds.filter((id) => !language.test(id)), chunk.name).toEqual([])
      // … reached by a dynamic import only: no file loads it on the way to another.
      expect(chunk.isDynamicEntry, chunk.name).toBe(true)
      expect(chunks.filter((other) => other.imports.includes(chunk.fileName)).map((other) => other.fileName), chunk.name).toEqual([])
      // … and named by the entry alone (src/i18n/bundleLoaders.ts). A file
      // that names it is renamed with every changed text, and so is every
      // file that imports that one: from `shared` it was 121 of 186 files.
      const namedBy = chunks.filter((other) => other.dynamicImports.includes(chunk.fileName))
      expect(namedBy.map((other) => (other.isEntry ? 'the entry' : other.fileName)), chunk.name).toEqual(['the entry'])
    }
  })

  it('no start-up file holds a screen that loads on demand', () => {
    // KAN-233: the sign-in is the one page of the first download (lazy-routes.test.ts).
    const startUp = chunks.filter((chunk) => chunk.isEntry || ['vendor', 'shared'].includes(chunk.name))
    // A screen is a file named …Page.tsx; pages/auth/AuthScreen.tsx is the sign-in's own frame.
    const pages = startUp.flatMap((chunk) => chunk.moduleIds.filter((id) => /[\\/]src[\\/].*Page\.tsx$/.test(id)))
    expect(pages.map((id) => id.replace(/^.*[\\/]src[\\/]/, 'src/'))).toEqual(['src/pages/LoginPage.tsx'])
  })
})
