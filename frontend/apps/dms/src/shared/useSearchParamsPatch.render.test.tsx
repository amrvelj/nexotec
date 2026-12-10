// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { act, render, screen } from '@testing-library/react'
import { useSearchParamsPatch, type SearchParamsPatch } from './useSearchParamsPatch'

// KAN-1107: two writes in one handler compose; a write never builds on one made in another router.

let patchOf: (changes: SearchParamsPatch) => void = () => {}

function Probe() {
  const [, patch] = useSearchParamsPatch()
  patchOf = patch
  return <div data-testid="search">{useLocation().search}</div>
}

const mount = (url: string) =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Probe />
    </MemoryRouter>,
  )

describe('useSearchParamsPatch (KAN-1107)', () => {
  it('two writes in one handler both land, other parameters kept', () => {
    mount('/grid?q=Golf&sort=name:asc')
    act(() => {
      patchOf({ sort: 'price:desc' })
      patchOf({ filters: '[1]', q: null })
    })
    expect(new URLSearchParams(screen.getByTestId('search').textContent ?? '')).toEqual(new URLSearchParams('sort=price:desc&filters=[1]'))
  })

  it('a write in one router never carries into another router on the same address', () => {
    const first = mount('/x?a=1')
    act(() => patchOf({ b: '1' }))
    first.unmount()

    mount('/x?a=1')
    act(() => patchOf({ c: '1' }))
    expect(screen.getByTestId('search').textContent).toBe('?a=1&c=1')
  })
})
