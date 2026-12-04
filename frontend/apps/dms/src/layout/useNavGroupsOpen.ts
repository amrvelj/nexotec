import { useCallback, useState } from 'react'

/**
 * KAN-910 criterion 2 (D-A-42): whether each collapsible sidebar group is open.
 *
 * - Closed when the shell mounts, unless the current page lies inside it.
 * - Opened on arrival at a page inside it.
 * - Closed again when the user goes to a page outside it — also a group the
 *   user opened by hand to look around.
 * - The user may close it while inside; moving between pages inside it then
 *   keeps it as the user left it.
 * - A group that appears without a page change — the user switched to a
 *   Betrieb where they hold the flag, on a Verwaltung address — starts from
 *   the rule as at mount: open when the page lies inside it. A group that
 *   disappears is forgotten, so it never comes back in a stale state.
 *
 * Held in memory only, never stored (the UI spec's `ui.navGroupsCollapsed` is
 * struck): a new shell — a sign-in, a reload — starts from the rule again.
 *
 * `groupIds` names the collapsible groups the sidebar shows now;
 * `insideGroups` the ones the current page lies in; `pageKey` changes on every
 * navigation (the pathname).
 */
export function useNavGroupsOpen(
  groupIds: readonly string[],
  insideGroups: readonly string[],
  pageKey: string,
): { isOpen: (id: string) => boolean; setOpen: (id: string, open: boolean) => void } {
  const [state, setState] = useState(() => ({
    pageKey,
    groups: groupIds,
    inside: insideGroups,
    open: Object.fromEntries(groupIds.map((id) => [id, insideGroups.includes(id)])) as Record<string, boolean>,
  }))

  // Derived during render rather than in an effect, so the sidebar never
  // paints one frame with the previous page's groups open.
  let current = state
  const pageChanged = state.pageKey !== pageKey
  if (pageChanged || !sameIds(state.groups, groupIds) || !sameIds(state.inside, insideGroups)) {
    const open: Record<string, boolean> = {}
    for (const id of groupIds) {
      const nowInside = insideGroups.includes(id)
      const wasInside = state.inside.includes(id)
      const previous = state.open[id]
      if (!state.groups.includes(id)) open[id] = nowInside
      else if (!nowInside) open[id] = pageChanged ? false : wasInside ? false : (previous ?? false)
      else open[id] = wasInside ? (previous ?? true) : true
    }
    current = { pageKey, groups: groupIds, inside: insideGroups, open }
    setState(current)
  }

  const isOpen = useCallback((id: string) => current.open[id] ?? false, [current])
  const setOpen = useCallback(
    (id: string, open: boolean) => setState((previous) => ({ ...previous, open: { ...previous.open, [id]: open } })),
    [],
  )
  return { isOpen, setOpen }
}

function sameIds(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index])
}
