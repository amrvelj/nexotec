// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import i18n from '../../../../i18n'
import type { VehiclePlateRead } from '../../../../api/types'
import { testTheme } from '../../../../test/testTheme'
import { PlatesTab } from './PlatesTab'

// KAN-1379: a plate typed wrong on a contract and corrected there stays in the car's history as never valid.
const plate = (id: string, over: Partial<VehiclePlateRead>) =>
  ({ id, canton: 'ZH', isInterchangeable: false, plateGroupId: null, version: 1, validTo: null, ...over }) as VehiclePlateRead
// Recorded for a day still to come and voided: its end, the day before, may lie ahead of today.
const VOIDED = plate('p1', { plate: 'ZH 137901', validFrom: '2099-12-20', validTo: '2099-12-19' })
const CURRENT = plate('p2', { plate: 'ZH 137910', validFrom: '2026-12-20' })
const ENDED = plate('p3', { plate: 'ZH 5', validFrom: '2026-01-05', validTo: '2026-01-05' })

const row = (name: string) => within(screen.getByText(name).closest('tr')!)
const end = () => i18n.t('vehicleDetail.plates.end')

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('PlatesTab — a plate that was corrected on the contract', () => {
  it.each(['de', 'fr', 'it', 'en'])('says that it was never valid, and offers no «beenden» (%s)', async (language) => {
    await i18n.changeLanguage(language)
    render(
      <MantineProvider theme={testTheme} env="test">
        <PlatesTab plates={[CURRENT, VOIDED, ENDED]} loading={false} onEnd={() => {}} />
      </MantineProvider>,
    )
    expect(row('ZH 137901').getByText(i18n.t('vehicleDetail.plates.voided'))).toBeInTheDocument()
    expect(row('ZH 137901').queryByRole('button', { name: end() })).toBeNull()

    expect(row('ZH 137910').getByText(i18n.t('vehicleDetail.plates.current'))).toBeInTheDocument()
    expect(row('ZH 137910').getByRole('button', { name: end() })).toBeInTheDocument()
    // One day on the car is a day on the car.
    expect(row('ZH 5').getAllByText('05.01.2026')).toHaveLength(2)
  })
})
