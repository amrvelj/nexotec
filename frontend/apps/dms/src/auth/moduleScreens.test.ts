import { describe, expect, it } from 'vitest'
import type { ReadableModule } from '../api/types'
import { isModuleScreen, readsScreen } from './moduleScreens'

// KAN-872: one question, «does this session read that screen», asked by the sidebar, the route
// guard, the global search and every reading one module's page makes in another.
describe('readsScreen', () => {
  const session: ReadableModule[] = [
    { module: 'stock', withPrices: false },
    { module: 'workshop', withPrices: true, unreadableCapabilities: ['planner', 'service_packages'] },
  ]

  it('reads a screen of a listed module, with prices or without', () => {
    expect(readsScreen(session, '/stock')).toBe(true)
    expect(readsScreen(session, '/aftersales')).toBe(true)
    expect(readsScreen(session, '/parts')).toBe(true)
  })

  it('does not read a module the session does not list', () => {
    expect(readsScreen(session, '/sales')).toBe(false)
    expect(readsScreen(session, '/valuations')).toBe(false)
    expect(readsScreen([], '/stock')).toBe(false)
  })

  it('does not read a screen whose own row is closed within its module', () => {
    expect(readsScreen(session, '/planner')).toBe(false)
  })

  it('knows its screens by their address alone', () => {
    expect(isModuleScreen('/stock')).toBe(true)
    expect(isModuleScreen('/contacts')).toBe(false)
    expect(isModuleScreen('toString')).toBe(false)
  })
})
