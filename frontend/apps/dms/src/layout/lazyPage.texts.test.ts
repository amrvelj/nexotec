// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'

// KAN-992 (ADR-293): a screen's chunk and its texts are fetched side by side,
// and the screen is handed to React only once both are in. Texts that cannot
// be fetched in the language or in English get the reload screen, as a chunk
// that cannot be fetched does (RouteSuspense.render.test.tsx shows that screen).
// Each test starts i18n afresh, as a page load does, with small text parts:
// `core` always reachable, `sales` as the test says.
const sales = vi.hoisted(() => ({ reachable: true, asked: 0 }))
const source = {
  loaders: Object.fromEntries(
    (['de', 'fr', 'it', 'en'] as const).map((language) => [
      language,
      {
        core: async () => ({ default: { common: { retry: `${language}: retry` } } }),
        sales: async () => {
          sales.asked += 1
          if (!sales.reachable) throw new Error('chunk not reachable')
          return { default: { salesList: { title: `${language}: sales` } } }
        },
      },
    ]),
  ),
  partOf: { common: 'core', salesList: 'sales' },
}

async function pageLoad() {
  window.localStorage.clear()
  vi.resetModules()
  const i18n = await import('../i18n')
  await i18n.fetchTextsWith(source as unknown as Parameters<typeof i18n.fetchTextsWith>[0])
  const { loadScreen, ChunkLoadError } = await import('./lazyPage')
  return { i18n: i18n.default, loadScreen, ChunkLoadError }
}

const Screen = () => null

describe('a screen loads with its texts (KAN-992)', () => {
  it('resolves once the chunk and the parts it names are in', async () => {
    sales.reachable = true
    sales.asked = 0
    const { i18n, loadScreen } = await pageLoad()
    const loaded = await loadScreen(async () => ({ Screen }), 'Screen', ['sales'])
    expect(loaded.default).toBe(Screen)
    expect(i18n.t('salesList.title')).toBe('de: sales')
    expect(sales.asked).toBe(1)
  })

  it('a screen that names no part waits for every part', async () => {
    sales.reachable = true
    sales.asked = 0
    const { i18n, loadScreen } = await pageLoad()
    await loadScreen(async () => ({ Screen }), 'Screen')
    expect(sales.asked).toBe(1)
    expect(i18n.t('salesList.title')).toBe('de: sales')
  })

  it('a screen that names only core fetches no other part', async () => {
    sales.reachable = true
    sales.asked = 0
    const { loadScreen } = await pageLoad()
    await loadScreen(async () => ({ Screen }), 'Screen', [] as never[])
    expect(sales.asked).toBe(0)
  })

  it('texts that cannot be fetched in the language or in English reject with ChunkLoadError', async () => {
    sales.reachable = false
    sales.asked = 0
    const { loadScreen, ChunkLoadError } = await pageLoad()
    await expect(loadScreen(async () => ({ Screen }), 'Screen', ['sales'] as never[])).rejects.toBeInstanceOf(ChunkLoadError)
    // German's part and then English's, each read three times.
    expect(sales.asked).toBe(6)
  })
})
