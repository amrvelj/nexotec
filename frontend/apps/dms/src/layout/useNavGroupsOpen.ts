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
 *
 * Held in memory only, never stored (the UI spec's `ui.navGroupsCollapsed` is
 * struck): a new shell — a sign-in, a reload — starts from the rule again.
 *
 * `insideGroups` names the groups the current page lies in; `pageKey` changes
 * on every navigation (the pathname).
 */
export function useNavGroupsOpen(
  groupIds: readonly string[],
  insideGroups: readonly string[],
  pageKey: string,
): { isOpen: (id: string) => boolean; setOpen: (id: string, open: boolean) => void } {
  const [state, setState] = useState(() => ({
    pageKey,
    inside: insideGroups,
    open: Object.fromEntries(groupIds.map((id) => [id, insideGroups.includes(id)])) as Record<string, boolean>,
  }))

  // Derived during render rather than in an effect, so the sidebar never
  // paints one frame with the previous page's groups open.
  let current = state
  if (state.pageKey !== pageKey) {
    const open: Record<string, boolean> = {}
    for (const id of groupIds) {
      const nowInside = insideGroups.includes(id)
      const wasInside = state.inside.includes(id)
      open[id] = nowInside ? (wasInside ? (state.open[id] ?? true) : true) : false
    }
    current = { pageKey, inside: insideGroups, open }
    setState(current)
  }

  const isOpen = useCallback((id: string) => current.open[id] ?? false, [current])
  const setOpen = useCallback(
    (id: string, open: boolean) => setState((previous) => ({ ...previous, open: { ...previous.open, [id]: open } })),
    [],
  )
  return { isOpen, setOpen }
}
