import '../../../../test/texts'
import { afterEach, describe, expect, it } from 'vitest'
import i18n from '../../../../i18n'
import { bodyLine, engineLine, gearboxDriveLine } from './carSpecFacts'

// KAN-1265 PR 14b (ruling ww): «Fahrzeugdaten»'s «Motor», «Getriebe / Antrieb» and «Karosserie», composed as the
// board draws them from what the car carries — each part left out while unknown, «—» (null) when none is.
const t = i18n.t.bind(i18n)

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('the car page\'s spec lines (KAN-1265 PR 14b)', () => {
  it('composes the engine as the board does', () => {
    expect(engineLine(t, { displacementCcm: 1968, kw: 147, ps: 200, fuel: 'Diesel' })).toBe('2.0 l · 147 kW (200 PS) · Diesel')
  })

  it('says an electric car by its power and battery, without a displacement', () => {
    expect(engineLine(t, { displacementCcm: 0, kw: 210, ps: 286, batteryKwh: '77.0', fuel: 'Elektro' })).toBe(
      '210 kW (286 PS) · Batterie 77 kWh · Elektro',
    )
  })

  it('leaves out what is not known, and is null when nothing is', () => {
    expect(engineLine(t, { ps: 150 })).toBe('150 PS')
    expect(engineLine(t, { kw: 110 })).toBe('110 kW')
    expect(engineLine(t, {})).toBeNull()
    expect(gearboxDriveLine(t, {})).toBeNull()
    expect(bodyLine(t, { body: '  ' })).toBeNull()
  })

  it('puts the gears and the gearbox in one part, then the drive', () => {
    expect(gearboxDriveLine(t, { gears: 7, transmission: 'DSG', drivetrain: 'Allrad' })).toBe('7-Gang DSG · Allrad')
    expect(gearboxDriveLine(t, { transmission: 'Automat' })).toBe('Automat')
  })

  it('names the body, its doors and seats', () => {
    expect(bodyLine(t, { body: 'SUV', doors: 5, seats: 7 })).toBe('SUV · 5 Türen · 7 Sitze')
  })

  it('says each part in the UI language, with its number formats', async () => {
    await i18n.changeLanguage('fr')
    expect(bodyLine(t, { body: 'SUV', doors: 5, seats: 7 })).toBe('SUV · 5 portes · 7 places')
    expect(engineLine(t, { displacementCcm: 1968, kw: 147, ps: 200 })).toBe('2.0 l · 147 kW (200 ch)')
  })
})
