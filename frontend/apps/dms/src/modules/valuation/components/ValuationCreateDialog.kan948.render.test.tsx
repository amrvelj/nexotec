// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../test/keyByKey'
import { ValuationCreateDialog, type ValuationCreateDialogProps } from './ValuationCreateDialog'
import type { ConfigurationRead } from '../../../api/types'

// KAN-948 (Anto, 2026-12-25): the dialog shows the value after deductions while the seller types his
// offer, and «Marke» proposes the catalogue's brands.

const BRANDS = {
  state: 'ok',
  refusal: null,
  items: ['Mercedes-Benz', 'Volvo', 'VW'].map((name) => ({ name, brandNr: null, models: [] })),
}

function setup(props: Partial<ValuationCreateDialogProps> = {}, brands: object = BRANDS) {
  const backend = installFakeBackend([
    { method: 'GET', match: /^\/integrations\/capabilities\/valuation$/, handler: () => ({ capabilityCode: 'valuation', granted: false }) },
    { method: 'GET', match: /^\/catalogue\/brands$/, handler: () => brands },
    { method: 'POST', match: /^\/valuations$/, handler: () => ({ __status: 201, body: { id: 'val-1' } }) },
  ])
  renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} {...props} />)
  const user = userEvent.setup()
  const field = (key: string) => screen.getByRole<HTMLInputElement>('textbox', { name: new RegExp(`^${i18n.t(key)}`) })
  return {
    user,
    field,
    posted: () => backend.callsTo(/^\/valuations$/, 'POST'),
    /** The body of the one valuation sent. */
    sent: async () => {
      await waitFor(() => expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(1))
      return backend.callsTo(/^\/valuations$/, 'POST')[0].body as Record<string, unknown>
    },
    fill: async (make: string) => {
      await user.type(field('valuationCreate.vin'), 'WVWZZZ1KZAW574099')
      await user.type(field('valuationCreate.model'), 'Golf')
      await user.type(field('valuationCreate.finalOffer'), '17000')
      await user.clear(field('valuationCreate.make'))
      await user.type(field('valuationCreate.make'), make)
    },
    submit: () => user.click(screen.getByRole('button', { name: i18n.t('valuationCreate.submit') })),
  }
}

const HINT = 'Darf vom Wert nach Abzügen abweichen — das ist die Verhandlung.'
const line = () => [...screen.getByTestId('valuation-after-deductions').children].map((cell) => cell.textContent)

afterEach(() => cleanup())

describe('ValuationCreateDialog — «Wert nach Abzügen» (KAN-948)', () => {
  it('reads «—» without a Rohwert, then follows the Rohwert and every deduction, never the offer', async () => {
    const { user, field } = setup()
    expect(line()).toEqual(['Wert nach Abzügen', '—'])
    expect(screen.queryByText(HINT)).not.toBeInTheDocument()

    await user.type(field('valuationCreate.providerValue'), '18500')
    expect(line()[1]).toBe("CHF 18'500.00")
    expect(screen.getByText(HINT)).toBeInTheDocument()

    for (const [label, amount] of [['Bremsen vorne', '600'], ['MFK', '750']]) {
      await user.type(field('valuationCreate.deductionLabel'), label)
      await user.type(field('valuationCreate.deductionAmount'), amount)
      await user.click(screen.getByRole('button', { name: i18n.t('valuationCreate.addDeduction') }))
    }
    expect(line()[1]).toBe("CHF 17'150.00")
    expect(field('valuationCreate.finalOffer')).toHaveValue('')

    await user.click(screen.getAllByRole('button', { name: i18n.t('common.remove') })[0])
    expect(line()[1]).toBe("CHF 17'750.00")

    await user.clear(field('valuationCreate.providerValue'))
    expect(line()[1]).toBe('—')
    expect(screen.queryByText(HINT)).not.toBeInTheDocument()
  })

  // A «-» or «.» alone is the beginning of a figure, and the input takes it out when it is left.
  it.each(['-', '.'])('a lone «%s» is no figure: not in the Rohwert, a deduction, the offer or the days', async (sign) => {
    const { user, field, fill, submit, sent, posted } = setup()
    await fill('Studebaker')
    await user.type(field('valuationCreate.providerValue'), sign)
    expect(line()[1]).toBe('—')
    await user.tab()
    expect(field('valuationCreate.providerValue')).toHaveValue('')
    expect(line()[1]).toBe('—')
    expect(screen.queryByText(HINT)).not.toBeInTheDocument()

    await user.type(field('valuationCreate.deductionLabel'), 'Bremsen vorne')
    await user.type(field('valuationCreate.deductionAmount'), sign)
    await user.click(screen.getByRole('button', { name: i18n.t('valuationCreate.addDeduction') }))
    expect(screen.getByText(i18n.t('valuationCreate.deductionMissing.amount'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('common.remove') })).not.toBeInTheDocument()

    await user.clear(field('valuationCreate.finalOffer'))
    await user.type(field('valuationCreate.finalOffer'), sign)
    await submit()
    expect(screen.getByText(i18n.t('valuationCreate.missing.finalOffer'))).toBeInTheDocument()
    expect(posted()).toHaveLength(0)

    await user.type(field('valuationCreate.finalOffer'), '17000')
    await user.tripleClick(screen.getByRole('textbox', { name: i18n.t('valuationCreate.validForDays') }))
    await user.keyboard(sign)
    await submit()
    expect(await sent()).toMatchObject({ providerValue: null, finalOffer: '17000', deductions: [], validForDays: 30 })
  })

  // KAN-1714: «-5» lost its sign on the way and was sent as 5 days.
  it('«Gültig für (Tage)» refuses -5 typed over the 30: it stays -5 and nothing is sent', async () => {
    const { user, fill, submit, sent, posted } = setup()
    await fill('Studebaker')
    const days = screen.getByRole('textbox', { name: i18n.t('valuationCreate.validForDays') })
    await user.tripleClick(days)
    await user.keyboard('-5')
    await user.tab()
    expect(days).toHaveValue('-5')
    await submit()
    expect(await screen.findByText(i18n.t('common.notBetween', { lowest: '1', highest: '365' }))).toBeInTheDocument()
    expect(posted()).toHaveLength(0)
    await keyByKey(user, days, '5')
    await submit()
    expect(await sent()).toMatchObject({ validForDays: 5 })
  })

  it('a figure typed over another one keeps its decimal point', async () => {
    const { user, field } = setup()
    const amount = field('valuationCreate.providerValue')
    await user.type(amount, '1000')
    amount.setSelectionRange(0, amount.value.length)
    await user.keyboard('.5')
    expect(line()[1]).toBe('CHF 0.50')
  })
})

describe('ValuationCreateDialog — «Marke» proposes the catalogue’s brands (KAN-948)', () => {
  it('a typed «Volkswagen» reads «VW» before it is saved, and is saved so', async () => {
    const { user, field, fill, submit, sent } = setup()
    await fill('Volkswagen')
    await screen.findByRole('option', { name: 'VW' })
    await user.tab()
    expect(field('valuationCreate.make')).toHaveValue('VW')
    await submit()

    expect((await sent()).vehicleMake).toBe('VW')
  })

  it('⌘↵ from inside the field saves the catalogue’s name too', async () => {
    const { user, field, fill, sent } = setup()
    await fill('volkswagen')
    await screen.findByRole('option', { name: 'VW' })
    await user.keyboard('{Control>}{Enter}{/Control}')

    expect((await sent()).vehicleMake).toBe('VW')
    expect(field('valuationCreate.make')).toHaveValue('VW')
  })

  it('Enter on a proposal takes it and sends nothing', async () => {
    const { user, field, fill, submit, sent } = setup()
    await fill('Merc')
    await screen.findByRole('option', { name: 'Mercedes-Benz' })
    await user.keyboard('{ArrowDown}{Enter}')
    expect(field('valuationCreate.make')).toHaveValue('Mercedes-Benz')
    await submit()

    expect((await sent()).vehicleMake).toBe('Mercedes-Benz')
  })

  it('Escape closes the open proposals first, the dialog only on the next press', async () => {
    const onClose = vi.fn()
    const { user, field } = setup({ onClose })
    await user.type(field('valuationCreate.make'), 'Vol')
    await screen.findByRole('option', { name: 'Volvo' })
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('option')).not.toBeInTheDocument())
    expect(onClose).not.toHaveBeenCalled()
    expect(field('valuationCreate.make')).toHaveValue('Vol')

    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('a make the catalogue does not know, or no list at all, is saved as typed', async () => {
    const { fill, submit, sent } = setup({}, { state: 'notConfigured', refusal: null, items: [] })
    await fill('Studebaker')
    await submit()

    expect((await sent()).vehicleMake).toBe('Studebaker')
    expect(within(screen.getByRole('dialog')).queryByText(i18n.t('valuationCreate.missing.make'))).not.toBeInTheDocument()
  })

  it('a configuration’s make is sent as the configuration has it', async () => {
    const configuration = {
      id: 'cfg-1', mode: 'record', vin: 'WVWZZZ1KZAW574099', vehicleId: null, brandDisplayName: 'Volkswagen',
      modelGroupName: 'Golf', mileageKm: null, firstRegistrationDate: null, licencePlate: null, catalogueVariantId: null,
      spec: { trimName: null }, options: [], priceLines: [],
    } as unknown as ConfigurationRead
    const { user, field, submit, sent } = setup({ configuration })
    await user.click(field('valuationCreate.make'))
    await user.tab()
    await user.type(field('valuationCreate.finalOffer'), '17000')
    await submit()

    expect((await sent()).vehicleMake).toBe('Volkswagen')
  })
})

// KAN-1652: a valuation of no or minus ten days had expired before it was made.
describe('ValuationCreateDialog — «Gültig für (Tage)» is 1 to 365 whole days (KAN-1652)', () => {
  // KAN-1714: outside the bounds it is the field's own sentence, as everywhere; the form says what is no whole day.
  const outside = () => i18n.t('common.notBetween', { lowest: '1', highest: '365' })
  const noWholeDay = () => i18n.t('valuationCreate.missing.validForDays', { min: 1, max: 365 })
  it.each([
    ['0', outside],
    ['366', outside],
    ['0.5', outside],
    ['30,5', noWholeDay],
  ])('«%s» stands as typed, is refused at the field and sends nothing', async (typed, sentence) => {
    const { user, fill, submit, sent, posted } = setup()
    await fill('Studebaker')
    const days = screen.getByRole('textbox', { name: i18n.t('valuationCreate.validForDays') })
    expect((await keyByKey(user, days, typed)).at(-1)).toBe(typed.replace(',', '.'))
    await submit()
    expect(await screen.findByText(sentence())).toBeInTheDocument()
    expect(days).toHaveValue(typed.replace(',', '.'))
    expect(posted()).toHaveLength(0)

    await keyByKey(user, days, '365')
    await submit()
    expect(await sent()).toMatchObject({ validForDays: 365 })
  })

  it('left empty it is the default of 30 days again', async () => {
    const { user } = setup()
    const days = screen.getByRole('textbox', { name: i18n.t('valuationCreate.validForDays') })
    expect(await keyByKey(user, days, '')).toEqual([])
    expect(days).toHaveValue('')
    await user.tab()
    expect(days).toHaveValue('30')
  })

  it('the three amounts are typed key by key', async () => {
    const { user, field } = setup()
    for (const label of ['valuationCreate.providerValue', 'valuationCreate.finalOffer', 'valuationCreate.deductionAmount'])
      expect(await beginningsLost(user, field(label), { prefix: 'CHF ' })).toEqual([])
  })
})
