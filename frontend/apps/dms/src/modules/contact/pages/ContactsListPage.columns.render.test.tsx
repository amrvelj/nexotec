// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import { ContactsListPage } from './ContactsListPage'
import { expectRowMenuLinks } from '../../../test/rowMenuLink'

// jsdom has no layout, so TanStack Virtual windows down to zero rows and
// the other page render tests only assert on headers. Mock it to "render
// every row" so these can assert on cell content (same shim ui-kit's
// DataGrid.rowActivate.render.test.tsx uses).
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

// The Export bulk action is verified by what it hands the (separately
// unit-tested) CSV builder — the selected rows and the visible columns —
// not by the Blob/anchor plumbing underneath.
const { exportSpy, printSpy } = vi.hoisted(() => ({ exportSpy: vi.fn(), printSpy: vi.fn() }))
vi.mock('../../../utils/gridExport', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../utils/gridExport')>()),
  exportRowsToCsv: exportSpy,
  printRows: printSpy,
}))

// KAN-51 — FR-17 / ADR-060: every persisted ContactRead field is an
// available column, twelve cells visible by default (six of them until the
// KAN-50 stored fields land). ADR-058: filters and columns are one set.
// D-25: Export and Print are the bulk actions.

const columnHeader = (key: string) => i18n.t(`contactsList.columns.${key}`)

function route(rows = [contact({ id: 'c1' })]) {
  return installFakeBackend([{ match: /^\/contacts$/, handler: () => contactPage(rows) }])
}

describe('ContactsListPage — the column set (KAN-51 half 1 + partial half 2)', () => {
  it('shows exactly the eight default-visible cells whose fields exist today, in order', async () => {
    route()
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    await screen.findByRole('columnheader', { name: new RegExp(columnHeader('name'), 'i') })

    const headers = screen
      .getAllByRole('columnheader')
      .map((h) => h.textContent?.trim())
      .filter((text): text is string => Boolean(text))

    // KAN-51 half 2 (partial): advisor and tags are already stored
    // (KAN-50) and join the default set here. Vehicles / open deals /
    // lifetime revenue / last contact stay out until the Phase-C
    // reporting projection lands them all together.
    expect(headers).toEqual([
      columnHeader('contactNumber'),
      columnHeader('name'),
      columnHeader('type'),
      columnHeader('contact'),
      columnHeader('language'),
      columnHeader('status'),
      columnHeader('advisor'),
      columnHeader('tags'),
    ])
  })

  it('advisor and tags render real content, and "—" when unset — no cherry-picked field renders empty', async () => {
    route([
      contact({ id: 'c1', contactNumber: 'K-1001', advisorLabel: 'Rey Ortiz', tags: ['Flottenkunde', 'Oldtimer'] }),
      contact({ id: 'c2', contactNumber: 'K-1002', advisorLabel: null, tags: [] }),
    ])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    await screen.findByText('K-1001')
    expect(screen.getByText('Rey Ortiz')).toBeInTheDocument()
    expect(screen.getByText('Flottenkunde, Oldtimer')).toBeInTheDocument()

    // KAN-51 review: a row-wide dash count is confounded by the
    // pre-existing "contact" column, which also renders "—" for this
    // fixture (no phoneMobile/email set) regardless of advisor/tags — so
    // it can't tell "advisor regressed to blank" from "advisor is fine".
    // Resolve the advisor/tags cells specifically, by column index.
    const headers = screen.getAllByRole('columnheader')
    const advisorIndex = headers.findIndex((h) => h.textContent?.trim() === columnHeader('advisor'))
    const tagsIndex = headers.findIndex((h) => h.textContent?.trim() === columnHeader('tags'))
    const rowTwo = screen.getByRole('row', { name: /K-1002/ })
    const cells = within(rowTwo).getAllByRole('cell')
    expect(cells[advisorIndex]).toHaveTextContent('—')
    expect(cells[tagsIndex]).toHaveTextContent('—')
  })

  it('the thirteen fields with no column before this review are now available, hidden by default', async () => {
    // KAN-51 (this review) — title, gender, website, newsletter,
    // paymentTerms, creditLimit, iban, vatRegistered, creditBlockReason,
    // creditBlockedAt, contactSince, nextFollowUp and notes were all
    // already on ContactRead (most since KAN-50) with no column at all.
    const newFieldKeys = [
      'contactTitle', 'gender', 'website', 'newsletter', 'paymentTerms', 'creditLimit', 'iban',
      'vatRegistered', 'creditBlockReason', 'creditBlockedAt', 'contactSince', 'nextFollowUp', 'notes',
    ]
    route([contact({ id: 'c1' })])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-1001')

    // Not visible by default …
    for (const key of newFieldKeys) {
      expect(screen.queryByRole('columnheader', { name: new RegExp(columnHeader(key), 'i') })).not.toBeInTheDocument()
    }

    // … but every one is a real, toggleable column in the panel.
    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.columnPanel.trigger') }))
    for (const key of newFieldKeys) {
      expect(screen.getByRole('checkbox', { name: new RegExp(`^${columnHeader(key)}$`, 'i') })).toBeInTheDocument()
    }
  })

  it('renders real values for the new columns once shown, and does not crash on a contact with none of them set', async () => {
    route([
      contact({
        id: 'c1', contactNumber: 'K-2001', title: 'Dr.', gender: 'male', website: 'https://mueller-ag.ch',
        newsletter: true, paymentTerms: 'net_30', creditLimit: '5000.00', iban: 'CH93 0076 2011 6238 5295 7',
        vatRegistered: true, creditBlockReason: 'Zahlungsverzug', creditBlockedAt: '2026-03-01T00:00:00Z',
        contactSince: '2020-01-15', nextFollowUp: '2026-10-01', notes: 'Bevorzugt Kontakt per E-Mail.',
      }),
      contact({ id: 'c2', contactNumber: 'K-2002' }),
    ])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-2001')

    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.columnPanel.trigger') }))
    for (const key of [
      'contactTitle', 'gender', 'website', 'newsletter', 'paymentTerms', 'creditLimit', 'iban',
      'vatRegistered', 'creditBlockReason', 'creditBlockedAt', 'contactSince', 'nextFollowUp', 'notes',
    ]) {
      await userEvent.click(screen.getByRole('checkbox', { name: new RegExp(`^${columnHeader(key)}$`, 'i') }))
    }

    expect(screen.getByText('Dr.')).toBeInTheDocument()
    expect(screen.getByText('https://mueller-ag.ch')).toBeInTheDocument()
    expect(screen.getByText('CH93 0076 2011 6238 5295 7')).toBeInTheDocument()
    expect(screen.getByText('Bevorzugt Kontakt per E-Mail.')).toBeInTheDocument()
    // KAN-160: the credit limit is a CHF amount, formatted like everywhere else.
    expect(screen.getByText("CHF 5'000.00")).toBeInTheDocument()

    // K-2002 has none of these set — every new cell renders "—", never a crash.
    const rowTwo = screen.getByRole('row', { name: /K-2002/ })
    expect(within(rowTwo).getAllByText('—').length).toBeGreaterThan(0)
  })

  it('VAT status confirmed is a column, hidden by default, rendered as a tick (KAN-295)', async () => {
    route([
      contact({ id: 'c1', contactNumber: 'K-3001', vatStatusConfirmed: true }),
      contact({ id: 'c2', contactNumber: 'K-3002', vatStatusConfirmed: false }),
    ])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-3001')
    const header = new RegExp(`^${columnHeader('vatStatusConfirmed')}$`, 'i')
    expect(screen.queryByRole('columnheader', { name: header })).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.columnPanel.trigger') }))
    await userEvent.click(screen.getByRole('checkbox', { name: header }))

    const index = screen.getAllByRole('columnheader').findIndex((th) => header.test(th.textContent ?? ''))
    expect(index).toBeGreaterThan(-1)
    expect(within(screen.getByRole('row', { name: /K-3001/ })).getAllByRole('cell')[index]).toHaveTextContent('✓')
    expect(within(screen.getByRole('row', { name: /K-3002/ })).getAllByRole('cell')[index]).toHaveTextContent('—')
  })

  it('renders every persisted field as a toggleable column and the grid survives each toggle', async () => {
    route([contact({ id: 'c1', contactNumber: 'K-1001' })])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    await screen.findByText('K-1001')
    // The trigger by its aria-label, not a role query over the whole page (KAN-1115).
    await userEvent.click(screen.getByLabelText(i18n.t('common.columnPanel.trigger')))

    // The panel's checkboxes are the ones wrapped in a <label>; the grid's
    // own select-all / row checkboxes carry an aria-label instead. Read once
    // from the DOM (KAN-1115): a role query walks the whole page's
    // accessibility tree, and a toggle re-renders the grid, never the panel's
    // inputs — each box is checked to still be in the document before it is
    // clicked.
    const boxes = Array.from(document.querySelectorAll<HTMLInputElement>('label input[type="checkbox"]'))
    expect(boxes.length).toBeGreaterThanOrEqual(45) // 48 ContactRead columns (KAN-51 Half 1 complete)

    // The grid surviving a toggle: its table is still there and still shows
    // the contact's number. Read from the table's text, not a text query over
    // the page: the toggles are the test's cost, not the check after each.
    const gridSurvives = () => {
      const table = document.querySelector<HTMLElement>('[role="table"]')
      expect(table).not.toBeNull()
      expect(table?.textContent).toContain('K-1001')
    }

    for (const box of boxes) {
      expect(box).toBeInTheDocument()
      if (box.disabled) continue
      fireEvent.click(box)
      gridSurvives()
    }

    // A formerly-hidden column is now on screen …
    expect(screen.getAllByRole('columnheader', { name: new RegExp(columnHeader('phoneMobile'), 'i') }).length).toBeGreaterThan(0)
    // … and toggling them all back leaves the grid intact.
    for (const box of boxes) {
      expect(box).toBeInTheDocument()
      if (box.disabled || !box.checked) continue
      fireEvent.click(box)
    }
    gridSurvives()
  })

  // KAN-577 (Anto, 2026-11-07, option A; UI/UX Specification § Composite
  // cells, FR-UI-03): compact inlines the secondary as default does — it is
  // never dropped. This test pinned the old drop until then.
  it('the composite Contact cell shows mobile and email inline at both row heights (one line, ADR-377 (6), KAN-1204 PR 4a)', async () => {
    route([contact({ id: 'c1', phoneMobile: '+41 79 111 22 33', email: 'anna@bay.ch' })])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    await screen.findByText('+41 79 111 22 33')
    expect(screen.getByText('anna@bay.ch').dataset.compositePart).toBe('secondary') // inline at default

    const cycleDensity = () => userEvent.click(screen.getByRole('button', { name: i18n.t('common.density.ariaLabel') }))

    await cycleDensity() // default -> compact
    expect(screen.getByText('+41 79 111 22 33')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('anna@bay.ch').dataset.compositePart).toBe('secondary'))

    await cycleDensity() // compact -> default: two heights, no third
    await waitFor(() => expect(screen.getByText('anna@bay.ch').dataset.compositePart).toBe('secondary'))
  })

  it('a contact with no mobile renders the Contact cell as just the email — no stray separator', async () => {
    route([contact({ id: 'c1', phoneMobile: null, email: 'solo@x.ch' })])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    const emailNode = await screen.findByText('solo@x.ch')
    const cell = emailNode.closest('[role="cell"]')
    expect(cell?.textContent).toBe('solo@x.ch')
    expect(screen.getAllByText('solo@x.ch')).toHaveLength(1)
  })
})

describe('ContactsListPage — filters track the column registry (ADR-058)', () => {
  it('offers only a condition the contact list endpoint can honour: select "is" and "is not" (KAN-476), and every relative date condition (KAN-458)', async () => {
    route()
    const user = userEvent.setup()
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    await screen.findByRole('columnheader', { name: new RegExp(columnHeader('name'), 'i') })
    await user.click(screen.getByRole('button', { name: i18n.t('contactsList.allContactsView') }))
    await user.click(await screen.findByRole('button', { name: i18n.t('common.filterBuilder.addFilter') }))

    const fieldSelect = screen.getAllByRole('combobox')[0]

    // A select field -> "is" and, since KAN-476, "is not" (the schema's `in`
    // is not offered: the builder's select holds one value). The option names
    // are translated keys (KAN-415), not the condition values.
    await user.selectOptions(fieldSelect, columnHeader('language'))
    expect(within(screen.getAllByRole('combobox')[1]).getAllByRole('option').map((o) => o.textContent)).toEqual([
      i18n.t('common.filterBuilder.conditions.is'),
      i18n.t('common.filterBuilder.conditions.isNot'),
    ])

    // The date field -> every relative condition, "more than N days ago"
    // included: the server resolves it (KAN-458); and, since KAN-461 PR-2,
    // a day: on, before, after.
    await user.selectOptions(fieldSelect, columnHeader('changed'))
    const dateConditions = within(screen.getAllByRole('combobox')[1])
      .getAllByRole('option')
      .map((o) => o.textContent ?? '')
    expect(dateConditions).toEqual(
      ['today', 'thisWeek', 'thisMonth', 'thisYear', 'inTheLastDays', 'moreThanDaysAgo', 'on', 'before', 'after'].map((c) =>
        i18n.t(`common.filterBuilder.conditions.${c}`)
      )
    )
  })
})

describe('ContactsListPage — every filter it shows is sent (KAN-458)', () => {
  const filtersRoute = (predicates: object[]) => `/contacts?filters=${encodeURIComponent(JSON.stringify(predicates))}`

  it('«Changed: more than 90 days ago» is sent for the server to resolve, never resolved in the browser', async () => {
    const backend = route()
    renderWithProviders(<ContactsListPage />, {
      route: filtersRoute([{ id: 'p1', fieldId: 'updatedAt', type: 'date', condition: 'moreThanDaysAgo', days: 90 }]),
    })

    await waitFor(() => expect(backend.callsTo(/^\/contacts$/, 'GET').length).toBeGreaterThan(0))
    const call = backend.callsTo(/^\/contacts$/, 'GET').at(-1)!
    expect(call.params.getAll('filter')).toEqual(['updatedAt:moreThanDaysAgo:90'])
    expect(call.params.get('updated_since')).toBeNull()
  })

  it('a select «is not» is sent as the endpoint\'s exclusion and shown as active (KAN-476)', async () => {
    const backend = route()
    renderWithProviders(<ContactsListPage />, {
      route: filtersRoute([{ id: 'p1', fieldId: 'language', type: 'select', condition: 'isNot', value: 'de' }]),
    })

    await waitFor(() => expect(backend.callsTo(/^\/contacts$/, 'GET').length).toBeGreaterThan(0))
    const sent = backend.callsTo(/^\/contacts$/, 'GET').at(-1)!.params
    expect(sent.getAll('filter')).toEqual(['language:isNot:de'])
    expect(sent.get('language')).toBeNull()
    expect(screen.getByRole('button', { name: i18n.t('contactsList.allContactsView') }).textContent).toMatch(/1/)
  })
})

describe('ContactsListPage — bulk Export (D-25)', () => {
  it('exports the selected rows in the currently visible columns, not a placeholder', async () => {
    exportSpy.mockClear()
    route([contact({ id: 'c1', contactNumber: 'K-1001' }), contact({ id: 'c2', contactNumber: 'K-1002' })])
    const user = userEvent.setup()
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    await screen.findByText('K-1001')
    // "Copy IDs" is gone.
    expect(screen.queryByText('Copy IDs')).not.toBeInTheDocument()

    await user.click(screen.getByLabelText(i18n.t('common.selectAllLabel')))
    await user.click(await screen.findByRole('button', { name: i18n.t('contactsList.selection.export') }))

    expect(exportSpy).toHaveBeenCalledTimes(1)
    const [filename, columns, rows] = exportSpy.mock.calls[0] as [
      string,
      { header: string; value: (row: unknown) => string }[],
      { contactNumber: string }[],
    ]
    expect(filename).toMatch(/^contacts_\d{4}-\d{2}-\d{2}\.csv$/)
    // Visible columns only, in on-screen order.
    expect(columns.map((c) => c.header)).toEqual([
      columnHeader('contactNumber'),
      columnHeader('name'),
      columnHeader('type'),
      columnHeader('contact'),
      columnHeader('language'),
      columnHeader('status'),
      columnHeader('advisor'),
      columnHeader('tags'),
    ])
    // Both selected rows, and the accessor reaches real row data.
    expect(rows).toHaveLength(2)
    expect(columns[0].value(rows[0])).toBe('K-1001')
  })
})

describe('ContactsListPage — the name column (KAN-1235)', () => {
  it('starts wide enough for a double name and its place, not at the heading floor', async () => {
    route([contact({ id: 'c1', firstName: 'Petra', lastName: 'Zahler-429922' })])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    const header = await screen.findByRole('columnheader', { name: new RegExp(columnHeader('name'), 'i') })
    // jsdom measures no heading: the column's minimum is the floor in `var(--…, <floor>px)` —
    // the kit's 120 px before, now 22 characters of 14 px sans (0.62 em) plus 28 px padding.
    const match = /var\(--[\w-]+,\s*(\d+)px\)/.exec(header.style.minWidth)
    expect(match).not.toBeNull()
    expect(Number(match![1])).toBe(Math.ceil(22 * 14 * 0.62) + 28)
  })
})

describe('ContactsListPage — the row menu (FR-UI-05, KAN-947)', () => {
  it('holds «Öffnen», «In neuem Tab öffnen» and «Link kopieren»; the new tab opens the contact', async () => {
    const user = userEvent.setup()
    route()
    renderWithProviders(<ContactsListPage />)
    const [menuButton] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await expectRowMenuLinks(user, menuButton, [i18n.t('contactsList.rowActions.open')], '/contacts/c1')
  })
})
