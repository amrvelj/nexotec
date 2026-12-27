// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import type { NumberRangeRead } from '../../../../api/types'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { keyByKey } from '../../../../test/keyByKey'
import { installFakeBackend, status, type FakeRequest } from '../../../../test/fakeBackend'
import { NumberRangeDialog } from './NumberRangeDialog'

// KAN-1674 — beside the example number the dialog says in words how the number is built, always
// for the pattern the example shown belongs to; a pattern without an example shows its error alone.

const SERVICE_ORDER: NumberRangeRead = {
  documentType: 'service_order', module: 'aftersales', pattern: 'SA-{year}-{counter:5}', startValue: 1,
  yearlyReset: true, lastValue: 41, nextNumber: 'SA-2026-00042', frozenAt: null, inUse: true, version: 2,
}
const OFFER: NumberRangeRead = {
  ...SERVICE_ORDER, documentType: 'offer', module: 'sales', pattern: 'O-{counter:6}', yearlyReset: false,
  nextNumber: 'O-000042',
}

type Preview = { pattern: string; startValue: number; yearlyReset: boolean }

function open(range: NumberRangeRead, preview: (body: Preview) => unknown = () => ({ nextNumber: range.nextNumber })) {
  installFakeBackend([
    { method: 'POST', match: /\/number-range-previews$/, handler: (req: FakeRequest) => preview(req.body as Preview) },
  ])
  renderWithProviders(<NumberRangeDialog dealershipId="dealership-1" range={range} onClose={vi.fn()} onSave={vi.fn()} />)
}

const words = () => screen.queryByTestId('number-rule')?.textContent
const patternField = () => screen.findByRole('textbox', { name: (n) => n.startsWith(i18n.t('numberRanges.pattern')) })

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('NumberRangeDialog says the rule in words (KAN-1674)', () => {
  it('a range that starts again every year', async () => {
    open(SERVICE_ORDER)
    expect(await screen.findByText('SA-2026-00042')).toBeInTheDocument()
    expect(words()).toBe('Aufbau: «SA», dann das Jahr, dann eine Nummer mit 5 Stellen. Die Nummer beginnt jedes Jahr neu bei 1.')
  })

  it('a range that carries on over the years', async () => {
    open(OFFER)
    expect(await screen.findByText('O-000042')).toBeInTheDocument()
    expect(words()).toBe('Aufbau: «O», dann eine Nummer mit 6 Stellen. Die Nummer läuft über die Jahre weiter.')
  })

  it.each([
    ['fr', 'Composition : «SA», puis l\'année, puis un numéro à 5 chiffres. Le numéro recommence chaque année à 1.'],
    ['it', 'Composizione: «SA», poi l\'anno, poi un numero di 5 cifre. Il numero riparte ogni anno da 1.'],
    ['en', 'Structure: «SA», then the year, then a number with 5 digits. The number starts again at 1 every year.'],
  ])('reads as a sentence in %s', async (language, sentence) => {
    await i18n.changeLanguage(language)
    open(SERVICE_ORDER)
    await waitFor(() => expect(words()).toBe(sentence))
  })

  it('follows pattern, start value and yearly restart, together with the example they give', async () => {
    const user = userEvent.setup()
    let answer: (() => void) | undefined
    open(OFFER, (body) =>
      body.yearlyReset
        ? new Promise((resolve) => {
            answer = () => resolve({ nextNumber: 'OF-2026-0500' })
          })
        : { nextNumber: 'O-000042' },
    )
    const pattern = await patternField()
    await user.click(screen.getByRole('checkbox', { name: i18n.t('numberRanges.yearlyReset') }))
    const start = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('numberRanges.startValue')) })
    await user.clear(start)
    await user.type(start, '500')
    await user.clear(pattern)
    await user.type(pattern, 'OF-{{year}-{{counter:4}')
    await waitFor(() => expect(answer).toBeDefined())

    // Not answered yet: the words are still those of the example on screen.
    expect(screen.getByText('O-000042')).toBeInTheDocument()
    expect(words()).toContain('mit 6 Stellen. Die Nummer läuft über die Jahre weiter.')

    await waitFor(() => {
      answer!()
      expect(screen.getByText('OF-2026-0500')).toBeInTheDocument()
    })
    expect(words()).toBe('Aufbau: «OF», dann das Jahr, dann eine Nummer mit 4 Stellen. Die Nummer beginnt jedes Jahr neu bei 500.')
  })

  it('a pattern the server refuses shows the refusal alone, an empty one its own error', async () => {
    const user = userEvent.setup()
    open(OFFER, (body) =>
      body.pattern === OFFER.pattern
        ? { nextNumber: 'O-000042' }
        : status(422, {
            error: { code: 'unprocessable', message: 'x', details: { reason: 'number_pattern_location_unavailable' } },
          }),
    )
    const pattern = await patternField()
    const refusal = i18n.t('apiRefusal.reasons.number_pattern_location_unavailable')
    await user.clear(pattern)
    expect(screen.getByText(i18n.t('numberRanges.missing.pattern'))).toBeInTheDocument()
    expect(words()).toBeUndefined()
    expect(screen.queryByText('O-000042')).not.toBeInTheDocument()

    await user.type(pattern, '{{location_code}{{counter:5}')
    expect(await screen.findByText(refusal)).toBeInTheDocument()
    expect(words()).toBeUndefined()
    expect(screen.queryByText('O-000042')).not.toBeInTheDocument()

    await user.clear(pattern)
    expect(screen.queryByText(refusal)).not.toBeInTheDocument()
    expect(screen.getByText(i18n.t('numberRanges.missing.pattern'))).toBeInTheDocument()
  })
})

describe('NumberRangeDialog — the start value keeps what is typed (KAN-1652)', () => {
  it('«1.5» and an emptied field are refused, not made 15 or 1, and no example is asked for them', async () => {
    const user = userEvent.setup()
    const asked: number[] = []
    installFakeBackend([
      {
        method: 'POST',
        match: /\/number-range-previews$/,
        handler: (req: FakeRequest) => {
          asked.push((req.body as Preview).startValue)
          return { nextNumber: 'O-000042' }
        },
      },
    ])
    const onSave = vi.fn()
    renderWithProviders(<NumberRangeDialog dealershipId="dealership-1" range={OFFER} onClose={vi.fn()} onSave={onSave} />)
    await patternField()
    const start = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('numberRanges.startValue')) })
    const save = screen.getByRole('button', { name: i18n.t('common.save') })
    expect(await keyByKey(user, start, '1.5')).toEqual(['1', '1.', '1.5'])
    await user.click(save)
    expect(await screen.findByText(i18n.t('numberRanges.missing.startValue'))).toBeInTheDocument()
    await user.clear(start)
    expect(start).toHaveValue('')
    await user.click(save)
    // KAN-1714: below 1 it stays as typed, the field names the bound, and no example is asked for it.
    expect(await keyByKey(user, start, '-5')).toEqual(['-', '-5'])
    await user.click(save)
    expect(await screen.findByText(i18n.t('common.notBelow', { limit: '1' }))).toBeInTheDocument()
    expect(start).toHaveValue('-5')
    expect(onSave).not.toHaveBeenCalled()

    await keyByKey(user, start, '500')
    await user.click(save)
    await waitFor(() => expect(onSave).toHaveBeenCalledOnce())
    expect(onSave.mock.calls[0][1]).toMatchObject({ startValue: 500 })
    expect(asked.every((value) => Number.isInteger(value) && value >= 1)).toBe(true)
  })
})
