// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { installFakeBackend } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { AbsenceLabel } from '../index'

// KAN-1873, Z-D-11 — a label without a name is all a colleague without the right may know.

const HOLIDAY = { name: 'Vacances', nameTranslations: { de: 'Ferien' }, colour: 'green' } as const
const HIDDEN = { name: null, nameTranslations: null, colour: null }

beforeEach(() => {
  installFakeBackend([])
})
afterEach(async () => {
  await i18n.changeLanguage('de')
})

it("names the kind in the reader's language, dashed until it is approved", () => {
  renderWithProviders(<AbsenceLabel label={HOLIDAY} />)
  expect(screen.getByText('Ferien')).not.toHaveStyle({ borderStyle: 'dashed' })
  renderWithProviders(<AbsenceLabel label={HOLIDAY} approved={false} />)
  expect(screen.getAllByText('Ferien')[1]).toHaveStyle({ borderStyle: 'dashed' })
})

it.each([
  ['de', 'Abwesend'],
  ['fr', 'Absent'],
  ['it', 'Assente'],
  ['en', 'Away'],
])('reads the same word for every kind that is not to be known (%s)', async (language, word) => {
  await i18n.changeLanguage(language)
  const { container } = renderWithProviders(<AbsenceLabel label={HIDDEN} />)
  expect(await screen.findByText(word)).toBeInTheDocument()
  // Nothing hints that there is more: no title, no accessible name of its own.
  expect(container.querySelector('[title], [aria-label]')).toBeNull()
})
