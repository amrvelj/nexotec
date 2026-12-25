// @vitest-environment jsdom
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeHandler } from '../../../../test/fakeBackend'
import { createQueryClient } from '../../../../api/queryClient'
import { BrandField } from './BrandField'

// KAN-948 (Anto, 2026-12-25): «Marke» typed by hand stays a text field, proposes the catalogue's
// brands and spells a fully typed one as the catalogue does.

const LIST = {
  state: 'ok',
  refusal: null,
  items: ['Citroën', 'Mercedes-Benz', 'MINI', 'Volvo', 'VW'].map((name) => ({ name, brandNr: null, models: [] })),
}

function Host({ initial = '', given = null, onEnter }: { initial?: string; given?: string | null; onEnter?: () => void }) {
  const [brand, setBrand] = useState(initial)
  return (
    // The surrounding dialog's listener: an Enter the field took is `defaultPrevented`.
    <div onKeyDown={(e) => e.key === 'Enter' && !e.defaultPrevented && onEnter?.()}>
      <BrandField label="Marke" value={brand} onChange={setBrand} given={given} />
      <input aria-label="Modell" />
    </div>
  )
}

function setup(props: Parameters<typeof Host>[0] = {}, handler: FakeHandler = () => LIST) {
  const backend = installFakeBackend([{ method: 'GET', match: /^\/catalogue\/brands$/, handler }])
  renderWithProviders(<Host {...props} />)
  return {
    user: userEvent.setup(),
    field: () => screen.getByRole<HTMLInputElement>('textbox', { name: 'Marke' }),
    asked: () => backend.callsTo(/^\/catalogue\/brands$/, 'GET'),
  }
}

const offered = () => screen.queryAllByRole('option').map((option) => option.textContent)

afterEach(() => cleanup())

describe('BrandField — proposes the catalogue’s brands (KAN-948)', () => {
  it('asks for the stored list only, and only once the field is used', async () => {
    const { user, field, asked } = setup()
    expect(asked()).toHaveLength(0)

    await user.click(field())
    await waitFor(() => expect(asked()).toHaveLength(1))
    // Without `storedOnly` the server would ask auto-i-dat for an absent or old list: a counted request.
    expect(asked()[0].params.get('storedOnly')).toBe('true')
    expect(offered()).toEqual([])
  })

  it.each([
    ['Volk', 'VW'],
    ['Volkswagen', 'VW'],
    ['vw', 'VW'],
    ['Merc', 'Mercedes-Benz'],
  ])('«%s» offers «%s», and a click takes it', async (typed, brand) => {
    const { user, field } = setup()
    await user.type(field(), typed)
    await user.click(await screen.findByRole('option', { name: brand }))

    expect(field()).toHaveValue(brand)
    await waitFor(() => expect(offered()).toEqual([]))
  })

  it('arrow keys and Enter take a proposal, and that Enter reaches nobody else', async () => {
    const onEnter = vi.fn()
    const { user, field } = setup({ onEnter })
    await user.type(field(), 'v')
    await waitFor(() => expect(offered()).toEqual(['Volvo', 'VW']))
    await user.keyboard('{ArrowDown}{ArrowDown}{Enter}')

    expect(field()).toHaveValue('VW')
    expect(onEnter).not.toHaveBeenCalled()
  })
})

describe('BrandField — the catalogue’s spelling once the field is left (KAN-948)', () => {
  it.each([
    ['vw', 'VW'],
    ['Volkswagen', 'VW'],
    ['mini', 'MINI'],
  ])('«%s» becomes «%s»', async (typed, brand) => {
    const { user, field } = setup()
    await user.type(field(), typed)
    await screen.findByRole('option', { name: brand })
    expect(field()).toHaveValue(typed)
    await user.tab()

    expect(field()).toHaveValue(brand)
    expect(offered()).toEqual([])
  })

  it('also when the list answers only after the field was left', async () => {
    let answer: (list: unknown) => void = () => {}
    const { user, field, asked } = setup({}, () => new Promise((resolve) => { answer = resolve }))
    await user.type(field(), 'Volkswagen')
    await user.tab()
    await waitFor(() => expect(asked()).toHaveLength(1))
    expect(field()).toHaveValue('Volkswagen')

    answer(LIST)
    await waitFor(() => expect(field()).toHaveValue('VW'))
    expect(offered()).toEqual([])
  })

  it('and when Enter ends the entry without leaving the field', async () => {
    const onEnter = vi.fn()
    const { user, field } = setup({ onEnter })
    await user.type(field(), 'vw')
    await screen.findByRole('option', { name: 'VW' })
    await user.keyboard('{Enter}')

    expect(field()).toHaveValue('VW')
    expect(onEnter).toHaveBeenCalledTimes(1)
  })

  it.each(['Studebaker', 'Volk', 'VW Golf', 'Mercedes'])('«%s» stays as typed, without a message', async (typed) => {
    const { user, field, asked } = setup()
    await user.type(field(), typed)
    await waitFor(() => expect(asked()).toHaveLength(1))
    await user.tab()

    expect(field()).toHaveValue(typed)
    expect(field()).not.toBeInvalid()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('a copied make stays untouched too where the list is still in the browser from another field', async () => {
    const queryClient = createQueryClient()
    installFakeBackend([{ method: 'GET', match: /^\/catalogue\/brands$/, handler: () => LIST }])
    const user = userEvent.setup()
    const field = () => screen.getByRole('textbox', { name: 'Marke' })
    const first = renderWithProviders(<Host initial="Studebaker" />, { queryClient })
    await user.click(field())
    await waitFor(() => expect(queryClient.getQueryData(['catalogue-brands', 'stored'])).toBeDefined())
    first.unmount()

    renderWithProviders(<Host initial="Volkswagen" />, { queryClient })
    await screen.findByRole('textbox', { name: 'Marke' })
    expect(field()).toHaveValue('Volkswagen')

    await user.click(field())
    await user.tab()
    expect(field()).toHaveValue('VW')
  })

  it('a make given by a configuration stays as it is, until it is typed over', async () => {
    const { user, field, asked } = setup({ initial: 'Volkswagen', given: 'Volkswagen' })
    await user.click(field())
    await waitFor(() => expect(asked()).toHaveLength(1))
    expect(offered()).toEqual([])
    await user.tab()
    expect(field()).toHaveValue('Volkswagen')

    await user.clear(field())
    await user.type(field(), 'volkswagen')
    await screen.findByRole('option', { name: 'VW' })
    await user.tab()
    expect(field()).toHaveValue('VW')
  })
})

describe('BrandField — without a list it is a plain text field (KAN-948)', () => {
  it.each<[string, FakeHandler]>([
    ['no connection', () => ({ state: 'notConfigured', refusal: null, items: [] })],
    ['nothing stored yet', () => ({ state: 'unavailable', refusal: null, items: [] })],
    ['a failed read', () => status(403, { error: { code: 'forbidden', message: 'no', details: null } })],
  ])('%s', async (_case, handler) => {
    const { user, field, asked } = setup({}, handler)
    await user.type(field(), 'Volkswagen')
    await waitFor(() => expect(asked()).toHaveLength(1))
    await user.tab()

    expect(field()).toHaveValue('Volkswagen')
    expect(offered()).toEqual([])
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
