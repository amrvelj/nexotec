// @vitest-environment jsdom
import { createElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DataGridProps, GridToolbarProps } from '@nexotec/ui-kit'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import type { ContactRead } from '../../../api/types'
import { ContactsListPage } from './ContactsListPage'

// KAN-1132 — a column toggle changes the layout and nothing else: the 48
// column definitions and the panel's registry keep their identity, so the
// panel re-renders only the toggled row and the grid is not handed a new
// column set. Before, `useContactGroups` gave a new `label` on every render
// (keyed on `useQuery`'s result object), the page rebuilt every column on
// every toggle and every panel row re-rendered with it.

// Render every row (jsdom has no layout; the same shim as the page's other render tests).
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const seen = vi.hoisted(() => ({
  panel: [] as { registry: unknown; layout: unknown }[],
  grid: [] as { columns: unknown; columnLayout: unknown }[],
}))

vi.mock('@nexotec/ui-kit', async (importOriginal) => {
  const kit = await importOriginal<typeof import('@nexotec/ui-kit')>()
  return {
    ...kit,
    // KAN-1206: the column chooser is the toolbar line's «Ansicht», handed the registry and layout.
    GridToolbar: (props: GridToolbarProps) => {
      seen.panel.push({ registry: props.columns?.registry, layout: props.columns?.layout })
      return createElement(kit.GridToolbar, props)
    },
    DataGrid: (props: DataGridProps<ContactRead>) => {
      seen.grid.push({ columns: props.columns, columnLayout: props.columnLayout })
      return createElement(kit.DataGrid<ContactRead>, props)
    },
  }
})

describe('ContactsListPage — a column toggle rebuilds no column (KAN-1132)', () => {
  it('keeps the column definitions and the panel registry across a toggle; only the layout changes', async () => {
    installFakeBackend([{ match: /^\/contacts$/, handler: () => contactPage([contact({ id: 'c1', contactNumber: 'K-1001' })]) }])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-1001')
    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))

    const before = { panel: seen.panel.at(-1)!, grid: seen.grid.at(-1)! }
    const box = screen.getByRole('checkbox', { name: (n) => n.toLowerCase().startsWith(i18n.t('contactsList.columns.phoneMobile').toLowerCase()) })
    fireEvent.click(box)
    const after = { panel: seen.panel.at(-1)!, grid: seen.grid.at(-1)! }

    expect(after.panel.layout).not.toBe(before.panel.layout)
    expect(after.grid.columnLayout).toBe(after.panel.layout)
    expect(after.panel.registry).toBe(before.panel.registry)
    expect(after.grid.columns).toBe(before.grid.columns)
  })
})
