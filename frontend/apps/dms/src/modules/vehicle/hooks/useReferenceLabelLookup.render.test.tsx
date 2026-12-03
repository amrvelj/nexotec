// @vitest-environment jsdom
import { StrictMode } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import i18n from '../../../i18n'
import { installFakeBackend } from '../../../test/fakeBackend'
import { useReferenceLabelLookup } from './useReferenceLabelLookup'

const LISTS: Record<string, [string, string, string, string, string]> = {
  vehicle_kind: ['passenger_car', 'Personenwagen', 'Voiture de tourisme', 'Autovettura', 'Passenger car'],
  body_style: ['suv', 'SUV', 'SUV (fr)', 'SUV (it)', 'SUV (en)'],
  transmission: ['automatic', 'Automat', 'Automatique', 'Automatico', 'Automatic'],
  drivetrain: ['awd', 'Allrad', 'Intégrale', 'Integrale', 'All-wheel drive'],
  vehicle_class: ['medium', 'Mittelklasse', 'Classe moyenne', 'Classe media', 'Mid-size'],
  consumption_norm: ['wltp', 'WLTP', 'WLTP (fr)', 'WLTP (it)', 'WLTP (en)'],
}
const CODES = Object.keys(LISTS)

function Probe() {
  const lookup = useReferenceLabelLookup(CODES)
  return <ul>{CODES.map((c) => <li key={c} data-testid={c}>{lookup.label(c, LISTS[c][0])}</li>)}</ul>
}

let release: (() => void)[] = []
function backend(delayed: boolean) {
  installFakeBackend([{
    method: 'GET',
    match: /\/reference-data\/[a-z_]+$/,
    handler: async (req) => {
      const listCode = req.pathname.split('/').pop()!
      const [valueCode, labelDe, labelFr, labelIt, labelEn] = LISTS[listCode]
      if (delayed) await new Promise<void>((r) => release.push(r))
      return { items: [{ id: listCode, listCode, valueCode, labelDe, labelFr, labelIt, labelEn, sortOrder: 0, active: true, version: 1 }], nextCursor: null }
    },
  }])
}

afterEach(async () => {
  release.forEach((r) => r())
  release = []
  await act(() => i18n.changeLanguage('de'))
})

describe('useReferenceLabelLookup across a language switch', () => {
  for (const [lng, column] of [['fr', 2], ['it', 3], ['en', 4]] as const) {
    it(`resolves every label after a switch to ${lng}`, async () => {
      await i18n.loadLanguages(lng)
      backend(false)
      render(<StrictMode><QueryClientProvider client={new QueryClient()}><Probe /></QueryClientProvider></StrictMode>)
      await waitFor(() => expect(screen.getByTestId('vehicle_kind')).toHaveTextContent('Personenwagen'))
      await act(() => i18n.changeLanguage(lng))
      for (const c of CODES) await waitFor(() => expect(screen.getByTestId(c)).toHaveTextContent(LISTS[c][column]))
    })
    it(`resolves every label when the switch to ${lng} lands mid-request`, async () => {
      await i18n.loadLanguages(lng)
      backend(true)
      render(<StrictMode><QueryClientProvider client={new QueryClient()}><Probe /></QueryClientProvider></StrictMode>)
      await waitFor(() => expect(release.length).toBe(CODES.length))
      await act(() => i18n.changeLanguage(lng))
      act(() => { release.forEach((r) => r()); release = [] })
      for (const c of CODES) await waitFor(() => expect(screen.getByTestId(c)).toHaveTextContent(LISTS[c][column]))
    })
  }
})
