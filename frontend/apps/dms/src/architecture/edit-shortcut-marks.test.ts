import '../test/texts' // KAN-1114: this file compares translated labels, so it loads the texts first
import { describe, expect, it, vi } from 'vitest'
import type { RowMenuGroups } from '@nexotec/ui-kit'
import i18n from '../i18n'
import { buildArticleRowMenu } from '../modules/parts/components/articleRowMenu'
import { buildSupplierRowMenu } from '../modules/parts/components/supplierRowMenu'
import { buildUserRowMenu } from '../modules/admin/components/users/userRowMenu'

// KAN-946 (re-review): § Keyboard's `E` runs only a row-menu action marked `shortcut: 'edit'`, so
// a real «Bearbeiten» left unmarked loses the key without a sound. The row menus whose edit opens
// the entity's editor carry the mark; a change in the same group («Übernehmen», «Aktivieren») never does.

const t = i18n.t.bind(i18n) as unknown as Parameters<typeof buildSupplierRowMenu>[0]
const marked = (groups: RowMenuGroups) => (groups.edit ?? []).filter((action) => action.shortcut === 'edit').map((a) => a.label)

describe('the real edit actions answer E', () => {
  it('an article\'s «Bearbeiten», and none of its other changes', () => {
    const groups = buildArticleRowMenu(
      t,
      { id: 'a1', isActive: false, isUnchecked: true, kind: 'stock', inHouse: true },
      { onEdit: vi.fn(), onSuccessor: vi.fn(), onCheck: vi.fn(), onActivate: vi.fn() } as never,
    )
    expect(marked(groups)).toEqual([i18n.t('parts.articles.actions.edit')])
  })

  it('a supplier\'s «Bearbeiten»', () => {
    expect(marked(buildSupplierRowMenu(t, { isSupplier: true }, { onEdit: vi.fn(), onOpenContact: vi.fn() }))).toEqual([
      i18n.t('parts.supplier.edit'),
    ])
  })

  it('a user\'s «Bearbeiten», and not the invitation or the lock', () => {
    const handlers = new Proxy({}, { get: () => vi.fn() })
    const groups = buildUserRowMenu(t as never, { status: 'active' }, handlers as never, { isSelf: false })
    expect(marked(groups)).toEqual([i18n.t('usersAdmin.rowMenu.edit')])
  })
})
