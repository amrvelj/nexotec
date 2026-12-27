// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import { installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { GOLF_CANDIDATE, catalogueVariant, configurationRead, identification } from '../../test/configuratorFixtures'
import { IdentificationPanel } from './IdentificationPanel'

// C-D (KAN-42) — FR-C-02 on screen: one input, the FR-V-06 picker on every
// ambiguous answer, nothing selected for the advisor, a best match only
// applied on confirmation, and no trace of a missing VIN entitlement.

const WECHSELSCHILD = identification({
  kind: 'kontrollschild',
  matchMethod: 'kontrollschild',
  outcome: 'plate_records',
  observed: { ...identification().observed, licencePlate: 'ZH999999' },
  plateRecords: [
    {
      vehicleKindCode: '01', brandName: 'Alfa Romeo', modelDescription: 'Giulietta 1.4 TB', productionFrom: 2010,
      productionTo: 2013, typeApprovalNumber: '1AB234', firstRegistrationDate: '2011-05-12', stammnummer: '111222333', variant: null,
      variants: [], vin: null,
    },
    {
      vehicleKindCode: '01', brandName: 'Volkswagen', modelDescription: 'Golf GTI', productionFrom: 2021,
      productionTo: null, typeApprovalNumber: '2CD456', firstRegistrationDate: '2022-03-01', stammnummer: '444555666', variant: null,
      variants: [], vin: null,
    },
  ],
  plateRecordsInterchangeable: true,
})

const ONE_VARIANT = identification({
  kind: 'typenschein',
  matchMethod: 'typenschein',
  outcome: 'variants',
  observed: { ...identification().observed, typeApprovalNumber: '2CD456' },
  variants: [GOLF_CANDIDATE],
})

function setup(routes: FakeRoute[], allowedModes: ('build' | 'record')[] = ['build', 'record']) {
  const backend = installFakeBackend([
    { method: 'GET', match: /^\/catalogue\/variants\/v1$/, handler: () => catalogueVariant() },
    ...routes,
  ])
  const onStart = vi.fn()
  const onReuse = vi.fn()
  renderWithProviders(<IdentificationPanel allowedModes={allowedModes} onStart={onStart} onReuse={onReuse} />)
  return { backend, onStart, onReuse }
}

async function identify(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(screen.getByLabelText(i18n.t('configurator.find.idLabel'), { exact: false }), text)
  await user.click(screen.getByRole('button', { name: i18n.t('configurator.identify.submit') }))
}

describe('IdentificationPanel', () => {
  it('sends every kind of input through the same single field, without asking which it is', async () => {
    const user = userEvent.setup()
    const { backend } = setup([
      { method: 'GET', match: /^\/vehicle-identification$/, handler: () => identification({ kind: 'kontrollschild' }) },
    ])

    await identify(user, 'ZH 999 999')
    await screen.findByText(i18n.t('configurator.identify.recognisedAs', { kind: i18n.t('configurator.identify.kind.kontrollschild') }))

    const calls = backend.calls.filter((c) => c.pathname === '/vehicle-identification')
    expect(calls).toHaveLength(1)
    expect(calls[0].params.get('q')).toBe('ZH 999 999')
  })

  it('shows a Wechselschild as a legitimate picker and selects nothing by itself', async () => {
    const user = userEvent.setup()
    const { backend, onStart } = setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: (req) => (req.params.get('q') === '2CD456' ? ONE_VARIANT : WECHSELSCHILD),
      },
    ])

    await identify(user, 'ZH999999')
    const picker = await screen.findByText(i18n.t('configurator.identify.plateRecords.wechselschild'))
    expect(screen.queryByText(i18n.t('configurator.identify.plateRecords.conflict'))).not.toBeInTheDocument()
    // Legitimate, not an error: the informational alert, not the conflict one.
    expect(screen.getByTestId('plate-records-interchangeable')).toBeInTheDocument()
    expect(screen.queryByTestId('plate-records-conflict')).not.toBeInTheDocument()
    expect(screen.getByText('Alfa Romeo Giulietta 1.4 TB')).toBeInTheDocument()
    expect(screen.getByText('Volkswagen Golf GTI')).toBeInTheDocument()
    expect(onStart).not.toHaveBeenCalled()
    expect(backend.calls.some((c) => c.method === 'POST')).toBe(false)
    expect(picker).toBeInTheDocument()

    // Picking the Golf resolves its Typenschein; even one variant is a row
    // the advisor picks.
    await user.click(screen.getByText('Volkswagen Golf GTI'))
    await screen.findByText(i18n.t('configurator.identify.variantTitle'))
    expect(onStart).not.toHaveBeenCalled()

    // KAN-919: the model and the trim once — «Golf GTI» under «Golf», trim «GTI».
    await user.click(screen.getByText('Volkswagen Golf GTI'))
    await waitFor(() => expect(onStart).toHaveBeenCalledTimes(1))
    const start = onStart.mock.calls[0][0]
    expect(start.matchMethod).toBe('kontrollschild')
    expect(start.observed).toMatchObject({
      licencePlate: 'ZH999999',
      stammnummer: '444555666',
      firstRegistrationDate: '2022-03-01',
      typeApprovalNumber: '2CD456',
    })
    expect(start.confirmedBestMatchCode).toBeUndefined()
  })

  it('offers the variant the provider named for a picked record, with no lookup at its Typenschein (KAN-592)', async () => {
    const user = userEvent.setup()
    const NAMED = {
      ...WECHSELSCHILD,
      plateRecords: [WECHSELSCHILD.plateRecords[0], { ...WECHSELSCHILD.plateRecords[1], variant: GOLF_CANDIDATE, variants: [GOLF_CANDIDATE] }],
    }
    const { backend, onStart } = setup([
      { method: 'GET', match: /^\/vehicle-identification$/, handler: () => NAMED },
    ])

    await identify(user, 'ZH999999')
    await screen.findByText(i18n.t('configurator.identify.plateRecords.wechselschild'))

    // Picking the Golf offers its one candidate — the advisor still confirms it.
    await user.click(screen.getByText('Volkswagen Golf GTI'))
    await screen.findByText(i18n.t('configurator.identify.variantTitle'))
    expect(onStart).not.toHaveBeenCalled()
    const lookups = backend.calls.filter((c) => c.pathname === '/vehicle-identification')
    expect(lookups.map((c) => c.params.get('q'))).toEqual(['ZH999999'])

    await user.click(screen.getByText('Volkswagen Golf GTI'))
    await waitFor(() => expect(onStart).toHaveBeenCalledTimes(1))
    expect(backend.calls.filter((c) => c.pathname === '/vehicle-identification')).toHaveLength(1)
    const start = onStart.mock.calls[0][0]
    expect(start.variant.id).toBe(catalogueVariant().id)
    expect(start.matchMethod).toBe('kontrollschild')
    expect(start.observed).toMatchObject({
      licencePlate: 'ZH999999',
      stammnummer: '444555666',
      firstRegistrationDate: '2022-03-01',
      typeApprovalNumber: '2CD456',
    })
  })

  it('titles a genuine plate conflict as a conflict, not as a Wechselschild', async () => {
    const user = userEvent.setup()
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () => ({ ...WECHSELSCHILD, plateRecordsInterchangeable: false, plateRecordsConflict: true }),
      },
    ])

    await identify(user, 'GE111111')
    expect(await screen.findByText(i18n.t('configurator.identify.plateRecords.conflict'))).toBeInTheDocument()
    expect(screen.getByTestId('plate-records-conflict')).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('configurator.identify.plateRecords.wechselschild'))).not.toBeInTheDocument()
  })

  it('offers a plate record whose Stammnummer the account may not see, without an empty line (KAN-593)', async () => {
    // The identAPI's `vrn` depends on the account's user group: a record may
    // come without it. The car is still offered by its Typenschein; its
    // sublabel shows the first registration alone — no «null», no stray «·».
    const user = userEvent.setup()
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () => ({
          ...WECHSELSCHILD,
          plateRecords: [WECHSELSCHILD.plateRecords[0], { ...WECHSELSCHILD.plateRecords[1], stammnummer: null }],
        }),
      },
    ])

    await identify(user, 'ZH999999')
    const alert = await screen.findByTestId('plate-records-interchangeable')
    expect(within(alert).getByText('Volkswagen Golf GTI')).toBeInTheDocument()
    expect(alert).not.toHaveTextContent('null')
    expect(alert).not.toHaveTextContent(/·\s*·|^·|·$/)
    expect(alert).toHaveTextContent('111.222.333')
    expect(alert).not.toHaveTextContent('444.555.666')
  })

  it('applies a best match only when the advisor confirms it', async () => {
    const user = userEvent.setup()
    const { backend, onStart } = setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () =>
          identification({
            outcome: 'variants',
            observed: { ...identification().observed, typeApprovalNumber: '9ZZ001' },
            variants: [GOLF_CANDIDATE, { ...GOLF_CANDIDATE, catalogueVariantId: 'v2', variantName: 'Golf R' }],
            bestMatchAvailable: true,
          }),
      },
      {
        method: 'GET',
        match: /^\/vehicle-identification\/best-match$/,
        handler: () => ({
          candidate: GOLF_CANDIDATE,
          matchCode: 2,
          newPrice: '48900',
          newPriceSource: 'document',
          fields: [
            { field: 'typeApprovalNumber', entered: '9ZZ001', matched: '9ZZ001', agrees: true },
            { field: 'newPrice', entered: '48900', matched: '42500.00', agrees: false },
          ],
          requiresConfirmation: true,
        }),
      },
    ])

    await identify(user, '9ZZ001')
    await screen.findByText(i18n.t('configurator.identify.variantsTitle'))
    const bestMatch = screen.getByTestId('best-match')
    // KAN-1652: the price is typed key by key, and a lone «-» asks nothing.
    const newPrice = within(bestMatch).getByLabelText(i18n.t('configurator.bestMatch.newPrice'))
    expect(await beginningsLost(user, newPrice, { prefix: 'CHF ' })).toEqual([])
    await user.click(within(bestMatch).getByRole('button', { name: i18n.t('configurator.bestMatch.ask') }))
    expect(within(bestMatch).getByText(i18n.t('configurator.bestMatch.missing.newPrice'))).toBeInTheDocument()
    expect(backend.calls.some((c) => c.pathname === '/vehicle-identification/best-match')).toBe(false)
    await keyByKey(user, newPrice, '48900')
    await user.click(within(bestMatch).getByRole('textbox', { name: i18n.t('configurator.bestMatch.source.label') }))
    await user.click(await screen.findByText(i18n.t('configurator.bestMatch.source.document')))
    await user.click(within(bestMatch).getByRole('button', { name: i18n.t('configurator.bestMatch.ask') }))

    const proposal = await screen.findByTestId('best-match-proposal')
    expect(within(proposal).getByText(i18n.t('configurator.bestMatch.matchCode.2'))).toBeInTheDocument()
    expect(within(proposal).getByText(i18n.t('configurator.bestMatch.differs'))).toBeInTheDocument()
    const asked = backend.calls.find((c) => c.pathname === '/vehicle-identification/best-match')!
    expect(asked.params.get('newPriceSource')).toBe('document')
    expect(onStart).not.toHaveBeenCalled()

    await user.click(within(proposal).getByRole('button', { name: i18n.t('configurator.bestMatch.confirm') }))
    await waitFor(() => expect(onStart).toHaveBeenCalledTimes(1))
    expect(onStart.mock.calls[0][0].confirmedBestMatchCode).toBe(2)
  })

  // KAN-1634: only a provider answer without a match reads «keine Übereinstimmung»; a declined
  // request, an outage or an incomplete connection says so, in the API's own reason.
  it.each(['not_entitled', 'provider_unavailable', 'provider_not_configured', 'no_best_match'])(
    'a refused best match (%s) shows the API reason',
    async (reason) => {
      const user = userEvent.setup()
      setup([
        {
          method: 'GET',
          match: /^\/vehicle-identification$/,
          handler: () =>
            identification({
              outcome: 'variants',
              observed: { ...identification().observed, typeApprovalNumber: '9ZZ001' },
              variants: [GOLF_CANDIDATE, { ...GOLF_CANDIDATE, catalogueVariantId: 'v2', variantName: 'Golf R' }],
              bestMatchAvailable: true,
            }),
        },
        {
          method: 'GET',
          match: /^\/vehicle-identification\/best-match$/,
          handler: () => status(422, { error: { code: 'unprocessable_entity', message: 'x', details: { reason } } }),
        },
      ])

      await identify(user, '9ZZ001')
      const bestMatch = within(await screen.findByTestId('best-match'))
      await user.type(bestMatch.getByLabelText(i18n.t('configurator.bestMatch.newPrice')), '48900')
      await user.click(bestMatch.getByRole('textbox', { name: i18n.t('configurator.bestMatch.source.label') }))
      await user.click(await screen.findByText(i18n.t('configurator.bestMatch.source.document')))
      await user.click(bestMatch.getByRole('button', { name: i18n.t('configurator.bestMatch.ask') }))

      expect(await bestMatch.findByText(i18n.t(`apiRefusal.reasons.${reason}`))).toBeInTheDocument()
      if (reason !== 'no_best_match') {
        expect(bestMatch.queryByText(i18n.t('apiRefusal.reasons.no_best_match'))).toBeNull()
      }
    },
  )

  // KAN-868: «Identifizieren» and the best match's «Abfragen» are never held back — each says
  // what is missing beside its field and asks nothing.
  it('identifying with nothing entered says so beside the field and asks nothing', async () => {
    const user = userEvent.setup()
    const { backend } = setup([])
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.identify.submit') }))
    expect(screen.getByText(i18n.t('configurator.find.idMissing'))).toBeInTheDocument()
    expect(backend.calls.filter((c) => c.pathname === '/vehicle-identification')).toHaveLength(0)
  })

  it('asking for a best match without a new price or its source says so and asks nothing', async () => {
    const user = userEvent.setup()
    const { backend } = setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () =>
          identification({
            outcome: 'variants',
            observed: { ...identification().observed, typeApprovalNumber: '9ZZ001' },
            variants: [GOLF_CANDIDATE, { ...GOLF_CANDIDATE, catalogueVariantId: 'v2', variantName: 'Golf R' }],
            bestMatchAvailable: true,
          }),
      },
    ])
    await identify(user, '9ZZ001')
    const bestMatch = within(await screen.findByTestId('best-match'))
    await user.click(bestMatch.getByRole('button', { name: i18n.t('configurator.bestMatch.ask') }))
    expect(bestMatch.getByText(i18n.t('configurator.bestMatch.missing.newPrice'))).toBeInTheDocument()
    expect(bestMatch.getByText(i18n.t('configurator.bestMatch.missing.source'))).toBeInTheDocument()
    // KAN-1714: a price of 0 stays, is refused with its bound, and asks nothing either.
    await keyByKey(user, bestMatch.getByLabelText(i18n.t('configurator.bestMatch.newPrice')), '0')
    await user.click(bestMatch.getByRole('button', { name: i18n.t('configurator.bestMatch.ask') }))
    expect(await bestMatch.findByText(i18n.t('common.notBelow', { limit: 'CHF 1.00' }))).toBeInTheDocument()
    expect(backend.calls.filter((c) => c.pathname === '/vehicle-identification/best-match')).toHaveLength(0)
  })

  it('says a VIN lookup is not in the contract and how to go on (KAN-549)', async () => {
    const user = userEvent.setup()
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () =>
          identification({
            kind: 'vin',
            matchMethod: 'vin',
            observed: { ...identification().observed, vin: 'WVWZZZ1KZAW000099' },
            notes: ['vin_decode_not_entitled'],
          }),
      },
    ])

    await identify(user, 'WVWZZZ1KZAW000099')
    await screen.findByText(i18n.t('configurator.identify.none'))
    expect(screen.getByText(i18n.t('configurator.identify.notes.vin_decode_not_entitled'))).toBeTruthy()
    expect(screen.getByTestId('identification-result').textContent).toMatch(/nicht im Vertrag/)
  })

  // KAN-933: asked and refused with the provider's own 403 — never «nicht im Vertrag».
  it.each([
    ['vin', 'WVWZZZ1KZAW000099', 'vin_decode_refused', /Stammnummer oder Typenschein identifizieren/],
    ['kontrollschild', 'ZH911002', 'plate_lookup_refused', /Stammnummer oder Typenschein identifizieren/],
    ['stammnummer', '900911001', 'provider_refused', /im Katalog suchen oder manuell konfigurieren/],
  ] as const)('says the provider refused a %s query and how to go on (KAN-933)', async (kind, query, note, wayOn) => {
    const user = userEvent.setup()
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () => identification({ kind, matchMethod: kind, notes: [note] }),
      },
    ])

    await identify(user, query)
    const line = await screen.findByText(i18n.t(`configurator.identify.notes.${note}`))
    expect(line).toHaveTextContent(/^Abfrage vom Anbieter abgelehnt/)
    expect(line).toHaveTextContent(wayOn)
    expect(screen.getByTestId('identification-result')).not.toHaveTextContent(/Vertrag|freigeschaltet/)
  })

  it('refuses to reuse a configuration in a mode this host does not allow', async () => {
    const user = userEvent.setup()
    const { onReuse } = setup(
      [
        {
          method: 'GET',
          match: /^\/vehicle-identification$/,
          handler: () =>
            identification({
              kind: 'vin',
              matchMethod: 'vin',
              outcome: 'existing_vehicle',
              existingVehicle: {
                vehicleId: 'veh-1', vehicleNumber: 'F-000042', vin: 'WVWZZZ1KZAW000002',
                catalogueVariantId: null, reusableConfigurationId: 'cfg-9',
              },
            }),
        },
        { method: 'GET', match: /^\/configurations\/cfg-9$/, handler: () => configurationRead({ id: 'cfg-9', mode: 'record' }) },
      ],
      ['build'],
    )

    await identify(user, 'WVWZZZ1KZAW000002')
    await user.click(await screen.findByRole('button', { name: i18n.t('configurator.identify.existingVehicle.reuse') }))

    expect(
      await screen.findByText(i18n.t('configurator.identify.reuseModeMismatch', { mode: i18n.t('configurator.mode.record') })),
    ).toBeInTheDocument()
    expect(onReuse).not.toHaveBeenCalled()
  })

  it('names an unrecognisable input instead of guessing', async () => {
    const user = userEvent.setup()
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () => status(422, { error: { code: 'unprocessable_entity', message: 'x', details: { reason: 'unrecognised_identifier' } } }),
      },
    ])

    await identify(user, '§§§')
    expect(await screen.findByText(i18n.t('configurator.identify.unrecognised'))).toBeInTheDocument()
  })

  it('keeps the Stammnummer as the method when one of its cached records is picked', async () => {
    const user = userEvent.setup()
    const { onStart } = setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: (req) =>
          req.params.get('q') === '2CD456'
            ? ONE_VARIANT
            : {
                ...WECHSELSCHILD,
                kind: 'stammnummer',
                matchMethod: 'stammnummer',
                observed: { ...identification().observed, stammnummer: '444555666' },
              },
      },
    ])

    await identify(user, '444.555.666')
    expect(await screen.findByText(i18n.t('configurator.identify.plateRecords.several'))).toBeInTheDocument()
    await user.click(screen.getByText('Volkswagen Golf GTI'))
    await screen.findByText(i18n.t('configurator.identify.variantTitle'))
    await user.click(screen.getByText('Volkswagen Golf GTI'))

    await waitFor(() => expect(onStart).toHaveBeenCalledTimes(1))
    expect(onStart.mock.calls[0][0].matchMethod).toBe('stammnummer')
  })
})

// KAN-919 — one car the provider answers with several variants is a choice
// of its trim, never a Wechselschild; the chosen trim opens directly, and the
// car's VIN and Stammnummer ride along. Invented values throughout.
const TRIM_A = { ...GOLF_CANDIDATE, catalogueVariantId: 'v1', variantName: 'Prüfling 2.0 T 300 S', trimName: 'S' }
const TRIM_B = { ...GOLF_CANDIDATE, catalogueVariantId: 'v2', variantName: 'Prüfling 2.0 T 250', trimName: null }
const TRIM_CHOICE = identification({
  kind: 'kontrollschild',
  matchMethod: 'kontrollschild',
  outcome: 'variants',
  observed: {
    vin: 'TESTVIN0000000919', licencePlate: 'ZH919919', stammnummer: '919919919', typeApprovalNumber: '9ZZ919',
    firstRegistrationDate: '2020-06-15', werkscode: null,
  },
  variants: [TRIM_A, TRIM_B],
})

describe('IdentificationPanel trim choice (KAN-919)', () => {
  it('titles several variants of one car «Ausstattung wählen», names the car once, and opens the chosen trim directly', async () => {
    const user = userEvent.setup()
    const { backend, onStart } = setup([{ method: 'GET', match: /^\/vehicle-identification$/, handler: () => TRIM_CHOICE }])

    await identify(user, 'ZH919919')
    const choice = await screen.findByTestId('trim-choice')
    expect(within(choice).getByText(i18n.t('configurator.identify.trimTitle'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('configurator.identify.plateRecords.wechselschild'))).not.toBeInTheDocument()
    expect(within(choice).getByText('Stammnummer 919.919.919 · Erstinverkehrsetzung 15.06.2020')).toBeInTheDocument()
    // the variant name already ends with the trim: «… 300 S», never «… 300 S · S»
    expect(within(choice).getByText('Volkswagen Golf Prüfling 2.0 T 300 S')).toBeInTheDocument()
    expect(choice).not.toHaveTextContent(/300 S\s*·\s*S\b/)

    await user.click(within(choice).getByText('Volkswagen Golf Prüfling 2.0 T 300 S'))

    await waitFor(() => expect(onStart).toHaveBeenCalledTimes(1))
    expect(screen.queryByText(i18n.t('configurator.identify.variantTitle'))).not.toBeInTheDocument()
    const start = onStart.mock.calls[0][0]
    expect(start.matchMethod).toBe('kontrollschild')
    expect(start.observed).toMatchObject({ vin: 'TESTVIN0000000919', stammnummer: '919919919', licencePlate: 'ZH919919' })
    expect(backend.calls.filter((c) => c.pathname === '/vehicle-identification')).toHaveLength(1)
  })

  it('a Wechselschild names each brand once, and picking a car with several variants offers its trims with its VIN', async () => {
    const user = userEvent.setup()
    const WITH_TRIMS = {
      ...WECHSELSCHILD,
      plateRecords: [
        { ...WECHSELSCHILD.plateRecords[0], modelDescription: 'Alfa Romeo Giulietta 1.4 TB' },
        { ...WECHSELSCHILD.plateRecords[1], variants: [TRIM_A, TRIM_B], vin: 'TESTVIN0000000920' },
      ],
    }
    const { backend, onStart } = setup([
      { method: 'GET', match: /^\/vehicle-identification$/, handler: () => WITH_TRIMS },
      { method: 'GET', match: /^\/catalogue\/variants\/v2$/, handler: () => catalogueVariant() },
    ])

    await identify(user, 'ZH999999')
    const records = await screen.findByTestId('plate-records-interchangeable')
    expect(within(records).getByText('Alfa Romeo Giulietta 1.4 TB')).toBeInTheDocument()
    expect(records).not.toHaveTextContent('Alfa Romeo Alfa Romeo')

    await user.click(within(records).getByText('Volkswagen Golf GTI'))
    const choice = await screen.findByTestId('trim-choice')
    await user.click(within(choice).getByText('Volkswagen Golf Prüfling 2.0 T 250'))

    await waitFor(() => expect(onStart).toHaveBeenCalledTimes(1))
    expect(onStart.mock.calls[0][0].observed).toMatchObject({
      vin: 'TESTVIN0000000920', stammnummer: '444555666', typeApprovalNumber: '2CD456', licencePlate: 'ZH999999',
    })
    expect(backend.calls.filter((c) => c.pathname === '/vehicle-identification')).toHaveLength(1)
  })

  it('a car picked from a Wechselschild and continued at its Typenschein reads as the same trim choice', async () => {
    const user = userEvent.setup()
    const AT_TYPENSCHEIN = identification({
      kind: 'typenschein',
      matchMethod: 'typenschein',
      outcome: 'variants',
      observed: { ...identification().observed, typeApprovalNumber: '2CD456' },
      variants: [TRIM_A, TRIM_B],
    })
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: (req) => (req.params.get('q') === '2CD456' ? AT_TYPENSCHEIN : WECHSELSCHILD),
      },
    ])

    await identify(user, 'ZH999999')
    const records = await screen.findByTestId('plate-records-interchangeable')
    await user.click(within(records).getByText('Volkswagen Golf GTI'))

    const choice = await screen.findByTestId('trim-choice')
    expect(within(choice).getByText(i18n.t('configurator.identify.trimTitle'))).toBeInTheDocument()
    expect(within(choice).getByText('Stammnummer 444.555.666 · Erstinverkehrsetzung 01.03.2022')).toBeInTheDocument()
  })
})

// KAN-333 — a plate record's first registration date is date-only: the
// picker's sublabel showed raw ISO; now dd.MM.yyyy, the recorded day even
// west of Greenwich.
describe('IdentificationPanel plate-record first registration (KAN-333)', () => {
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('renders each sublabel date as dd.MM.yyyy', async () => {
    const user = userEvent.setup()
    setup([{ method: 'GET', match: /^\/vehicle-identification$/, handler: () => WECHSELSCHILD }])

    await identify(user, 'ZH999999')
    expect(await screen.findByText('111.222.333 · 12.05.2011')).toBeInTheDocument()
    expect(screen.getByText('444.555.666 · 01.03.2022')).toBeInTheDocument()
    expect(screen.queryByText(/2011-05-12/)).not.toBeInTheDocument()
  })
})

// KAN-351 — a 17-character input that is no VIN by the API's rule (O typed
// for 0) is not kept as the car's VIN, so the input names the VIN rule — the
// same translated message the trade-in and valuation inputs show.
describe('IdentificationPanel — a malformed VIN is named, not dropped silently (KAN-351)', () => {
  beforeAll(async () => {
    await i18n.changeLanguage('fr')
  })
  afterAll(async () => {
    await i18n.changeLanguage('de')
  })

  const input = () => screen.getByLabelText(i18n.t('configurator.find.idLabel'), { exact: false })

  it('says a 17-character input with an O is not kept as the VIN', async () => {
    const user = userEvent.setup()
    setup([])
    await user.type(input(), 'wvwzzz1kzao331338')

    expect(screen.getByText(i18n.t('common.invalidVin'))).toBeInTheDocument()
    expect(i18n.t('common.invalidVin')).toMatch(/^VIN non valide/)
  })

  it('says nothing for a valid VIN, a plate, a half-typed VIN or a Werkscode', async () => {
    const user = userEvent.setup()
    setup([])
    for (const text of ['WVW ZZZ 1KZ AW3 31338', 'ZH 12345', 'WVWZZZ1KZAO', 'AB-1234.5678/9012']) {
      await user.clear(input())
      await user.type(input(), text)
      expect(screen.queryByText(i18n.t('common.invalidVin'))).toBeNull()
    }
  })
})

describe('IdentificationPanel — the live rungs (KAN-547)', () => {
  it('renders the provider\'s «not reachable» as a hint and still offers the stored variant, with its trim', async () => {
    const user = userEvent.setup()
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        // a trim the variant name does not already say (KAN-919: it would be left out)
        handler: () =>
          identification({ ...ONE_VARIANT, variants: [{ ...GOLF_CANDIDATE, trimName: 'Clubsport' }], notes: ['provider_unavailable'] }),
      },
    ])

    await identify(user, '2CD456')

    expect(await screen.findByText(i18n.t('configurator.identify.notes.provider_unavailable'))).toBeInTheDocument()
    expect(screen.queryByRole('alert', { name: i18n.t('configurator.identify.error') })).not.toBeInTheDocument()
    // name · trim · power · list price (FR-C-02 step 4)
    expect(screen.getByText(/Clubsport · 245 PS/)).toBeInTheDocument()
  })
})

describe('IdentificationPanel — a list price names its year unless it is the car\'s (KAN-937)', () => {
  const variantsAnswer = (candidate: Omit<Partial<typeof GOLF_CANDIDATE>, 'newPriceForYear'> & { newPriceForYear: string | null }) =>
    identification({ ...ONE_VARIANT, variants: [{ ...GOLF_CANDIDATE, ...candidate }] })

  async function sublabelFor(answer: ReturnType<typeof identification>): Promise<string> {
    const user = userEvent.setup()
    setup([{ method: 'GET', match: /^\/vehicle-identification$/, handler: () => answer }])
    await identify(user, '2CD456')
    // KAN-919: the trim «GTI» is not repeated beside «Golf GTI», so the row starts at the power.
    return (await screen.findByText(/^245 PS · /)).textContent ?? ''
  }

  it('the newest list price, when the car\'s year has none, says which year it is', async () => {
    const text = await sublabelFor(variantsAnswer({ basePrice: '42500.00', basePriceYear: 2023, newPriceForYear: null }))
    expect(text).toContain(i18n.t('configurator.identify.listPriceOfYear', { year: 2023, price: "CHF 42'500.00" }))
  })

  it('the price for the car\'s first-registration year is shown as it is', async () => {
    const text = await sublabelFor(variantsAnswer({ basePrice: '42500.00', basePriceYear: 2023, newPriceForYear: '39900.00' }))
    expect(text).toContain("CHF 39'900.00")
    expect(text).not.toContain('2023')
  })
})

describe('IdentificationPanel — a variant not built at the first registration says so (KAN-937, option A)', () => {
  const answer = (firstRegistrationDate: string | null) =>
    identification({
      ...ONE_VARIANT,
      observed: { ...ONE_VARIANT.observed, firstRegistrationDate },
      variants: [
        { ...GOLF_CANDIDATE, catalogueVariantId: 'late', variantName: 'Golf GTI Mk8', modelYearFrom: 2021, modelYearTo: null },
        { ...GOLF_CANDIDATE, catalogueVariantId: 'fits', variantName: 'Golf GTI Mk7', modelYearFrom: 2013, modelYearTo: 2019 },
      ],
    })

  async function rows(firstRegistrationDate: string | null): Promise<HTMLElement[]> {
    const user = userEvent.setup()
    setup([{ method: 'GET', match: /^\/vehicle-identification$/, handler: () => answer(firstRegistrationDate) }])
    await identify(user, '2CD456')
    await screen.findByText(/Golf GTI Mk8/)
    return screen.getAllByRole('option')
  }

  it('marks the variant built after the car, keeps the order and leaves the fitting one unmarked', async () => {
    const note = i18n.t('configurator.identify.notFittingRegistration', { year: 2017 })
    const options = await rows('2017-05-12')

    expect(options.map((o) => within(o).getByText(/Golf GTI Mk/).textContent)).toEqual([
      expect.stringContaining('Mk8'),
      expect.stringContaining('Mk7'),
    ])
    expect(within(options[0]).getByText(new RegExp(note))).toBeInTheDocument()
    expect(within(options[1]).queryByText(new RegExp(note))).not.toBeInTheDocument()
  })

  it('a registration the year before production started is marked: the variant did not exist yet', async () => {
    const options = await rows('2020-11-02')
    expect(options[0].textContent).toContain(i18n.t('configurator.identify.notFittingRegistration', { year: 2020 }))
  })

  it('a registration after production ended is marked', async () => {
    const after = await rows('2020-03-01')
    expect(after[1].textContent).toContain(i18n.t('configurator.identify.notFittingRegistration', { year: 2020 }))
  })

  it('the last production year fits', async () => {
    const last = await rows('2019-12-20')
    expect(last[1].textContent).not.toContain(i18n.t('configurator.identify.notFittingRegistration', { year: 2019 }))
  })

  it('without a first registration nothing is marked', async () => {
    const options = await rows(null)
    for (const option of options) expect(option.textContent).not.toMatch(/Inverkehrsetzung|first registration/)
  })
})

describe('IdentificationPanel — an unknown production start reads «—» (KAN-931)', () => {
  it('prints neither «seit 0» nor «0–» for a variant whose start year the provider did not give', async () => {
    const user = userEvent.setup()
    setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: () =>
          identification({
            ...ONE_VARIANT,
            observed: { ...ONE_VARIANT.observed, firstRegistrationDate: '2017-05-12' },
            variants: [
              { ...GOLF_CANDIDATE, catalogueVariantId: 'open', variantName: 'Golf GTI Mk7', modelYearFrom: null, modelYearTo: null },
              { ...GOLF_CANDIDATE, catalogueVariantId: 'ended', variantName: 'Golf GTI Mk6', modelYearFrom: null, modelYearTo: 2012 },
            ],
          }),
      },
    ])
    await identify(user, '2CD456')
    await screen.findByText(/Golf GTI Mk7/)
    const options = screen.getAllByRole('option')

    for (const option of options) {
      expect(option.textContent).not.toMatch(/seit 0|\b0–/)
      expect(option.textContent).toContain('—')
    }
    // An unknown start limits nothing; a known end still does.
    const note = i18n.t('configurator.identify.notFittingRegistration', { year: 2017 })
    expect(options[0].textContent).not.toContain(note)
    expect(options[1].textContent).toContain(note)
  })
})

// KAN-1263 (Anto, 22./23.12.2026) — the stock take-in gives the one input its own words, lets a
// whole VIN or Stammnummer be looked up by itself, and shows its own hits under the field. Every
// other host passes none of it and keeps the panel as it was.
describe('IdentificationPanel — a whole identifier, for the host that asks for it (KAN-1263)', () => {
  const VIN = 'JMZDM6WE600123456'
  const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

  function mount(props: Partial<Parameters<typeof IdentificationPanel>[0]> = {}) {
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/vehicle-identification$/, handler: () => identification({ kind: 'vin', matchMethod: 'vin' }) },
    ])
    renderWithProviders(<IdentificationPanel allowedModes={['build', 'record']} onStart={vi.fn()} onReuse={vi.fn()} {...props} />)
    const asked = () => backend.callsTo(/^\/vehicle-identification$/, 'GET')
    return { asked }
  }
  const field = (label = i18n.t('configurator.find.idLabel')) => screen.getByLabelText(label, { exact: false })

  it('a host that does not ask for it looks nothing up by itself: a whole VIN waits for Enter or «Identifizieren»', async () => {
    const user = userEvent.setup()
    const { asked } = mount()

    await user.type(field(), VIN)
    await wait(500)
    expect(asked()).toHaveLength(0)
    expect(field()).not.toHaveAttribute('placeholder')
  })

  it('a whole VIN is looked up once, by itself, after a pause', async () => {
    const user = userEvent.setup()
    const { asked } = mount({ autoIdentifyWhole: true })

    await user.type(field(), VIN.slice(0, 16))
    await wait(500)
    expect(asked()).toHaveLength(0)
    await user.type(field(), VIN.slice(16))
    await waitFor(() => expect(asked()).toHaveLength(1))
    expect(asked()[0].params.get('q')).toBe(VIN)
    await wait(500)
    expect(asked()).toHaveLength(1)
  })

  it('a Stammnummer of nine digits is looked up once, as it was typed', async () => {
    const user = userEvent.setup()
    const { asked } = mount({ autoIdentifyWhole: true })

    await user.type(field(), '451.287.903')
    await waitFor(() => expect(asked()).toHaveLength(1))
    expect(asked()[0].params.get('q')).toBe('451.287.903')
    await wait(500)
    expect(asked()).toHaveLength(1)
  })

  it('a Kontrollschild is never looked up by itself, only on Enter', async () => {
    const user = userEvent.setup()
    const { asked } = mount({ autoIdentifyWhole: true })

    await user.type(field(), 'ZH 615 230')
    await wait(500)
    expect(asked()).toHaveLength(0)
    await user.keyboard('{Enter}')
    await waitFor(() => expect(asked()).toHaveLength(1))
    expect(asked()[0].params.get('q')).toBe('ZH 615 230')
  })

  it('a whole VIN sent with Enter is not asked a second time by the pause', async () => {
    const user = userEvent.setup()
    const { asked } = mount({ autoIdentifyWhole: true })

    await user.type(field(), `${VIN}{Enter}`)
    await waitFor(() => expect(asked()).toHaveLength(1))
    await wait(500)
    expect(asked()).toHaveLength(1)
  })

  it('takes the host\'s label, hint and placeholder, and shows what the host puts under the field', async () => {
    const user = userEvent.setup()
    const { asked } = mount({
      labels: { label: 'VIN, Kontrollschild oder Stammnummer', hint: 'Aus dem Fahrzeugausweis.', placeholder: 'z. B. ZH 615 230' },
      underInput: (panel) => (
        <button type="button" onClick={() => panel.identify(VIN)}>
          {`under:${panel.query}:${panel.answered}`}
        </button>
      ),
    })

    const input = field('VIN, Kontrollschild oder Stammnummer')
    expect(input).toHaveAttribute('placeholder', 'z. B. ZH 615 230')
    expect(screen.getByText('Aus dem Fahrzeugausweis.')).toBeInTheDocument()
    await user.type(input, 'ZH')
    // The host puts a value into the field and has it looked up.
    await user.click(screen.getByRole('button', { name: 'under:ZH:false' }))
    await waitFor(() => expect(asked()).toHaveLength(1))
    expect(asked()[0].params.get('q')).toBe(VIN)
    expect(input).toHaveValue(VIN)
    expect(await screen.findByRole('button', { name: `under:${VIN}:true` })).toBeInTheDocument()
  })
})

// KAN-1169 (review): a lookup still running when the next one starts may answer last. Only the newest one speaks:
// its answer, its error and its loading state.
describe('IdentificationPanel — a late answer to an earlier lookup is dropped (KAN-1169)', () => {
  const RIGHT = 'Golf GTI richtig'
  const LATE = 'Golf GTI verspätet'
  const answer = (plate: string, variantName: string) =>
    identification({
      ...ONE_VARIANT, kind: 'kontrollschild', matchMethod: 'kontrollschild',
      observed: { ...ONE_VARIANT.observed, licencePlate: plate }, variants: [{ ...GOLF_CANDIDATE, variantName }],
    })

  /** «BE 777» waits until the test answers it; every other lookup answers at once. */
  function slowFirst(late: () => unknown, others: () => unknown = () => answer('ZH1002', RIGHT)) {
    let answerLate = () => {}
    const { onStart } = setup([
      {
        method: 'GET',
        match: /^\/vehicle-identification\/plate-lookups$/,
        handler: () => ({
          items: [{ plate: 'ZH1002', brandName: 'Volkswagen', modelDescription: 'Golf 2', lookedUpAt: '2026-12-20T10:00:00Z' }],
          nextCursor: null,
        }),
      },
      {
        method: 'GET',
        match: /^\/vehicle-identification$/,
        handler: async (req) => {
          if (req.params.get('q') !== 'BE 777') return others()
          await new Promise<void>((resolve) => { answerLate = resolve })
          return late()
        },
      },
    ])
    return { onStart, answerLate: () => answerLate() }
  }
  const input = () => screen.getByLabelText(i18n.t('configurator.find.idLabel'), { exact: false })
  const submit = () => screen.getByRole('button', { name: i18n.t('configurator.identify.submit') })
  const settle = () => new Promise((resolve) => setTimeout(resolve, 50))

  it.each(['clicked in the list', 'typed'])('the second plate %s keeps its car when the first answers late', async (how) => {
    const user = userEvent.setup()
    const { onStart, answerLate } = slowFirst(() => answer('BE777', LATE))
    await user.type(input(), 'BE 777{Enter}')
    await user.clear(input())
    if (how === 'typed') await user.type(input(), 'ZH 1002{Enter}')
    else await user.click(await screen.findByRole('button', { name: /ZH 1002/ }))
    await screen.findByText(new RegExp(RIGHT))
    expect(submit()).not.toHaveAttribute('data-loading')

    answerLate()
    await settle()

    expect(input()).toHaveValue('ZH 1002')
    expect(screen.queryByText(new RegExp(LATE))).not.toBeInTheDocument()
    await user.click(screen.getByText(new RegExp(RIGHT)))
    await waitFor(() => expect(onStart).toHaveBeenCalledTimes(1))
    expect(onStart.mock.calls[0][0].observed.licencePlate).toBe('ZH1002')
  })

  it('a late failure takes nothing off the screen and says nothing', async () => {
    const user = userEvent.setup()
    const { answerLate } = slowFirst(() => status(500, null))
    await user.type(input(), 'BE 777{Enter}')
    await user.clear(input())
    await user.type(input(), 'ZH 1002{Enter}')
    await screen.findByText(new RegExp(RIGHT))

    answerLate()
    await settle()

    expect(screen.getByText(new RegExp(RIGHT))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('configurator.identify.error'))).not.toBeInTheDocument()
  })

  it('a record picked while a lookup runs is not replaced by it, and nothing stays loading', async () => {
    const user = userEvent.setup()
    const { answerLate } = slowFirst(
      () => answer('BE777', LATE),
      () => ({
        ...WECHSELSCHILD,
        plateRecords: WECHSELSCHILD.plateRecords.map((record) => ({ ...record, variants: [{ ...GOLF_CANDIDATE, variantName: RIGHT }] })),
      }),
    )
    await user.type(input(), 'ZH 999999{Enter}')
    await screen.findByTestId('plate-records-interchangeable')
    await user.clear(input())
    await user.type(input(), 'BE 777{Enter}')
    expect(submit()).toHaveAttribute('data-loading', 'true')

    await user.click(screen.getByText(/Golf GTI/))
    await screen.findByText(new RegExp(RIGHT))
    expect(submit()).not.toHaveAttribute('data-loading')

    answerLate()
    await settle()
    expect(screen.getByText(new RegExp(RIGHT))).toBeInTheDocument()
    expect(screen.queryByText(new RegExp(LATE))).not.toBeInTheDocument()
  })
})
