import { expect, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import i18n from '../i18n'

/**
 * § FR-UI-05 (KAN-947) — opens a grid's row menu and checks its navigate group: the grid's own
 * items (`navigate`, «Öffnen» first), then «In neuem Tab öffnen» and «Link kopieren»; the new tab
 * opens the row's own URL (`href`).
 */
export async function expectRowMenuLinks(user: UserEvent, menuButton: HTMLElement, navigate: string[], href: string) {
  await user.click(menuButton)
  const menu = await screen.findByRole('menu')
  const names = within(menu)
    .getAllByRole('menuitem')
    .map((item) => item.textContent)
  const openInNewTab = i18n.t('common.rowMenuLink.openInNewTab')
  expect(names.slice(0, navigate.length + 2)).toEqual([...navigate, openInNewTab, i18n.t('common.rowMenuLink.copyLink')])
  const open = vi.spyOn(window, 'open').mockReturnValue(null)
  try {
    await user.click(within(menu).getByRole('menuitem', { name: openInNewTab }))
    expect(open).toHaveBeenCalledWith(href, '_blank', 'noopener')
  } finally {
    open.mockRestore()
  }
}
