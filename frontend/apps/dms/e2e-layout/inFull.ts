import { type Page } from '@playwright/test'

/** Which of `texts` the grid does not show in full (KAN-1651): cut by its cell (the «…» included), or partly
 * under a pinned column or past the grid's edge while the grid stands unscrolled. The words themselves are
 * measured, not the box: a box a fraction of a pixel too narrow draws «…» with a `scrollWidth` that hides it. */
export async function notInFull(page: Page, texts: string[]): Promise<string[]> {
  return page.evaluate((wanted) => {
    const table = document.querySelector<HTMLElement>('[role="table"]')
    if (!table) return ['no grid']
    const out: string[] = []
    const pinnedEdge = (cell: Element) => {
      // What scrolls ends where the row's right-pinned cell (the row menu) begins.
      const last = cell.parentElement!.lastElementChild!
      return last !== cell && getComputedStyle(last).position === 'sticky' ? last.getBoundingClientRect().left : Infinity
    }
    for (const text of wanted) {
      const walker = document.createTreeWalker(table, NodeFilter.SHOW_TEXT)
      const nodes: Text[] = []
      while (walker.nextNode()) {
        const node = walker.currentNode as Text
        if (node.data.trim() === text && node.parentElement!.closest('[role="cell"]')) nodes.push(node)
      }
      const whole = nodes.length > 0 && nodes.every((node) => {
        const range = document.createRange()
        range.selectNodeContents(node)
        const words = range.getBoundingClientRect()
        const cell = node.parentElement!.closest('[role="cell"]')!
        if (words.width === 0 || words.right > pinnedEdge(cell)) return false
        for (let box: HTMLElement | null = node.parentElement; box; box = box.parentElement) {
          if (getComputedStyle(box).overflowX !== 'visible') {
            const style = getComputedStyle(box)
            const edge = box.getBoundingClientRect()
            // An ellipsis starts at the box's content edge, inside its padding.
            const right = edge.right - (style.textOverflow === 'ellipsis' ? parseFloat(style.paddingRight) : 0)
            if (words.right > right + 0.01 || words.left < edge.left) return false
          }
          if (box === table) break
        }
        return true
      })
      if (!whole) out.push(text)
    }
    return out
  }, texts)
}
