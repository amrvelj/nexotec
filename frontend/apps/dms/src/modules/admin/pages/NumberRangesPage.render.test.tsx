// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import deRanges from '../../../i18n/locales/de/numberRanges.json'
import deShell from '../../../i18n/locales/de/shell.json'
import enRanges from '../../../i18n/locales/en/numberRanges.json'
import enShell from '../../../i18n/locales/en/shell.json'
import frRanges from '../../../i18n/locales/fr/numberRanges.json'
import frShell from '../../../i18n/locales/fr/shell.json'
import itRanges from '../../../i18n/locales/it/numberRanges.json'
import itShell from '../../../i18n/locales/it/shell.json'
import { NumberRangesPage } from './NumberRangesPage'

// KAN-207 — Dealer Administration › Number ranges: one row per document type
// with its pattern, the next number and the current value read-only; the
// freeze said before the first number (A-RULE-3); an open range edited by
// the manager with a live example, a frozen one only by platform staff,
// with a reason.

const range = (overrides: Record<string, unknown> = {}) => ({
  documentType: 'offer',
  module: 'sales',
  pattern: 'O-{counter:6}',
  startValue: 1,
  yearlyReset: false,
  lastValue: 123,
  nextNumber: 'O-000124',
  frozenAt: null,
  inUse: true,
  version: 2,
  ...overrides,
})

const INVOICE = range({
  documentType: 'invoice', module: 'finance', pattern: 'R-{year}-{counter:6}', yearlyReset: true, lastValue: 41,
  nextNumber: 'R-2026-000042', frozenAt: '2026-10-01T08:00:00Z', version: 9,
})

function install(extra: FakeRoute[] = [], mayChangeFrozen = false) {
  return installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /^\/dealerships\/dealership-1\/number-ranges$/,
      handler: () => ({ items: [range(), INVOICE], mayChangeFrozen }),
    },
  ])
}

afterEach(() => {
  cleanup()
})

describe('NumberRangesPage (KAN-207)', () => {
  it('lists each range with its next number and current value, and says the freeze before the first number', async () => {
    install()
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })

    const table = await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    const offer = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('numberRanges.documentType.offer')) })
    expect(within(offer).getByText('O-{counter:6}')).toBeInTheDocument()
    expect(within(offer).getByText('O-000124')).toBeInTheDocument()
    expect(within(offer).getByText('123')).toBeInTheDocument()
    expect(within(offer).getByText(i18n.t('numberRanges.status.open'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('numberRanges.freezeNotice'))).toBeInTheDocument()

    const invoice = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('numberRanges.documentType.invoice')) })
    expect(within(invoice).getByText(i18n.t('numberRanges.status.frozen'))).toBeInTheDocument()
    // A frozen range offers the manager no edit (A-RULE-3).
    expect(within(invoice).queryByRole('button', { name: i18n.t('numberRanges.edit') })).not.toBeInTheDocument()
    expect(within(offer).getByRole('button', { name: i18n.t('numberRanges.edit') })).toBeInTheDocument()
  })

  // KAN-1335 (staging, 22.12.2026): a kind of record that already had numbers read «Offen», next
  // number …-000001; and a range nothing draws from yet read like a live one.
  it('says of a range no module draws from that it is not in use yet, never «Offen»', async () => {
    const contract = range({
      documentType: 'sales_contract', pattern: 'C-{counter:6}', lastValue: 3, nextNumber: 'C-000004', frozenAt: '2026-12-22T08:00:00Z',
    })
    const unused = { inUse: false, lastValue: null }
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/dealerships\/dealership-1\/number-ranges$/,
        handler: () => ({
          items: [
            contract,
            range({ documentType: 'order_confirmation', nextNumber: 'AB-2026-00001', ...unused }),
            { ...INVOICE, ...unused },
          ],
          mayChangeFrozen: false,
        }),
      },
    ])
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })
    const table = await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    const row = (type: string) =>
      within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t(`numberRanges.documentType.${type}`)) })

    // The contract range as the records stand: its true last number, frozen, no edit.
    expect(within(row('sales_contract')).getByText('3')).toBeInTheDocument()
    expect(within(row('sales_contract')).getByText('C-000004')).toBeInTheDocument()
    expect(within(row('sales_contract')).getByText(i18n.t('numberRanges.status.frozen'))).toBeInTheDocument()
    expect(within(row('sales_contract')).queryByText(i18n.t('numberRanges.status.notInUse'))).not.toBeInTheDocument()

    // Set up ahead of its module: said so, and still editable before activation freezes it.
    expect(within(row('order_confirmation')).getByText(i18n.t('numberRanges.status.notInUse'))).toBeInTheDocument()
    expect(within(row('order_confirmation')).getByRole('button', { name: i18n.t('numberRanges.edit') })).toBeInTheDocument()
    expect(within(row('invoice')).getByText(i18n.t('numberRanges.status.notInUse'))).toBeInTheDocument()
    expect(within(row('invoice')).getByText(i18n.t('numberRanges.status.frozen'))).toBeInTheDocument()
    expect(within(table).queryByText(i18n.t('numberRanges.status.open'))).not.toBeInTheDocument()
  })

  // KAN-1335: one range per kind of record, named as the app names the record.
  it.each([
    ['de', deRanges, deShell],
    ['fr', frRanges, frShell],
    ['it', itRanges, itShell],
    ['en', enRanges, enShell],
  ])('names every range apart, the workshop order as the app names it (%s)', (_, ranges, shell) => {
    const names = Object.values(ranges.documentType)
    expect(new Set(names).size).toBe(names.length)
    expect(ranges.documentType.service_order).toBe(shell.newMenu.choices.serviceOrder)
  })

  it('the manager edits an open range with a live example and saves under If-Match', async () => {
    const user = userEvent.setup()
    const backend = install([
      {
        method: 'POST',
        match: /\/number-range-previews$/,
        handler: (req: FakeRequest) => {
          const body = req.body as { pattern: string }
          return body.pattern.includes('{location_code}')
            ? status(422, {
                error: { code: 'unprocessable', message: 'This document type does not know its location yet.', details: { reason: 'number_pattern_location_unavailable' } },
              })
            : { nextNumber: body.pattern === 'OF-{counter:5}' ? 'OF-00124' : 'O-000124' }
        },
      },
      {
        method: 'PATCH',
        match: /\/number-ranges\/offer$/,
        handler: (req: FakeRequest) => range({ ...(req.body as object), nextNumber: 'OF-00124', version: 3 }),
      },
    ])
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })

    const table = await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    const offer = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('numberRanges.documentType.offer')) })
    await user.click(within(offer).getByRole('button', { name: i18n.t('numberRanges.edit') }))
    const dialog = await screen.findByRole('dialog')
    const pattern = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('numberRanges.pattern')) })

    await user.clear(pattern)
    await user.type(pattern, 'O-{{location_code}{{counter:5}')
    expect(await within(dialog).findByText(i18n.t('apiRefusal.reasons.number_pattern_location_unavailable'))).toBeInTheDocument()
    // KAN-847: the save is never held back; a pattern the preview refuses sends nothing.
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    expect(backend.callsTo(/\/number-ranges\/offer$/, 'PATCH')).toHaveLength(0)

    await user.clear(pattern)
    await user.type(pattern, 'OF-{{counter:5}')
    expect(await within(dialog).findByText('OF-00124')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() => expect(backend.callsTo(/\/number-ranges\/offer$/, 'PATCH')).toHaveLength(1))
    const [patch] = backend.callsTo(/\/number-ranges\/offer$/, 'PATCH')
    expect(patch!.body).toEqual({ pattern: 'OF-{counter:5}', startValue: 1, yearlyReset: false })
    expect(patch!.headers.get('If-Match')).toBe('2')
    expect(await within(table).findByText('OF-{counter:5}')).toBeInTheDocument()
  })

  // KAN-847 — the save is never held back for an incomplete form.
  it('an emptied pattern says so on save and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install([
      { method: 'POST', match: /\/number-range-previews$/, handler: () => ({ nextNumber: 'O-000124' }) },
    ])
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })
    const table = await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    const offer = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('numberRanges.documentType.offer')) })
    await user.click(within(offer).getByRole('button', { name: i18n.t('numberRanges.edit') }))
    const dialog = await screen.findByRole('dialog')
    await user.clear(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('numberRanges.pattern')) }))
    const save = within(dialog).getByRole('button', { name: i18n.t('common.save') })
    expect(save).toBeEnabled()
    await user.click(save)
    expect(await within(dialog).findByText(i18n.t('numberRanges.missing.pattern'))).toBeInTheDocument()
    expect(backend.callsTo(/\/number-ranges\/offer$/, 'PATCH')).toHaveLength(0)
  })

  it('platform staff change a frozen range only with a reason', async () => {
    const user = userEvent.setup()
    const backend = install(
      [
        { method: 'POST', match: /\/number-range-previews$/, handler: () => ({ nextNumber: 'R-2026-000042' }) },
        { method: 'PATCH', match: /\/number-ranges\/invoice$/, handler: () => ({ ...INVOICE, version: 10 }) },
      ],
      true,
    )
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })

    const table = await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    const invoice = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('numberRanges.documentType.invoice')) })
    await user.click(within(invoice).getByRole('button', { name: i18n.t('numberRanges.edit') }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(i18n.t('numberRanges.frozenStaffNotice'))).toBeInTheDocument()
    const save = within(dialog).getByRole('button', { name: i18n.t('common.save') })
    await waitFor(() => expect(within(dialog).getByText('R-2026-000042')).toBeInTheDocument())
    // KAN-847: no reason yet — the save says so beside the field and sends nothing.
    expect(save).toBeEnabled()
    await user.click(save)
    expect(await within(dialog).findByText(i18n.t('numberRanges.missing.reason'))).toBeInTheDocument()
    expect(backend.callsTo(/\/number-ranges\/invoice$/, 'PATCH')).toHaveLength(0)

    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('numberRanges.reason')) }), 'Treuhänder-Vorgabe')
    await user.click(save)

    await waitFor(() => expect(backend.callsTo(/\/number-ranges\/invoice$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/number-ranges\/invoice$/, 'PATCH')[0]!.body).toMatchObject({ reason: 'Treuhänder-Vorgabe' })
  })

  // KAN-540 (Anto, 2026-11-13): Sales' own offer counter is retired, so a
  // yearly restart on the offer range works like any other range's: the row
  // shows the restart as its next number and carries no deferral note.
  it('shows a yearly offer range like any other, its next number the restart', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/dealerships\/dealership-1\/number-ranges$/,
        handler: () => ({
          items: [range({ pattern: 'O-{year}-{counter:5}', yearlyReset: true, nextNumber: 'O-2027-00001', lastValue: 124 }), INVOICE],
          mayChangeFrozen: false,
        }),
      },
    ])
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })

    const table = await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    const offer = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('numberRanges.documentType.offer')) })
    expect(within(offer).getByText(i18n.t('numberRanges.yearlyResetShort'))).toBeInTheDocument()
    expect(within(offer).getByText('O-2027-00001')).toBeInTheDocument()
    expect(within(offer).queryByRole('note')).not.toBeInTheDocument()
  })

  it('the dialog shows the restart a ticked yearly reset gives and saves it', async () => {
    const user = userEvent.setup()
    const backend = install([
      {
        method: 'POST',
        match: /\/number-range-previews$/,
        handler: (req: FakeRequest) => {
          const body = req.body as { yearlyReset: boolean }
          return { nextNumber: body.yearlyReset ? 'O-2027-00001' : 'O-000124' }
        },
      },
      {
        method: 'PATCH',
        match: /\/number-ranges\/offer$/,
        handler: (req: FakeRequest) => range({ ...(req.body as object), version: 3 }),
      },
    ])
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })

    const table = await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    const offer = within(table).getByRole('row', { name: (n) => n.startsWith(i18n.t('numberRanges.documentType.offer')) })
    await user.click(within(offer).getByRole('button', { name: i18n.t('numberRanges.edit') }))
    const dialog = await screen.findByRole('dialog')

    await user.click(within(dialog).getByRole('checkbox', { name: i18n.t('numberRanges.yearlyReset') }))
    expect(await within(dialog).findByText('O-2027-00001')).toBeInTheDocument()
    expect(within(dialog).queryByRole('note')).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(backend.callsTo(/\/number-ranges\/offer$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/number-ranges\/offer$/, 'PATCH')[0]!.body).toMatchObject({ yearlyReset: true })
  })

  // KAN-214 (D-A-21): «Nummernkreise bestätigen» completes the checklist item
  // and freezes nothing; only the manager is offered it.
  it('the manager confirms the ranges, and the screen says when', async () => {
    const user = userEvent.setup()
    let confirmedAt: string | null = null
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /\/auth\/me$/,
        handler: () => ({
          user: { id: 'u-1', firstName: 'A', lastName: 'B', email: 'a@b.ch', role: 'sales', accessRoles: ['sales'], isDealerManager: true },
          activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG', status: 'pending_onboarding' },
          memberships: [],
          entitlements: ALL_ENTITLEMENTS,
          writableCapabilities: ALL_GATED_CAPABILITIES,
          isActiveDealershipManager: true,
        }),
      },
      {
        method: 'GET',
        match: /^\/dealerships\/dealership-1\/number-ranges$/,
        handler: () => ({ items: [range()], mayChangeFrozen: false, confirmedAt }),
      },
      {
        method: 'POST',
        match: /\/number-range-confirmations$/,
        handler: () => {
          confirmedAt = '2026-11-14T09:30:00Z'
          return status(201, { confirmedAt, confirmedBy: 'u-1' })
        },
      },
    ])
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })

    expect(await screen.findByText(i18n.t('numberRanges.confirm.notConfirmed'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: i18n.t('numberRanges.confirm.button') }))
    await waitFor(() => expect(backend.callsTo(/\/number-range-confirmations$/, 'POST')).toHaveLength(1))
    const confirmedPrefix = i18n.t('numberRanges.confirm.confirmedAt', { date: '§' }).split('§')[0]
    expect(await screen.findByText((text) => text.startsWith(confirmedPrefix))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('numberRanges.confirm.notConfirmed'))).not.toBeInTheDocument()
  })

  it('a colleague is not offered the confirmation', async () => {
    install()
    renderWithProviders(<NumberRangesPage />, { route: '/administration/advanced/number-ranges' })
    await screen.findByRole('table', { name: i18n.t('numberRanges.title') })
    expect(screen.queryByRole('button', { name: i18n.t('numberRanges.confirm.button') })).not.toBeInTheDocument()
  })
})
