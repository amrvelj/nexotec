// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import type { LeadRoutingRead, PublishingProfileRead } from '../../../../api/types'
import { LeadRoutingSection } from './LeadRoutingSection'

// KAN-914 (D-A-49): a location's lead routing is the Betriebs-Admin's to write,
// the e-mail with the rest — the inventory role's part of it (KAN-734) is gone.

const routing: LeadRoutingRead = {
  locationId: 'loc-1',
  locationName: 'Zürich Nord',
  leadEmail: 'leads@garage-muster.ch',
  leadPhone: null,
  createsTask: false,
  recipientUserId: null,
  recipientRole: null,
}
const profile = { dealershipId: 'dealership-1', version: 4, leadRouting: [routing] } as unknown as PublishingProfileRead

const emailField = () => screen.getByRole('textbox', { name: (n) => n.startsWith('E-Mail für Anfragen') }) as HTMLInputElement
const phoneField = () => screen.getByRole('textbox', { name: (n) => n.startsWith('Telefon für Anfragen') }) as HTMLInputElement

describe('LeadRoutingSection — one right for the whole section (KAN-914)', () => {
  it('lets who writes the profile edit the e-mail with the rest, and saves both in one write', async () => {
    const backend = installFakeBackend([
      { method: 'PUT', match: /\/lead-routing$/, handler: () => ({ ...profile, version: 5 }) },
    ])
    const user = userEvent.setup()
    renderWithProviders(<LeadRoutingSection profile={profile} routing={routing} canWrite onWritten={() => {}} />)

    await user.clear(emailField())
    await user.type(emailField(), 'neu@garage-muster.ch')
    await user.type(phoneField(), '+41 44 000 00 00')
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(backend.callsTo(/\/lead-routing$/, 'PUT')).toHaveLength(1))
    expect(backend.callsTo(/\/lead-routing$/, 'PUT')[0].body).toMatchObject({ leadEmail: 'neu@garage-muster.ch', leadPhone: '+41 44 000 00 00' })
  })

  it('is read-only as a whole without the right, with nothing to save', () => {
    installFakeBackend([])
    renderWithProviders(<LeadRoutingSection profile={profile} routing={routing} canWrite={false} onWritten={() => {}} />)

    expect(emailField()).toHaveAttribute('readonly')
    expect(phoneField()).toHaveAttribute('readonly')
    expect(screen.queryByRole('button', { name: 'Speichern' })).not.toBeInTheDocument()
  })
})
