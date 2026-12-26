// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { useNavGroupsOpen } from './useNavGroupsOpen'

// KAN-910 criterion 2, the case the review found (finding 1): switching Betrieb
// neither navigates nor remounts the shell, so a group can appear or disappear
// while the address stays the same. It must follow the rule as at mount.

interface Props {
  groups: string[]
  inside: string[]
  page: string
}

function render(initial: Props) {
  return renderHook(({ groups, inside, page }: Props) => useNavGroupsOpen(groups, inside, page), {
    initialProps: initial,
  })
}

describe('useNavGroupsOpen when the visible groups change on the same page (KAN-910)', () => {
  it('opens «Verwaltung» when it appears while the page lies inside it — a switch to a Betrieb with the flag', () => {
    // Betrieb A, no flag: the refusal page at /administration/business/users, no group.
    const hook = render({ groups: [], inside: [], page: '/administration/business/users' })
    // Betrieb B, the flag: the group appears, the page inside it, no navigation.
    hook.rerender({ groups: ['administration'], inside: ['administration'], page: '/administration/business/users' })
    expect(hook.result.current.isOpen('administration')).toBe(true)
  })

  it('keeps a group that appears outside the page closed', () => {
    const hook = render({ groups: [], inside: [], page: '/contacts' })
    hook.rerender({ groups: ['administration'], inside: [], page: '/contacts' })
    expect(hook.result.current.isOpen('administration')).toBe(false)
  })

  it('forgets a group that disappears, so it comes back from the rule and not as it was left', () => {
    const hook = render({ groups: ['administration'], inside: [], page: '/contacts' })
    act(() => hook.result.current.setOpen('administration', true))
    expect(hook.result.current.isOpen('administration')).toBe(true)
    // Switched to a Betrieb without the flag, then back, on the same page.
    hook.rerender({ groups: [], inside: [], page: '/contacts' })
    hook.rerender({ groups: ['administration'], inside: [], page: '/contacts' })
    expect(hook.result.current.isOpen('administration')).toBe(false)
  })

  it('leaves the other groups as the user set them when one appears', () => {
    const hook = render({ groups: ['nexotec'], inside: [], page: '/contacts' })
    act(() => hook.result.current.setOpen('nexotec', true))
    hook.rerender({ groups: ['administration', 'nexotec'], inside: [], page: '/contacts' })
    expect(hook.result.current.isOpen('nexotec')).toBe(true)
    expect(hook.result.current.isOpen('administration')).toBe(false)
  })
})
