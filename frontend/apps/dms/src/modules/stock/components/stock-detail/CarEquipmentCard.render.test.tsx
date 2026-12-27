// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import type { EquipmentRead } from '../../../../api/types'
import { CarEquipmentCard } from './CarEquipmentCard'

// KAN-152 item 3 — the equipment card reads the generated EquipmentRead (the endpoint declares its
// response_model), never a hand-written interface. KAN-1265 PR 14: on «Technik & Ausstattung».
const EQUIPMENT: EquipmentRead = {
  ausstattungCodes: ['A1'],
  extras: ['Anhängerkupplung'],
  eigenschaften: ['Nichtraucher'],
  providerAusstattung: { de: 'Navigationssystem' },
}

describe('CarEquipmentCard', () => {
  it('renders the three equipment lists the API returns', async () => {
    installFakeBackend([{ match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT }])
    renderWithProviders(<CarEquipmentCard stockItemId="st-1" />)

    expect(await screen.findByText(i18n.t('stockDetail.publishing.equipment.title'))).toBeInTheDocument()
    expect(screen.getByText('A1')).toBeInTheDocument()
    expect(screen.getByText('Anhängerkupplung')).toBeInTheDocument()
    expect(screen.getByText('Nichtraucher')).toBeInTheDocument()
  })
})
