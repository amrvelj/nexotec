import { expect, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import i18n from '../i18n'

/**
 * § FR-UI-05 (KAN-947) — opens a grid's row menu and checks its navigate group: the grid's own
 * «Öffnen» (`navigate[0]`), then «In neuem Tab öffnen» and «Link kopieren», then the grid's other
 * navigate items (`navigate.slice(1)`); the new tab opens the row's own URL (`href`).
 */
export async function expectRowMenuLinks(user: UserEvent, menuButton: HTMLElement, navigate: string[], href: string) {
  await user.click(menuButton)
  const menu = await screen.findByRole('menu')
  const names = within(menu)
    .getAllByRole('menuitem')
    .map((item) => item.textContent)
  const openInNewTab = i18n.t('common.rowMenuLink.openInNewTab')
  expect(names.slice(0, navigate.length + 2)).toEqual([
    ...navigate.slice(0, 1),
    openInNewTab,
    i18n.t('common.rowMenuLink.copyLink'),
    ...navigate.slice(1),
  ])
  const open = vi.spyOn(window, 'open').mockReturnValue(null)
  try {
    await user.click(within(menu).getByRole('menuitem', { name: openInNewTab }))
    expect(open).toHaveBeenCalledWith(href, '_blank', 'noopener')
  } finally {
    open.mockRestore()
  }
}
