// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ApiError } from '../../../../api/client'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { useState, type ComponentProps } from 'react'
import { IdentityTab } from './IdentityTab'
import type { VehicleMdmRead, VehiclePartyAllocationRead } from '../../../../api/types'

/** The picker's open state lives on the page since KAN-468 (the header's
 * «Allocate to contact» opens it too); this stands in for the page. */
function StatefulIdentityTab(props: Omit<ComponentProps<typeof IdentityTab>, 'allocating' | 'onAllocatingChange'>) {
  const [allocating, setAllocating] = useState(false)
  return <IdentityTab {...props} allocating={allocating} onAllocatingChange={setAllocating} />
}

// KAN-140 — the "Beteiligte" card used to print each holder's raw contact
// UUID as the link text. A seller must see who owns, keeps or drives the
// car, current and former, without opening the overlay.

const UUID_LIKE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i

const vehicle: VehicleMdmRead = {
  id: '01a0af73-6570-7571-9170-ec0f5b17f9ac',
  vehicleNumber: 'F-000002',
  vin: 'WBA4Y9F55LCE89GLA',
  stammnummer: null,
  typeApprovalNumber: null,
  catalogueVariantId: null,
  mergedIntoVehicleId: null,
  catalogueMatchStatus: 'unverified',
  vehicleStatus: 'active',
  firstRegistrationDate: null,
  version: 1,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}

function party(over: Partial<VehiclePartyAllocationRead>): VehiclePartyAllocationRead {
  return {
    id: 'p1',
    vehicleId: vehicle.id,
    contactId: '01a105b3-f856-7cdc-938f-a2ddac5ca8f8',
    role: 'keeper',
    effectiveFrom: '2026-01-01T00:00:00Z',
    effectiveTo: null,
    displayName: 'Leasing AG',
    ...over,
  }
}

function renderTab(
  parties: VehiclePartyAllocationRead[],
  formerParties: VehiclePartyAllocationRead[] = [],
  onContactOverlayClose: () => void = () => {},
) {
  return renderWithProviders(
    <IdentityTab
      vehicle={vehicle}
      parties={parties}
      formerParties={formerParties}
      onSaveField={async () => {}}
      onReload={() => {}}
      onAllocate={async () => {}}
      allocating={false}
      onAllocatingChange={() => {}}
      contactCandidates={[]}
      contactSearch=""
      onContactSearchChange={() => {}}
      onContactOverlayClose={onContactOverlayClose}
    />,
  )
}

describe('IdentityTab party rows show the holder, never the contact id (KAN-140)', () => {
  // KAN-172 — renderWithProviders' AuthProvider and preference scope fetch on
  // mount; every test gets the fake backend, not the network.
  beforeEach(() => {
    installFakeBackend([])
  })

  it('names every current and former holder', () => {
    void i18n.changeLanguage('de')
    const { container } = renderTab(
      [party({})],
      [party({ id: 'p0', contactId: '01a105b3-0000-7cdc-938f-a2ddac5ca8f8', displayName: 'Frieda Former', effectiveTo: '2026-02-01T00:00:00Z' })],
    )

    expect(screen.getByRole('button', { name: 'Leasing AG' })).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.parties.showFormer') }))
    expect(screen.getByRole('button', { name: 'Frieda Former' })).toBeTruthy()

    expect(container.textContent).not.toMatch(UUID_LIKE)
  })

  it('falls back to a translated label, not the id, when a row carries no name', () => {
    void i18n.changeLanguage('de')
    const { container } = renderTab([party({ displayName: null })])

    expect(screen.getByRole('button', { name: i18n.t('vehicleDetail.parties.unnamedContact') })).toBeTruthy()
    expect(container.textContent).not.toMatch(UUID_LIKE)
  })

  it('asks the page to refetch the party roles when the contact overlay closes (U-11)', () => {
    // The overlaid Contact 360 can rename the holder inline; the card must
    // not keep showing the old name once the overlay is closed.
    const onClose = vi.fn()
    renderTab([party({})], [], onClose)

    fireEvent.click(screen.getByRole('button', { name: 'Leasing AG' }))
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

// KAN-333 — the first registration date is date-only: it showed raw ISO
// (`2021-04-01`); now dd.MM.yyyy, the recorded day even west of Greenwich,
// while the editor still opens on the ISO value the API takes.
describe('IdentityTab first registration date (KAN-333)', () => {
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('renders dd.MM.yyyy as the recorded day', () => {
    installFakeBackend([])
    renderWithProviders(
      <IdentityTab
        vehicle={{ ...vehicle, firstRegistrationDate: '2021-04-01' }}
        parties={[]}
        formerParties={[]}
        onSaveField={async () => {}}
        onReload={() => {}}
        onAllocate={async () => {}}
        allocating={false}
        onAllocatingChange={() => {}}
        contactCandidates={[]}
        contactSearch=""
        onContactSearchChange={() => {}}
        onContactOverlayClose={() => {}}
      />,
    )
    expect(screen.getByText('01.04.2021')).toBeInTheDocument()
    expect(screen.queryByText('2021-04-01')).not.toBeInTheDocument()
    expect(screen.queryByText('31.03.2021')).not.toBeInTheDocument()

    fireEvent.click(screen.getByText('01.04.2021'))
    expect(screen.getByDisplayValue('2021-04-01')).toBeInTheDocument()
  })
})

// KAN-389 — a refused allocation is said in the user's language, with the
// keys the contact's Link vehicle dialog uses (KAN-369); never the API's
// English message.
describe('IdentityTab — a refused allocation is translated (KAN-389)', () => {
  const MARKER = /MISSING I18N KEY/
  const cases = [
    {
      name: 'contact_merged',
      error: new ApiError(409, 'conflict', 'This contact has been merged into another; give the vehicle role to the contact it was merged into.', {
        reason: 'contact_merged',
        mergedIntoContactId: 'cust-2',
      }),
      key: 'contactDetail.linkVehicleRefused.contactMerged',
    },
    {
      name: 'vehicle_party_exists',
      error: new ApiError(409, 'conflict', 'This contact already has this role on this vehicle as of this date.', {
        reason: 'vehicle_party_exists',
        role: 'owner',
      }),
      key: 'contactDetail.linkVehicleRefused.roleAlreadyHeld',
    },
    {
      name: 'a contact that no longer exists',
      error: new ApiError(404, 'not_found', 'Contact cust-1 was not found.', null),
      key: 'contactDetail.linkVehicleRefused.notFound',
    },
    {
      name: 'an unknown refusal',
      error: new ApiError(409, 'conflict', 'Something the tab does not know.', { reason: 'not_a_known_reason' }),
      key: 'vehicleDetail.parties.allocateError',
    },
  ]

  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  for (const c of cases) {
    it(`shows ${c.name} in fr, never the API's English message`, async () => {
      await i18n.changeLanguage('fr')
      installFakeBackend([])
      renderWithProviders(
        <StatefulIdentityTab
          vehicle={vehicle}
          parties={[]}
          formerParties={[]}
          onSaveField={async () => {}}
          onReload={() => {}}
          onAllocate={async () => {
            throw c.error
          }}
          contactCandidates={[{ id: 'cust-1', label: 'Anna Muster' }]}
          contactSearch="Muster"
          onContactSearchChange={() => {}}
          onContactOverlayClose={() => {}}
        />,
      )

      await userEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.parties.allocate') }))
      await userEvent.click(await screen.findByText('Anna Muster'))

      const alert = await screen.findByRole('alert')
      expect(alert.textContent).toBe(i18n.t(c.key))
      expect(alert.textContent).not.toBe(c.error.message)
      expect(alert.textContent).not.toMatch(MARKER)
    })
  }
})

// KAN-920 — the parties' contact search asks for a term before anything is
// typed, instead of saying nothing was found.
describe('IdentityTab — the contact picker prompts before a search (KAN-920)', () => {
  it('shows «Suchbegriff eingeben», not «no contacts», while nothing is typed', async () => {
    installFakeBackend([])
    renderWithProviders(
      <StatefulIdentityTab
        vehicle={vehicle}
        parties={[]}
        formerParties={[]}
        onSaveField={async () => {}}
        onReload={() => {}}
        onAllocate={async () => {}}
        contactCandidates={[]}
        contactSearch=""
        onContactSearchChange={() => {}}
        onContactOverlayClose={() => {}}
      />,
    )
    await userEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.parties.allocate') }))
    expect(await screen.findByText(i18n.t('common.typeToSearch'))).toBeTruthy()
    expect(screen.queryByText(i18n.t('vehicleDetail.parties.noContacts'))).toBeNull()
  })
})

describe('IdentityTab shows the Stammnummer grouped, edits it raw (KAN-919)', () => {
  beforeEach(() => {
    installFakeBackend([])
  })

  it('reads 123.456.789 and opens the editor on 123456789', () => {
    void i18n.changeLanguage('de')
    renderWithProviders(
      <IdentityTab
        vehicle={{ ...vehicle, stammnummer: '123456789' }}
        parties={[]}
        formerParties={[]}
        onSaveField={async () => {}}
        onReload={() => {}}
        onAllocate={async () => {}}
        allocating={false}
        onAllocatingChange={() => {}}
        contactCandidates={[]}
        contactSearch=""
        onContactSearchChange={() => {}}
        onContactOverlayClose={() => {}}
      />,
    )

    const shown = screen.getByText('123.456.789')
    expect(screen.queryByText('123456789')).toBeNull()

    fireEvent.click(shown)
    expect(screen.getByDisplayValue('123456789')).toBeTruthy()
  })
})
