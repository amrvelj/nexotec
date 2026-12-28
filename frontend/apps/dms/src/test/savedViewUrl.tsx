import { useLocation } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect } from 'vitest'
import type { SavedView } from '@nexotec/ui-kit'
import { mirrorKey } from './SignedIn'

// KAN-1107: applying a saved view must put both its sort and its filters into
// the URL, over a sort the URL already holds. Shared by every grid's test.

/** Shows the router's search string, read back by `expectViewInUrl`. */
export function SavedViewUrlProbe() {
  return <div data-testid="kan1107-search">{useLocation().search}</div>
}

/** Stores one saved view for `gridKey` where `useSavedViews` reads it first (this user's local mirror). */
export function seedSavedView(gridKey: string, view: SavedView, userId?: string) {
  window.localStorage.setItem(mirrorKey(`dms.preferences.views.${gridKey}`, userId), JSON.stringify({ schemaVersion: 1, views: [view] }))
}

/** Opens the toolbar's view control named `controlName` and applies the view `viewName`. */
export async function applySavedView(user: UserEvent, controlName: string, viewName: string) {
  await user.click(await screen.findByRole('button', { name: new RegExp(controlName) }))
  await user.click(await screen.findByText(viewName))
}

/** The URL holds the view's sort and filters (a grid with its own parameter names passes them). */
export async function expectViewInUrl(sort: string, filters: unknown[], names = { sort: 'sort', filters: 'filters' }) {
  await waitFor(() => {
    const params = new URLSearchParams(screen.getByTestId('kan1107-search').textContent ?? '')
    expect(params.get(names.sort)).toBe(sort)
    expect(JSON.parse(params.get(names.filters) ?? '[]')).toEqual(filters)
  })
}
