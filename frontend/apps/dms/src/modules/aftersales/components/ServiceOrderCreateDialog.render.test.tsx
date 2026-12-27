// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { ServiceOrderCreateDialog } from './ServiceOrderCreateDialog'
import { order } from '../test/serviceOrderFixtures'
import type { ConfigurationRead } from '../../../api/types'

// KAN-862: the configurator itself is the vehicle module's (its own tests); here a stand-in commits the
// configuration a «find the car» would give, and shows the host's refusal as the overlay does.
const overlayProps = vi.hoisted(() => ({ last: null as null | Record<string, unknown> }))
vi.mock('../../vehicle', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../vehicle')>()
  const { useState } = await import('react')
  function StandInOverlay(props: {
    allowedModes?: string[]
    allowManual?: boolean
    onCommitted: (configuration: ConfigurationRead) => void | Promise<void>
    onClose: () => void
  }) {
    overlayProps.last = { allowedModes: props.allowedModes, allowManual: props.allowManual }
    const [refusal, setRefusal] = useState<string | null>(null)
    const commit = (configuration: ConfigurationRead) =>
      Promise.resolve(props.onCommitted(configuration)).catch((err: Error) => setRefusal(err.message))
    // KAN-946: a region, as the real overlay content is — the kit overlay now puts the focus in
    // its layer, where an in-place `role="dialog"` would read as a nested popup owning the
    // Escape (`escapeOwnership.ts`).
    return (
      <section aria-label="configurator">
        <button type="button" onClick={() => void commit(FOUND)}>commit found car</button>
        <button type="button" onClick={() => void commit({ ...FOUND, licencePlate: null })}>commit without plate</button>
        <button type="button" onClick={() => void commit({ ...FOUND, vin: 'WVWZZZ1KZAW000001' })}>commit with vin</button>
        <button type="button" onClick={() => void commit({ ...FOUND, variantName: 'Golf GTI' })}>commit variant named after its model</button>
        {refusal && <p role="alert">{refusal}</p>}
      </section>
    )
  }
  // KAN-942: the vehicle module's own create step is its own tests' matter; here it hands over a new record.
  function StandInCreate(props: { opened: boolean; onCreated: (vehicle: unknown) => void }) {
    return props.opened ? (
      <section aria-label="create vehicle">
        <button type="button" onClick={() => props.onCreated(NEW_VEHICLE)}>create new vehicle</button>
        <button type="button" onClick={() => props.onCreated(VEHICLE)}>create the known vehicle</button>
      </section>
    ) : null
  }
  return { ...actual, ConfiguratorOverlay: StandInOverlay, VehicleCreateDialog: StandInCreate }
})

const FOUND = {
  id: 'configuration-1', version: 1, mode: 'record', source: 'provider', licencePlate: 'ZH 862 001', vin: null, vehicleId: null,
  brandDisplayName: 'Volkswagen', modelGroupName: 'Golf', variantName: '1.5 eTSI Life', catalogueVariantLabel: null,
} as unknown as ConfigurationRead

// KAN-810 criterion 1 (D2): one search for plate, contact or VIN; a vehicle proposes its keeper as
// the ordering party; a contact offers its vehicles; the order is created with an Idempotency-Key;
// a «Gesperrt» contact is refused with the sentence why (the server's 409, check 2).

const VEHICLE = {
  id: 'vehicle-1', vin: 'W1KBMRB80MN6DTN3X', vehicleNumber: 'F-000123', stammnummer: null, typeApprovalNumber: null,
  firstRegistrationDate: null, catalogueVariantId: null, catalogueMatchStatus: 'unverified', vehicleStatus: 'active',
  mergedIntoVehicleId: null, version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}
const NEW_VEHICLE = { ...VEHICLE, id: 'vehicle-new', vin: 'WVWZZZCDZMW942001', vehicleNumber: 'F-000942' }
// KAN-942: the car the group's register has under the plate.
const KNOWN_CAR = {
  plateId: 'plate-1', version: 3, plate: 'AG 525440', validFrom: '2025-01-01', vehicleId: 'vehicle-1',
  vehicleNumber: 'F-000123', vin: 'W1KBMRB80MN6DTN3X', make: 'Mercedes-Benz', model: 'A 180',
}
const EMPTY_PAGE = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
const CONTACT = {
  id: 'contact-9', contactNumber: 'K-000009', contactType: 'private', firstName: 'Marta', lastName: 'Croci', companyName: null,
}

function install(extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    { method: 'GET', match: /^\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [{ id: 'loc-1', name: 'Aarau' }] }) },
    {
      method: 'GET',
      match: /^\/vehicle-mdm\/search$/,
      handler: (req) =>
        req.params.get('q') === 'AG 525440'
          ? { resolved: { ...VEHICLE, currentPlate: 'AG 525440' }, pickerCandidates: [], filtered: EMPTY_PAGE }
          : { resolved: null, pickerCandidates: [], filtered: EMPTY_PAGE },
    },
    {
      method: 'GET',
      match: /^\/service-orders\/car-in-house$/,
      handler: () => [],
    },
    {
      method: 'GET',
      match: /^\/service-orders\/known-cars$/,
      handler: (req) => (req.params.get('plate') === 'AG525440' ? [KNOWN_CAR] : []),
    },
    {
      method: 'GET',
      match: /^\/contacts$/,
      handler: (req) => (req.params.get('q') === 'Croci' ? { ...EMPTY_PAGE, items: [CONTACT], total: 1 } : EMPTY_PAGE),
    },
    {
      method: 'GET',
      match: /^\/vehicle-mdm\/vehicle-1\/party-roles$/,
      handler: () => [
        { id: 'p-1', vehicleId: 'vehicle-1', contactId: 'contact-1', role: 'owner', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null, displayName: 'Leasing AG' },
        { id: 'p-2', vehicleId: 'vehicle-1', contactId: 'contact-1k', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null, displayName: 'Reto Wyss' },
      ],
    },
    {
      method: 'GET',
      match: /^\/contacts\/contact-9\/vehicles$/,
      handler: () => ({
        items: [
          {
            id: 'party-9', contactId: 'contact-9', vehicleId: 'vehicle-9', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null,
            vehicle: { id: 'vehicle-9', vin: 'TMBJJ7NS0K8000001', vehicleNumber: 'F-000009', make: 'Skoda', model: 'Kodiaq', modelYear: 2019 },
            otherParties: [], stockItem: null, createdAt: '2025-01-01T00:00:00Z', updatedAt: '2025-01-01T00:00:00Z',
          },
        ],
      }),
    },
  ])
}

function renderDialog() {
  const onCreated = vi.fn()
  renderWithProviders(<ServiceOrderCreateDialog opened onClose={() => {}} onCreated={onCreated} />)
  return { onCreated }
}

async function searchAndPick(user: ReturnType<typeof userEvent.setup>, query: string, rowText: RegExp) {
  const input = await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') })
  await user.type(input, query)
  await user.click(await screen.findByRole('option', { name: rowText }))
}

const q = (key: string, options?: Record<string, unknown>) => i18n.t(`serviceOrders.plateQuestion.${key}`, options)

/** KAN-942: the desk's answer to the question about the plate. */
async function answerPlate(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await screen.findByRole('radio', { name }))
}

async function submit(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
}

describe('«Neuer Auftrag» (KAN-810, D2)', () => {
  it('a vehicle found by its plate proposes its keeper; the order is posted with an Idempotency-Key', async () => {
    const user = userEvent.setup()
    const backend = install([{ method: 'POST', match: /^\/service-orders$/, handler: () => order() }])
    const { onCreated } = renderDialog()

    await searchAndPick(user, 'AG 525440', /AG 525440/)
    await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent('Reto Wyss'))
    expect(screen.getByText(i18n.t('serviceOrders.create.holderProposed'))).toBeInTheDocument()
    // The invoice recipient is the ordering party until changed.
    expect(screen.getByTestId('head-invoiceRecipient')).toHaveTextContent('Reto Wyss')
    // One active location: nothing to choose.
    expect(screen.queryByRole('textbox', { name: i18n.t('serviceOrders.create.location') })).not.toBeInTheDocument()

    await answerPlate(user, q('known'))
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    const [post] = backend.callsTo(/^\/service-orders$/, 'POST')
    expect(post.body).toEqual({ locationId: 'loc-1', contactId: 'contact-1k', vehicleId: 'vehicle-1' })
    expect(post.headers.get('Idempotency-Key')).toMatch(/[0-9a-f-]{36}/)
  })

  it('a «Gesperrt» contact is refused with the sentence why', async () => {
    const user = userEvent.setup()
    install([
      {
        method: 'POST',
        match: /^\/service-orders$/,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'Contact K-000001 is blocked (Betreibung offen)',
              details: { reason: 'service_order_contact_blocked', role: 'contact', contactNumber: 'K-000001', blockedReason: 'Betreibung offen' },
            },
          }),
      },
    ])
    const { onCreated } = renderDialog()

    await searchAndPick(user, 'AG 525440', /AG 525440/)
    await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent('Reto Wyss'))
    await answerPlate(user, q('known'))
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))

    expect(
      await screen.findByText(i18n.t('apiRefusal.reasons.service_order_contact_blocked', { reason: 'Betreibung offen' })),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Contact K-000001 is blocked/)).not.toBeInTheDocument()
    expect(onCreated).not.toHaveBeenCalled()
  })

  it('KAN-1228: the chosen car’s VIN and vehicle number never break inside themselves; the link may move below', async () => {
    const user = userEvent.setup()
    install([])
    renderDialog()

    await searchAndPick(user, 'Croci', /Marta Croci/)
    await user.click(await screen.findByRole('button', { name: /Skoda Kodiaq/ }))

    const head = screen.getByTestId('head-vehicle')
    // The label's content is unchanged (vehicleText): name, VIN, vehicle number.
    expect(head.textContent).toBe('Skoda Kodiaq · TMBJJ7NS0K8000001 · F-000009')
    // Each word is kept on one line, so «F-000009» cannot break at its hyphen and the VIN stays whole;
    // the line may break only between words and at the separators.
    const whole = Array.from(head.querySelectorAll<HTMLElement>('[data-whole-word]'))
    expect(whole.map((word) => word.textContent)).toEqual(['Skoda', 'Kodiaq', '·', 'TMBJJ7NS0K8000001', '·', 'F-000009'])
    for (const word of whole) expect(word.style.whiteSpace).toBe('nowrap')
    // The row beside «Anderes Fahrzeug …» wraps, so the link moves below rather than squeezing the label.
    const link = screen.getByRole('button', { name: i18n.t('serviceOrders.create.otherVehicle') })
    const row = link.parentElement as HTMLElement
    expect(row).toContainElement(head)
    expect(row.style.getPropertyValue('--group-wrap')).toBe('wrap')
  })

  it('a contact found by name offers its vehicles; the picked one is the order’s car', async () => {
    const user = userEvent.setup()
    const backend = install([{ method: 'POST', match: /^\/service-orders$/, handler: () => order() }])
    renderDialog()

    await searchAndPick(user, 'Croci', /Marta Croci/)
    expect(await screen.findByText(i18n.t('serviceOrders.create.contactVehicles', { name: 'Marta Croci' }))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: i18n.t('serviceOrders.create.createVehicle') })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Skoda Kodiaq/ }))

    expect(screen.getByTestId('head-vehicle')).toHaveTextContent('Skoda Kodiaq · TMBJJ7NS0K8000001')
    expect(screen.getByTestId('head-contact')).toHaveTextContent('Marta Croci')
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    await waitFor(() => expect(backend.callsTo(/^\/service-orders$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/^\/service-orders$/, 'POST')[0].body).toEqual({ locationId: 'loc-1', contactId: 'contact-9', vehicleId: 'vehicle-9' })
  })

  it('KAN-1668: the chosen contact’s orders stand under them, before and after the car; the links open a new tab', async () => {
    const user = userEvent.setup()
    const backend = install([{ method: 'GET', match: /^\/service-orders\/contact-counts$/, handler: () => [{ contactId: 'contact-9', open: 1, done: 6 }] }])
    renderDialog()
    expect(screen.queryByTestId('contact-orders')).toBeNull()
    await user.type(await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') }), 'Croci')
    await user.click(await screen.findByText('Marta Croci'))
    const words = 'Werkstattaufträge von Marta Croci: 1 offen · 6 erledigt'
    expect((await screen.findByTestId('contact-orders')).textContent).toBe(words)

    await user.click(await screen.findByText(/TMBJJ7NS0K8000001/))
    expect(await screen.findByTestId('head-contact')).toBeInTheDocument()
    expect(screen.getByTestId('contact-orders').textContent).toBe(words)
    for (const name of ['1 offen', '6 erledigt']) expect(screen.getByRole('link', { name }).getAttribute('target')).toBe('_blank')
    expect(backend.callsTo(/^\/service-orders\/contact-counts$/, 'GET').map((c) => c.params.toString())).toEqual(['contactId=contact-9'])
  })

  it('a contact’s car whose model repeats its make names the make once (KAN-1028, KAN-919)', async () => {
    const user = userEvent.setup()
    install([
      {
        method: 'GET',
        match: /^\/contacts\/contact-9\/vehicles$/,
        handler: () => ({
          items: [
            {
              id: 'party-9', contactId: 'contact-9', vehicleId: 'vehicle-9', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null,
              vehicle: { id: 'vehicle-9', vin: 'SALGA2BE0LA000001', vehicleNumber: 'F-000009', make: 'Testmarke', model: 'Testmarke Prüfling Sport', modelYear: 2020 },
              otherParties: [], stockItem: null, createdAt: '2025-01-01T00:00:00Z', updatedAt: '2025-01-01T00:00:00Z',
            },
          ],
        }),
      },
    ])
    renderDialog()

    await searchAndPick(user, 'Croci', /Marta Croci/)
    const car = await screen.findByRole('button', { name: /Prüfling Sport/ })
    expect(car).toHaveTextContent('Testmarke Prüfling Sport · SALGA2BE0LA000001')
    expect(car).not.toHaveTextContent('Testmarke Testmarke')
  })

  it('the submit is never held back: an incomplete order says what is missing and posts nothing', async () => {
    const user = userEvent.setup()
    const backend = install([{ method: 'POST', match: /^\/service-orders$/, handler: () => order() }])
    const { onCreated } = renderDialog()

    const submit = await screen.findByRole('button', { name: i18n.t('serviceOrders.create.submit') })
    expect(submit).toBeEnabled()
    await user.click(submit)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('serviceOrders.create.missing.vehicle'))
    expect(alert).toHaveTextContent(i18n.t('serviceOrders.create.missing.contact'))
    expect(backend.callsTo(/^\/service-orders$/, 'POST')).toHaveLength(0)
    expect(onCreated).not.toHaveBeenCalled()
  })

  it('KAN-950: what is missing is an alert with its icon, and it goes once the order is complete', async () => {
    const user = userEvent.setup()
    install([{ method: 'POST', match: /^\/service-orders$/, handler: () => order() }])
    renderDialog()

    await user.click(await screen.findByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    const alert = await screen.findByTestId('order-create-missing')
    expect(alert).toHaveAttribute('role', 'alert')
    expect(alert.querySelector('svg')).not.toBeNull()

    // The car and its keeper chosen: nothing is missing any more, so nothing stays on screen.
    await searchAndPick(user, 'AG 525440', /AG 525440/)
    await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent('Reto Wyss'))
    await answerPlate(user, q('known')) // KAN-942: the last thing open
    expect(screen.queryByTestId('order-create-missing')).not.toBeInTheDocument()
    expect(screen.queryByText(i18n.t('serviceOrders.create.missing.vehicle'))).not.toBeInTheDocument()
  })

  it('KAN-950: the search field is marked when a submit found car and ordering party missing, and not before', async () => {
    const user = userEvent.setup()
    install([])
    renderDialog()

    const searchField = () => screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') })
    expect(await searchField()).not.toHaveAttribute('aria-invalid')

    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    expect(await searchField()).toHaveAttribute('aria-invalid', 'true')

    // A car chosen and started over: the search is asked afresh, without the mark.
    await searchAndPick(user, 'AG 525440', /AG 525440/)
    await user.click(await screen.findByRole('button', { name: i18n.t('serviceOrders.create.otherVehicle') }))
    expect(await searchField()).not.toHaveAttribute('aria-invalid')
  })

  it('an ordering party chosen while the keeper is read is kept; the keeper is not proposed over it', async () => {
    const user = userEvent.setup()
    let release: (value: unknown) => void = () => {}
    const held = new Promise((resolve) => {
      release = resolve
    })
    install([
      { method: 'GET', match: /^\/vehicle-mdm\/vehicle-1\/party-roles$/, handler: () => held },
      { method: 'GET', match: /^\/contacts$/, handler: () => ({ ...EMPTY_PAGE, items: [CONTACT], total: 1 }) },
    ])
    renderDialog()

    await searchAndPick(user, 'AG 525440', /AG 525440/)
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrder.overview.changeTitle', { role: i18n.t('serviceOrder.overview.contact') }) }))
    await user.type(await screen.findByRole('textbox', { name: i18n.t('serviceOrder.overview.contactSearchLabel') }), 'Croci')
    await user.click(await screen.findByRole('option', { name: /Marta Croci/ }))
    expect(screen.getByTestId('head-contact')).toHaveTextContent('Marta Croci')

    release([{ id: 'p-2', vehicleId: 'vehicle-1', contactId: 'contact-1k', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null, displayName: 'Reto Wyss' }])
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(screen.getByTestId('head-contact')).toHaveTextContent('Marta Croci')
    expect(screen.queryByText(i18n.t('serviceOrders.create.holderProposed'))).not.toBeInTheDocument()
  })

  it('a keeper without a name is proposed as a contact without a name, never as a blank', async () => {
    const user = userEvent.setup()
    install([
      {
        method: 'GET',
        match: /^\/vehicle-mdm\/vehicle-1\/party-roles$/,
        handler: () => [{ id: 'p-2', vehicleId: 'vehicle-1', contactId: 'contact-1k', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null, displayName: null }],
      },
    ])
    renderDialog()

    await searchAndPick(user, 'AG 525440', /AG 525440/)
    await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent(i18n.t('serviceOrders.create.unnamedContact')))
  })
})

describe('«Neuer Auftrag» for a car before its VIN (KAN-862, ADR-242)', () => {
  const CAR_IN_HOUSE = {
    vehicleConfigurationId: 'configuration-7', vehicleLabel: 'ZH 862 001 · Volkswagen Golf', plate: 'ZH 862 001',
    stayId: 'stay-7', arrivedAt: '2026-12-02T07:30:00Z', orders: [{ id: 'order-7', orderNumber: 'SA-2026-00007', state: 'accepted' }],
  }
  const options = (typedCarAllowed: boolean): FakeRoute => ({
    method: 'GET', match: /^\/service-orders\/car-before-vin$/, handler: () => ({ typedCarAllowed }),
  })
  const inHouse = (cars: unknown[]): FakeRoute => ({ method: 'GET', match: /^\/service-orders\/car-in-house$/, handler: () => cars })
  const created: FakeRoute = { method: 'POST', match: /^\/service-orders$/, handler: () => order() }

  async function findTheCar(user: ReturnType<typeof userEvent.setup>, commit = 'commit found car') {
    await user.click(await screen.findByRole('button', { name: i18n.t('serviceOrders.create.withoutVin') }))
    await user.click(await screen.findByRole('button', { name: commit }))
  }

  function plateField() {
    const label = i18n.t('serviceOrders.create.beforeVin.plate')
    return screen.getByRole('textbox', { name: (name) => name.startsWith(label) })
  }

  it('«Fahrzeug ohne VIN» identifies the car in record mode, no typed car with auto-i-dat; the order names the configuration', async () => {
    const user = userEvent.setup()
    const backend = install([options(false), inHouse([]), created])
    const { onCreated } = renderDialog()

    // The ordering party first; her vehicles are offered, and beside them «Fahrzeug ohne VIN».
    await searchAndPick(user, 'Croci', /Croci/)
    await waitFor(() => expect(backend.callsTo(/car-before-vin$/, 'GET')).toHaveLength(1))
    await findTheCar(user)
    expect(overlayProps.last).toEqual({ allowedModes: ['record'], allowManual: false })

    expect(await screen.findByTestId('head-vehicle')).toHaveTextContent('Volkswagen Golf 1.5 eTSI Life')
    expect(screen.getByText(i18n.t('serviceOrders.vinMissing.badge'))).toBeInTheDocument()
    // The plate the identification brought, the desk's to give or correct.
    expect(plateField()).toHaveValue('ZH 862 001')
    // The plate is asked of the house exactly (spaces and case ignored); no keeper is read.
    await waitFor(() =>
      expect(backend.callsTo(/^\/service-orders\/car-in-house$/, 'GET').at(-1)!.params.get('plate')).toBe('ZH862001'),
    )
    expect(backend.callsTo(/party-roles$/, 'GET')).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    // The plate was already the configuration's: nothing to write there.
    expect(backend.callsTo(/^\/configurations\//, 'PATCH')).toHaveLength(0)
    const [post] = backend.callsTo(/^\/service-orders$/, 'POST')
    expect(post.body).toEqual({ locationId: 'loc-1', contactId: 'contact-9', vehicleConfigurationId: 'configuration-1' })
  })

  it('a variant named after its model names the model once (KAN-1004, KAN-919)', async () => {
    const user = userEvent.setup()
    install([options(false), inHouse([]), created])
    renderDialog()

    await searchAndPick(user, 'Croci', /Croci/)
    await findTheCar(user, 'commit variant named after its model')

    expect(await screen.findByTestId('head-vehicle')).toHaveTextContent('Volkswagen Golf GTI')
    expect(screen.getByTestId('head-vehicle')).not.toHaveTextContent('Golf Golf')
  })

  it('a Betrieb without auto-i-dat may type the car (Anto, 2026-12-03)', async () => {
    const user = userEvent.setup()
    const backend = install([options(true), inHouse([])])
    renderDialog()

    await waitFor(() => expect(backend.callsTo(/car-before-vin$/, 'GET')).toHaveLength(1))
    await user.click(await screen.findByRole('button', { name: i18n.t('serviceOrders.create.withoutVin') }))

    expect(overlayProps.last).toEqual({ allowedModes: ['record'], allowManual: true })
  })

  it('a car identified without its plate gets it from the desk: required, then written to the configuration under its version', async () => {
    const user = userEvent.setup()
    const backend = install([
      options(false), inHouse([]), created,
      {
        method: 'PATCH', match: /^\/configurations\/configuration-1$/,
        handler: () => ({ ...FOUND, version: 2, licencePlate: 'ZH 862 002' }),
      },
    ])
    const { onCreated } = renderDialog()

    await searchAndPick(user, 'Croci', /Croci/)
    await findTheCar(user, 'commit without plate')
    expect(plateField()).toHaveValue('')

    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    expect((await screen.findAllByText(i18n.t('serviceOrders.create.missing.plate'))).length).toBeGreaterThan(0)
    expect(backend.callsTo(/^\/service-orders$/, 'POST')).toHaveLength(0)

    await user.type(plateField(), 'ZH 862 002')
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    const [patch] = backend.callsTo(/^\/configurations\/configuration-1$/, 'PATCH')
    expect(patch.body).toEqual({ licencePlate: 'ZH 862 002' })
    expect(patch.headers.get('If-Match')).toBe('1')
    const [post] = backend.callsTo(/^\/service-orders$/, 'POST')
    expect(post.body).toEqual({ locationId: 'loc-1', contactId: 'contact-9', vehicleConfigurationId: 'configuration-1' })
  })

  it('a car with its VIN goes to the vehicles: the overlay stays open and says why', async () => {
    const user = userEvent.setup()
    install([options(false), inHouse([])])
    renderDialog()

    await findTheCar(user, 'commit with vin')

    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('serviceOrders.create.beforeVin.hasVin'))
    expect(screen.getByRole('region', { name: 'configurator' })).toBeInTheDocument()
  })

  it('Escape closes the configurator and gives the dialog back', async () => {
    const user = userEvent.setup()
    install([options(false), inHouse([])])
    renderDialog()

    await user.click(await screen.findByRole('button', { name: i18n.t('serviceOrders.create.withoutVin') }))
    await screen.findByRole('region', { name: 'configurator' })
    await user.keyboard('{Escape}')

    await waitFor(() => expect(screen.queryByRole('region', { name: 'configurator' })).not.toBeInTheDocument())
    expect(await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') })).toBeInTheDocument()
  })

  it('a car without its VIN in the house under that plate must be answered; taken, the order names it and joins its stay', async () => {
    const user = userEvent.setup()
    const backend = install([options(false), inHouse([CAR_IN_HOUSE]), created])
    const { onCreated } = renderDialog()

    await searchAndPick(user, 'Croci', /Croci/)
    await findTheCar(user)
    const offer = await screen.findByTestId('car-in-house-offer')
    expect(offer).toHaveTextContent('SA-2026-00007')

    // Unanswered, the order is not posted: it says what is missing.
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    expect(await screen.findByText(i18n.t('serviceOrders.create.missing.inHouseAnswer'))).toBeInTheDocument()
    expect(backend.callsTo(/^\/service-orders$/, 'POST')).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.inHouse.use') }))
    expect(screen.getByTestId('head-vehicle')).toHaveTextContent('ZH 862 001 · Volkswagen Golf')
    expect(screen.queryByTestId('car-in-house-offer')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    const [post] = backend.callsTo(/^\/service-orders$/, 'POST')
    expect(post.body).toEqual({ locationId: 'loc-1', contactId: 'contact-9', vehicleConfigurationId: 'configuration-7' })
  })

  it('a submit right after the plate is typed still asks the house first (ADR-242 T12)', async () => {
    const user = userEvent.setup()
    const backend = install([
      options(false), inHouse([CAR_IN_HOUSE]), created,
      { method: 'PATCH', match: /^\/configurations\/configuration-1$/, handler: () => ({ ...FOUND, version: 2 }) },
    ])
    renderDialog()

    await searchAndPick(user, 'Croci', /Croci/)
    await findTheCar(user, 'commit without plate')
    // Typed and submitted at once — before the debounced lookup could answer.
    await user.type(plateField(), 'ZH 862 001')
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))

    expect(await screen.findByTestId('car-in-house-offer')).toHaveTextContent('SA-2026-00007')
    expect(backend.callsTo(/^\/service-orders$/, 'POST')).toHaveLength(0)
    expect(backend.callsTo(/^\/configurations\//, 'PATCH')).toHaveLength(0)
  })

  it('«Nein, ein anderes» keeps the car just identified', async () => {
    const user = userEvent.setup()
    const backend = install([options(false), inHouse([CAR_IN_HOUSE]), created])
    const { onCreated } = renderDialog()

    await searchAndPick(user, 'Croci', /Croci/)
    await findTheCar(user)
    await screen.findByTestId('car-in-house-offer')
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.inHouse.keep') }))
    expect(screen.queryByTestId('car-in-house-offer')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrders.create.submit') }))
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(backend.callsTo(/^\/service-orders$/, 'POST')[0].body).toMatchObject({ vehicleConfigurationId: 'configuration-1' })
  })

  it('the search offers a car without its VIN in the house by its exact plate, the plate shown once', async () => {
    const user = userEvent.setup()
    install([
      options(false),
      {
        method: 'GET',
        match: /^\/service-orders\/car-in-house$/,
        handler: (req) => (req.params.get('plate') === 'ZH 862 001' ? [CAR_IN_HOUSE] : []),
      },
    ])
    renderDialog()

    const input = await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') })
    await user.type(input, 'ZH 862 001')
    const row = await screen.findByRole('option', { name: /ZH 862 001/ })
    expect(row.textContent!.match(/ZH 862 001/g)).toHaveLength(1)
    await user.click(row)

    expect(screen.getByTestId('head-vehicle')).toHaveTextContent('ZH 862 001 · Volkswagen Golf')
    expect(screen.getByText(i18n.t('serviceOrders.vinMissing.badge'))).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(i18n.t('serviceOrders.create.beforeVin.plate')) })).not.toBeInTheDocument()
  })

  it('KAN-950: every vehicle hit names the car by make and model; a record not matched yet keeps its number', async () => {
    const kia = { ...VEHICLE, make: 'Kia', model: 'Sportage' }
    const search = (q: string | null) => {
      if (q === 'U5YH5814ALL099999') return { resolved: { ...kia, vin: 'U5YH5814ALL099999', currentPlate: null }, pickerCandidates: [], filtered: EMPTY_PAGE }
      if (q === 'ZH 1') {
        return {
          resolved: null,
          pickerCandidates: [
            { id: 'vehicle-1', vehicleNumber: 'F-000123', vin: 'W1KBMRB80MN6DTN3X', plate: 'ZH 1', plateGroupId: 'g', isConflict: false, make: 'Kia', model: 'Sportage' },
            { id: 'vehicle-2', vehicleNumber: 'F-000124', vin: 'WVWZZZ1KZAW000001', plate: 'ZH 1', plateGroupId: 'g', isConflict: false, make: null, model: null },
          ],
          filtered: EMPTY_PAGE,
        }
      }
      return {
        resolved: null,
        pickerCandidates: [],
        filtered: { ...EMPTY_PAGE, items: [kia, { ...VEHICLE, id: 'vehicle-3', vehicleNumber: 'F-000125', make: null, model: null }], total: 2 },
      }
    }
    install([{ method: 'GET', match: /^\/vehicle-mdm\/search$/, handler: (req) => search(req.params.get('q')) }])
    const user = userEvent.setup()
    renderDialog()
    const input = await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') })
    const number = (vehicleNumber: string) => i18n.t('serviceOrders.create.vehicleRow', { vehicleNumber })

    // The VIN found: «Kia Sportage» with the vehicle number below (it read «Fahrzeug F-000123» alone).
    await user.type(input, 'U5YH5814ALL099999')
    const byVin = await screen.findByRole('option', { name: /Kia Sportage/ })
    expect(byVin).toHaveTextContent(number('F-000123'))

    // A Wechselschild pair: each car by make and model beside its VIN; an unmatched one by its VIN.
    await user.clear(input)
    await user.type(input, 'ZH 1')
    expect(await screen.findByRole('option', { name: /Kia Sportage · W1KBMRB80MN6DTN3X/ })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /WVWZZZ1KZAW000001/ })).not.toHaveTextContent(/Kia/)

    // The list's rows: the matched record by make and model, the other by its number.
    await user.clear(input)
    await user.type(input, 'F-0001')
    const unmatched = await screen.findByRole('option', { name: new RegExp(number('F-000125')) })
    expect(unmatched).not.toHaveTextContent(/Kia/)
    expect(screen.getByRole('option', { name: /Kia Sportage/ })).toHaveTextContent(number('F-000123'))
  })

  it('KAN-1270: an ordinary result names the car by its current plate; a car without one keeps its VIN', async () => {
    const kia = { ...VEHICLE, make: 'Kia', model: 'Sportage', plate: 'AG 525440' }
    const golf = { ...VEHICLE, id: 'vehicle-4', vehicleNumber: 'F-000126', vin: 'WVWZZZ1KZAW000004', make: 'VW', model: 'Golf', plate: null }
    install([
      {
        method: 'GET',
        match: /^\/vehicle-mdm\/search$/,
        handler: () => ({ resolved: null, pickerCandidates: [], filtered: { ...EMPTY_PAGE, items: [kia, golf], total: 2 } }),
      },
    ])
    const user = userEvent.setup()
    renderDialog()
    await user.type(await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') }), 'F-0001')
    expect(await screen.findByRole('option', { name: /AG 525440.*Kia Sportage/ })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /VW Golf/ })).not.toHaveTextContent(/AG 525440/)
  })
})

// KAN-942 (Anto, 2026-12-24): a plate the register knows on a car is asked about before the order is saved,
// at the car the search found and under «Kontrollschild».
describe('a plate that is on a known car (KAN-942)', () => {
  const PLATE = 'AG 525440'
  const WECHSELSCHILD = i18n.t('vehicleDetail.plates.wechselschild')
  const MOVE = { plateMoveFrom: [{ plateId: 'plate-1', version: 3 }] }
  const patched: FakeRoute = {
    method: 'PATCH', match: /^\/configurations\/configuration-1$/, handler: () => ({ ...FOUND, version: 2, licencePlate: PLATE }),
  }
  const created: FakeRoute = { method: 'POST', match: /^\/service-orders$/, handler: () => order() }
  const posts = (backend: ReturnType<typeof install>) => backend.callsTo(/^\/service-orders$/, 'POST')
  const plateField = () =>
    screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('serviceOrders.create.beforeVin.plate')) })
  const press = async (user: ReturnType<typeof userEvent.setup>, name: string) =>
    user.click(await screen.findByRole('button', { name }))

  async function foundByPlate(extra: FakeRoute[] = [created, patched]) {
    const user = userEvent.setup()
    const backend = install(extra)
    const { onCreated } = renderDialog()
    await searchAndPick(user, PLATE, /AG 525440/)
    await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent('Reto Wyss'))
    return { user, backend, onCreated, question: await screen.findByTestId('plate-question') }
  }

  it('is asked at the found car, nothing preselected; unanswered, no order is saved', async () => {
    const { user, backend, question } = await foundByPlate()
    expect(question).toHaveTextContent(i18n.t('serviceOrders.plateQuestion.knownTitle'))
    expect(question).toHaveTextContent('F-000123')
    screen.getAllByRole('radio').forEach((radio) => expect(radio).not.toBeChecked())

    await submit(user)
    expect(await screen.findByText(i18n.t('serviceOrders.create.missing.plateAnswer'))).toBeInTheDocument()
    expect(posts(backend)).toHaveLength(0)
  })

  it('«Nein, neues Fahrzeug», VIN not known: the plate is carried over, the order moves it', async () => {
    const { user, backend, onCreated } = await foundByPlate()
    await answerPlate(user, q('new'))
    expect(screen.getByTestId('head-vehicle')).toHaveTextContent(i18n.t('serviceOrders.create.newCar', { plate: PLATE }))
    await submit(user)
    expect(await screen.findByText(i18n.t('serviceOrders.create.missing.newCar'))).toBeInTheDocument()

    await press(user, i18n.t('serviceOrders.create.withoutVin'))
    await press(user, 'commit without plate')
    expect(plateField()).toHaveValue(PLATE)
    expect(screen.getByTestId('head-contact')).toHaveTextContent('Reto Wyss')
    expect(await screen.findByRole('radio', { name: q('new') })).toBeChecked() // answered once
    await submit(user)

    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(backend.callsTo(/^\/configurations\/configuration-1$/, 'PATCH')[0].body).toEqual({ licencePlate: PLATE })
    expect(posts(backend).map((post) => post.body)).toEqual([
      { locationId: 'loc-1', contactId: 'contact-1k', vehicleConfigurationId: 'configuration-1', ...MOVE },
    ])
  })

  it('«Wechselschild», VIN known: the new record takes the plate beside the known car', async () => {
    const { user, backend, onCreated } = await foundByPlate()
    await answerPlate(user, WECHSELSCHILD)
    await press(user, i18n.t('serviceOrders.create.createVehicle'))
    await press(user, 'create new vehicle')
    expect(await screen.findByTestId('head-vehicle')).toHaveTextContent('AG 525440 · WVWZZZCDZMW942001')
    await submit(user)

    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(posts(backend)[0].body).toEqual({
      locationId: 'loc-1', contactId: 'contact-1k', vehicleId: 'vehicle-new',
      plateWechselschildWith: { plateId: 'plate-1', version: 3 },
    })
  })

  /** The other car's assignment ends after the desk was asked: `free` empties the register's answer. */
  function plateThatBecomesFree(post: FakeRoute['handler']) {
    let known: unknown[] = [KNOWN_CAR]
    const routes: FakeRoute[] = [
      { method: 'GET', match: /^\/service-orders\/known-cars$/, handler: () => known },
      { method: 'POST', match: /^\/service-orders$/, handler: post },
      patched,
    ]
    return { routes, free: () => { known = [] } }
  }

  it('a plate that became free since the answer still goes with the order, also on the second try', async () => {
    let tries = 0
    const { routes, free } = plateThatBecomesFree(() =>
      ++tries > 1 ? order() : status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_contact_blocked' } } }),
    )
    const { user, backend, onCreated } = await foundByPlate(routes)
    await answerPlate(user, q('new'))
    await press(user, i18n.t('serviceOrders.create.createVehicle'))
    await press(user, 'create new vehicle')
    free()
    await submit(user)
    await waitFor(() => expect(posts(backend)).toHaveLength(1))
    expect(await screen.findByTestId('head-vehicle')).toHaveTextContent('AG 525440 · WVWZZZCDZMW942001')

    await submit(user)
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    const body = { locationId: 'loc-1', contactId: 'contact-1k', vehicleId: 'vehicle-new', ...MOVE }
    expect(posts(backend).map((post) => post.body)).toEqual([body, body])
  })

  it('before the VIN a plate that became free states nothing: the VIN records it', async () => {
    const { routes, free } = plateThatBecomesFree(() => order())
    const { user, backend, onCreated } = await foundByPlate(routes)
    await answerPlate(user, WECHSELSCHILD)
    await press(user, i18n.t('serviceOrders.create.withoutVin'))
    await press(user, 'commit without plate')
    free()
    await submit(user)

    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(posts(backend)[0].body).toEqual({
      locationId: 'loc-1', contactId: 'contact-1k', vehicleConfigurationId: 'configuration-1',
    })
  })

  it('a VIN entered for the «new» car that is the known car\'s is that car', async () => {
    const { user, backend, onCreated } = await foundByPlate()
    await answerPlate(user, q('new'))
    await press(user, i18n.t('serviceOrders.create.createVehicle'))
    await press(user, 'create the known vehicle')
    expect(await screen.findByRole('radio', { name: q('known') })).toBeChecked()
    await submit(user)

    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(posts(backend)[0].body).toEqual({ locationId: 'loc-1', contactId: 'contact-1k', vehicleId: 'vehicle-1' })
  })

  async function typedUnderKontrollschild(extra: FakeRoute[] = [created, patched]) {
    const user = userEvent.setup()
    const backend = install(extra)
    const { onCreated } = renderDialog()
    await user.click(await screen.findByRole('button', { name: i18n.t('serviceOrders.create.withoutVin') }))
    await press(user, 'commit without plate')
    await user.type(plateField(), 'ag 525 440')
    return { user, backend, onCreated }
  }

  it('is asked under «Kontrollschild»; «Ja, dieses Fahrzeug» takes the known car and its keeper, and writes no configuration', async () => {
    const { user, backend, onCreated } = await typedUnderKontrollschild()
    await answerPlate(user, q('known'))
    expect(screen.getByTestId('head-vehicle')).toHaveTextContent('AG 525440 · Mercedes-Benz A 180 · W1KBMRB80MN6DTN3X')
    expect(screen.queryByText(i18n.t('serviceOrders.vinMissing.badge'))).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent('Reto Wyss'))
    await submit(user)

    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(backend.callsTo(/^\/configurations\//, 'PATCH')).toHaveLength(0)
    expect(posts(backend)[0].body).toEqual({ locationId: 'loc-1', contactId: 'contact-1k', vehicleId: 'vehicle-1' })
  })

  it('another plate under «Kontrollschild» is another question', async () => {
    const { user } = await typedUnderKontrollschild()
    await answerPlate(user, q('new'))
    await user.type(plateField(), '{Backspace}')
    await waitFor(() => expect(screen.queryByTestId('plate-question')).toBeNull())
  })

  it('offers no Wechselschild for a plate two cars carry; the other of the two can be the order\'s car', async () => {
    const second = { ...KNOWN_CAR, plateId: 'plate-2', vehicleId: 'vehicle-9', vehicleNumber: 'F-000009' }
    const { user, backend, onCreated } = await foundByPlate([
      created,
      { method: 'GET', match: /^\/service-orders\/known-cars$/, handler: () => [KNOWN_CAR, second] },
      { method: 'GET', match: /^\/vehicle-mdm\/vehicle-9\/party-roles$/, handler: () => [
        { id: 'p-9', vehicleId: 'vehicle-9', contactId: 'contact-9', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null, displayName: 'Marta Croci' },
      ] },
    ])
    expect(screen.queryByRole('radio', { name: WECHSELSCHILD })).toBeNull()
    await answerPlate(user, q('knownNamed', { vehicle: 'F-000009' }))
    await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent('Marta Croci'))
    await submit(user)

    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(posts(backend)[0].body).toEqual({ locationId: 'loc-1', contactId: 'contact-9', vehicleId: 'vehicle-9' })
  })

  it('a plate that went onto a car this very moment (409) is the question, not an error', async () => {
    let known: unknown[] = []
    let tries = 0
    const { user, backend } = await typedUnderKontrollschild([
      patched,
      { method: 'GET', match: /^\/service-orders\/known-cars$/, handler: () => known },
      {
        method: 'POST', match: /^\/service-orders$/,
        handler: () => {
          if (++tries > 1) return order()
          known = [KNOWN_CAR]
          return status(409, {
            error: { code: 'conflict', message: 'x', details: { reason: 'plate_current_on_other_vehicle', holders: [{ ...KNOWN_CAR, isInterchangeable: false }] } },
          })
        },
      },
    ])
    await user.click(screen.getByRole('button', { name: i18n.t('serviceOrder.overview.changeTitle', { role: i18n.t('serviceOrder.overview.contact') }) }))
    await user.type(await screen.findByRole('textbox', { name: i18n.t('serviceOrder.overview.contactSearchLabel') }), 'Croci')
    await user.click(await screen.findByRole('option', { name: /Marta Croci/ }))
    await submit(user)

    expect(await screen.findByTestId('plate-question')).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('serviceOrders.create.error'))).not.toBeInTheDocument()
    await answerPlate(user, q('new'))
    await submit(user)
    await waitFor(() => expect(posts(backend)).toHaveLength(2))
    expect(posts(backend)[1].body).toMatchObject(MOVE)
  })

  it('a car in the house whose Wechselschild was answered is asked by its configuration, and not again', async () => {
    const { user, backend } = await (async () => {
      const user = userEvent.setup()
      const car = {
        vehicleConfigurationId: 'configuration-7', vehicleLabel: `${PLATE} · Volkswagen Golf`, plate: PLATE,
        stayId: 'stay-7', arrivedAt: '2026-12-02T07:30:00Z', orders: [{ id: 'order-7', orderNumber: 'SA-2026-00007', state: 'accepted' }],
      }
      const backend = install([
        { method: 'GET', match: /^\/service-orders\/car-in-house$/, handler: () => [car] },
        {
          method: 'GET', match: /^\/service-orders\/known-cars$/,
          handler: (req) => (req.params.get('vehicleConfigurationId') === 'configuration-7' ? [] : [KNOWN_CAR]),
        },
      ])
      renderDialog()
      return { user, backend }
    })()
    await searchAndPick(user, PLATE, /Volkswagen Golf/)

    await waitFor(() => expect(backend.callsTo(/known-cars$/, 'GET')).toHaveLength(1))
    expect(screen.queryByTestId('plate-question')).toBeNull()
    expect(screen.getByTestId('head-vehicle')).toHaveTextContent('AG 525440 · Volkswagen Golf')
  })
})
