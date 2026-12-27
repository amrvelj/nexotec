// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import type { AuditEventRead } from '../../../../api/types'
import { HistoryTab } from './HistoryTab'

// KAN-336 — the History tab interpolated the raw audit verb into its headline
// ("Vous create ce client") and showed humanised English snake_case keys
// ("Vat registered", "Advisor id") and stored enum values (`frau`, `prospect`)
// in every UI language. Expectations are hardcoded French, never derived via
// i18n.t(), so they cannot be computed the way the component computes them.

function event(over: Partial<AuditEventRead>): AuditEventRead {
  return {
    id: 'ev-1',
    entityType: 'contact',
    entityId: 'c1',
    tenantId: 'group-1',
    action: 'update',
    actorId: null,
    before: null,
    after: null,
    reason: null,
    createdAt: '2026-10-01T10:00:00Z',
    ...over,
  }
}

const ADVISOR_ID = '0192f0a0-0000-7000-8000-00000000a001'
const VEHICLE_ID = '0192f0a0-0000-7000-8000-00000000b001'
const DEALERSHIP_ID = '0192f0a0-0000-7000-8000-00000000c001'

function renderHistory(
  events: AuditEventRead[],
  idLabels: Record<string, string> = {},
  countryLabels: Record<string, string> = {},
) {
  installFakeBackend([])
  return renderWithProviders(
    <HistoryTab
      events={events}
      loading={false}
      error={null}
      locale="fr-CH"
      idLabels={idLabels}
      countryLabels={countryLabels}
    />,
  )
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('HistoryTab in French (KAN-336)', () => {
  it('a create event has a translated headline, Overview labels and translated values', async () => {
    await i18n.changeLanguage('fr')
    renderHistory(
      [
        event({
          action: 'create',
          after: {
            first_name: 'Hans',
            salutation: 'frau',
            gender: 'unspecified',
            lifecycle_status: 'prospect',
            language: 'it',
            advisor_id: ADVISOR_ID,
            dealership_id: DEALERSHIP_ID,
          },
        }),
      ],
      { [ADVISOR_ID]: 'Anna Muster' },
    )

    expect(screen.getByText(/Contact créé/)).toBeInTheDocument()
    expect(screen.queryByText(/create/)).not.toBeInTheDocument()
    expect(screen.queryByText(/ce client/)).not.toBeInTheDocument()

    expect(screen.getByText('Prénom')).toBeInTheDocument()
    expect(screen.getByText('Civilité')).toBeInTheDocument()
    expect(screen.getByText(/— → Madame/)).toBeInTheDocument()
    expect(screen.getByText('Genre')).toBeInTheDocument()
    expect(screen.getByText(/— → Non précisé/)).toBeInTheDocument()
    expect(screen.getByText('Statut du cycle de vie')).toBeInTheDocument()
    expect(screen.getByText(/— → Prospect/)).toBeInTheDocument()
    expect(screen.getByText('Langue de correspondance')).toBeInTheDocument()
    // The correspondence language is named in itself for every user (KAN-343).
    expect(screen.getByText(/— → Italiano/)).toBeInTheDocument()
    expect(screen.queryByText(/Italien\b/)).not.toBeInTheDocument()
    // The advisor id renders the label the contact record carries.
    expect(screen.getByText('Conseiller')).toBeInTheDocument()
    expect(screen.getByText(/— → Anna Muster/)).toBeInTheDocument()
    expect(screen.queryByText(new RegExp(ADVISOR_ID))).not.toBeInTheDocument()
    // KAN-371: an id nothing names reads as a translated marker under a
    // translated field name, never as a bare UUID.
    expect(screen.getByText('Entreprise')).toBeInTheDocument()
    expect(screen.getByText(/— → enregistrement inconnu/)).toBeInTheDocument()
    expect(screen.queryByText(new RegExp(DEALERSHIP_ID))).not.toBeInTheDocument()

    for (const english of ['First name', 'Salutation', 'Lifecycle status', 'Advisor id', 'Dealership id']) {
      expect(screen.queryByText(english)).not.toBeInTheDocument()
    }
    expect(screen.queryByText(/frau|unspecified|prospect/)).not.toBeInTheDocument()
  })

  it('an update event has a translated headline, Overview labels and translated values', async () => {
    await i18n.changeLanguage('fr')
    renderHistory([
      event({
        action: 'update',
        before: { vat_registered: false, preferred_channel: 'email', payment_terms: null, contact_since: null },
        after: { vat_registered: true, preferred_channel: 'phone', payment_terms: 'net_30', contact_since: '2026-01-31' },
      }),
    ])

    expect(screen.getByText(/Contact modifié/)).toBeInTheDocument()
    expect(screen.queryByText(/update/)).not.toBeInTheDocument()

    expect(screen.getByText('Assujetti à la TVA')).toBeInTheDocument()
    expect(screen.getByText(/Non → Oui/)).toBeInTheDocument()
    expect(screen.getByText('Canal préféré')).toBeInTheDocument()
    expect(screen.getByText(/E-mail → Téléphone/)).toBeInTheDocument()
    expect(screen.getByText('Conditions de paiement')).toBeInTheDocument()
    expect(screen.getByText(/— → Net à 30 jours/)).toBeInTheDocument()
    expect(screen.getByText('Contact depuis')).toBeInTheDocument()
    expect(screen.getByText(/— → 31\.01\.2026/)).toBeInTheDocument()

    expect(screen.queryByText('Vat registered')).not.toBeInTheDocument()
    expect(screen.queryByText(/net_30/)).not.toBeInTheDocument()
  })

  it('nationality and an address country render the country name, as on the Overview', async () => {
    await i18n.changeLanguage('fr')
    renderHistory(
      [
        event({ action: 'update', before: { nationality: 'CH' }, after: { nationality: 'FR' } }),
        event({ id: 'ev-2', action: 'address_add', after: { addressType: 'domicile', addressCountry: 'CH' } }),
      ],
      {},
      { CH: 'Suisse', FR: 'France' },
    )

    expect(screen.getByText('Nationalité')).toBeInTheDocument()
    expect(screen.getByText(/Suisse → France/)).toBeInTheDocument()
    expect(screen.getByText(/— → Suisse/)).toBeInTheDocument()
    expect(screen.queryByText(/CH → FR|— → CH/)).not.toBeInTheDocument()
  })

  it('a vehicle-party event names the vehicle and translates the role', async () => {
    await i18n.changeLanguage('fr')
    renderHistory(
      [
        event({
          action: 'vehicle_party_add',
          after: { vehicleId: VEHICLE_ID, role: 'keeper', effectiveFrom: '2026-03-05T12:00:00+00:00', effectiveTo: null },
        }),
      ],
      { [VEHICLE_ID]: 'VW Golf (2019)' },
    )

    expect(screen.getByText(/Véhicule lié/)).toBeInTheDocument()
    expect(screen.getByText('Véhicule')).toBeInTheDocument()
    expect(screen.getByText(/— → VW Golf \(2019\)/)).toBeInTheDocument()
    expect(screen.getByText('Rôle')).toBeInTheDocument()
    expect(screen.getByText(/— → Détenteur/)).toBeInTheDocument()
    expect(screen.getByText('Depuis')).toBeInTheDocument()
    expect(screen.queryByText(/vehicle_party_add|keeper/)).not.toBeInTheDocument()
  })

  it('a contact-channel event translates its type, consent and primary flag', async () => {
    await i18n.changeLanguage('fr')
    renderHistory([
      event({
        action: 'phone_add',
        after: {
          phoneType: 'mobile',
          phoneE164: '+41791234567',
          isPrimary: true,
          consentGranted: true,
          consentScope: 'marketing',
          consentSource: 'counter',
        },
      }),
    ])

    expect(screen.getByText(/Téléphone ajouté/)).toBeInTheDocument()
    expect(screen.getByText('Type de téléphone')).toBeInTheDocument()
    expect(screen.getByText(/— → Mobile/)).toBeInTheDocument()
    expect(screen.getByText('Numéro de téléphone')).toBeInTheDocument()
    expect(screen.getByText(/— → \+41791234567/)).toBeInTheDocument()
    expect(screen.getByText('Source du consentement')).toBeInTheDocument()
    expect(screen.getByText(/— → Guichet/)).toBeInTheDocument()
    expect(screen.queryByText(/Phone e164|counter/)).not.toBeInTheDocument()
  })

  it('an action the tab does not know gets a translated generic headline, never the raw verb', async () => {
    await i18n.changeLanguage('fr')
    renderHistory([event({ action: 'anonymise', after: { first_name: '***' } })])
    expect(screen.getByText(/Modification enregistrée/)).toBeInTheDocument()
    expect(screen.queryByText(/anonymise/)).not.toBeInTheDocument()
  })

  it('a field the tab does not know is shown under its key as recorded, never a missing-key marker', async () => {
    await i18n.changeLanguage('fr')
    renderHistory([event({ before: { some_new_field: 'a' }, after: { some_new_field: 'b' } })])
    expect(screen.getByText('some_new_field')).toBeInTheDocument()
    expect(screen.queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })
})

// KAN-371 (Anto, option A) — the History endpoint names the ids its events
// carry; the tab shows the Betrieb, the contact a record was merged into and
// the acting user by name, in the UI language's frame.
describe('HistoryTab — ids read as names (KAN-371)', () => {
  it('renders the Betrieb, the merged-into contact and the actor by name, in fr', async () => {
    await i18n.changeLanguage('fr')
    const SURVIVOR_ID = '01a1487e-0000-7000-8000-000000000099'
    const ACTOR_ID = '01a1487e-0000-7000-8000-000000000077'
    renderHistory(
      [
        event({ action: 'create', after: { first_name: 'Hans', dealership_id: DEALERSHIP_ID } }),
        event({
          action: 'merge',
          actorId: ACTOR_ID,
          before: { lifecycleStatus: 'prospect', duplicateOfContactId: null },
          after: { lifecycleStatus: 'merged', duplicateOfContactId: SURVIVOR_ID },
        }),
      ],
      { [DEALERSHIP_ID]: 'Garage Muster AG', [SURVIVOR_ID]: 'Tina Treu (K-000042)', [ACTOR_ID]: 'Bea Berater' },
    )

    expect(screen.getByText(/— → Garage Muster AG/)).toBeInTheDocument()
    expect(screen.getByText(/— → Tina Treu \(K-000042\)/)).toBeInTheDocument()
    expect(screen.getByText('Bea Berater')).toBeInTheDocument()
    for (const id of [DEALERSHIP_ID, SURVIVOR_ID, ACTOR_ID]) {
      expect(screen.queryByText(new RegExp(id))).not.toBeInTheDocument()
    }
  })
})

describe('HistoryTab — id lists, the merged-into contact, a replaced advisor and an unnamed actor (KAN-371)', () => {
  it('names each id the endpoint named and marks the rest, in fr', async () => {
    await i18n.changeLanguage('fr')
    const NAMED = '01a1487e-0000-7000-8000-000000000011'
    const UNNAMED = '01a1487e-0000-7000-8000-000000000012'
    const OLD_ADVISOR = '01a1487e-0000-7000-8000-000000000013'
    const SURVIVOR = '01a1487e-0000-7000-8000-000000000014'
    const STRANGER = '01a1487e-0000-7000-8000-000000000015'
    renderHistory(
      [
        event({
          action: 'merge',
          after: { earlierMergesRepointedIds: [NAMED, UNNAMED] },
        }),
        event({
          action: 'update',
          actorId: STRANGER,
          before: { advisor_id: OLD_ADVISOR },
          after: { advisor_id: ADVISOR_ID },
        }),
        event({
          action: 'vehicle_party_update',
          entityType: 'contact',
          before: { mergedIntoContactId: null },
          after: { mergedIntoContactId: SURVIVOR },
        }),
      ],
      {
        [NAMED]: 'Xaver Früher (K-000009)',
        [OLD_ADVISOR]: 'Bruno Berater',
        [ADVISOR_ID]: 'Anna Muster',
        [SURVIVOR]: 'Tina Treu (K-000011)',
      },
    )

    expect(screen.getByText(i18n.t('contactDetail.history.fields.earlierMergesRepointedIds'))).toBeInTheDocument()
    expect(screen.getByText(/— → Xaver Früher \(K-000009\), enregistrement inconnu/)).toBeInTheDocument()
    expect(screen.getByText(/Bruno Berater → Anna Muster/)).toBeInTheDocument()
    expect(screen.getByText(/— → Tina Treu \(K-000011\)/)).toBeInTheDocument()
    expect(screen.getByText(i18n.t('contactDetail.history.unknownUser'))).toBeInTheDocument()
    for (const id of [NAMED, UNNAMED, OLD_ADVISOR, SURVIVOR, STRANGER]) {
      expect(screen.queryByText(new RegExp(id))).not.toBeInTheDocument()
      expect(screen.queryByText(new RegExp(id.slice(0, 8)))).not.toBeInTheDocument()
    }
  })
})

describe('HistoryTab — the vehicle-link copies a merge re-pointed (KAN-392)', () => {
  it('labels the list and names each copy by its vehicle, in it', async () => {
    await i18n.changeLanguage('it')
    const COPY = '01a1487e-0000-7000-8000-000000000021'
    const EARLIER = '01a1487e-0000-7000-8000-000000000022'
    const LATER = '01a1487e-0000-7000-8000-000000000023'
    const CAR = '01a1487e-0000-7000-8000-000000000024'
    renderHistory(
      [
        event({ action: 'merge', after: { vehiclePartyCopiesRepointedIds: [COPY] } }),
        // The shape contact_merge.py writes for a re-pointed copy (KAN-392).
        event({
          action: 'vehicle_party_update',
          entityType: 'contact',
          reason: 'contact_merged',
          before: { vehicleId: CAR, role: 'owner', mergedIntoContactId: EARLIER },
          after: { mergedIntoContactId: LATER },
        }),
      ],
      {
        [COPY]: 'VW Golf (1975)',
        [CAR]: 'VW Golf (1975)',
        [EARLIER]: 'Dora Muster (K-000021)',
        [LATER]: 'Tina Treu (K-000022)',
      },
    )

    expect(
      screen.getByText(i18n.t('contactDetail.history.fields.vehiclePartyCopiesRepointedIds')),
    ).toBeInTheDocument()
    expect(screen.getByText(/— → VW Golf \(1975\)/)).toBeInTheDocument()
    expect(screen.getByText(/Dora Muster \(K-000021\) → Tina Treu \(K-000022\)/)).toBeInTheDocument()
    // The copy's car and role, as every vehicle_party_* entry names them.
    expect(screen.getByText(/VW Golf \(1975\) → —/)).toBeInTheDocument()
    for (const id of [COPY, EARLIER, LATER, CAR]) {
      expect(screen.queryByText(new RegExp(id))).not.toBeInTheDocument()
    }
  })
})

describe('HistoryTab — an id that is data, not a reference (KAN-371)', () => {
  it('shows a UUID-shaped external ID as recorded, never as an unknown record, in fr', async () => {
    await i18n.changeLanguage('fr')
    const EXTERNAL = '5f0c2b1e-9a7d-4c3e-8b21-0d4e6f7a8b9c'
    renderHistory([event({ action: 'external_id_add', before: null, after: { externalId: EXTERNAL } })])

    expect(screen.getByText(new RegExp(`— → ${EXTERNAL}`))).toBeInTheDocument()
    expect(screen.queryByText(/enregistrement inconnu/)).not.toBeInTheDocument()
  })
})

// KAN-1698 — the marketing consent (the revDSG legal basis, D-17), the source
// and its reference are audited now; the History tab names them in every UI
// language instead of showing the stored key, and the source's value too.
describe('HistoryTab — marketing consent, source and source reference (KAN-1698)', () => {
  const cases = [
    { lang: 'de', consent: 'Marketing-Einwilligung', source: 'Quelle', sourceRef: 'Quellenreferenz', phone: 'Telefon' },
    { lang: 'fr', consent: 'Consentement marketing', source: 'Source', sourceRef: 'Référence de source', phone: 'Téléphone' },
    { lang: 'it', consent: 'Consenso marketing', source: 'Origine', sourceRef: 'Riferimento origine', phone: 'Telefono' },
    { lang: 'en', consent: 'Marketing consent', source: 'Source', sourceRef: 'Source reference', phone: 'Phone' },
  ]
  for (const c of cases) {
    it(`names the three fields in ${c.lang}`, async () => {
      await i18n.changeLanguage(c.lang)
      renderHistory([
        event({
          action: 'update',
          before: { marketing_consent: false, source: 'walk_in', source_ref: null },
          after: { marketing_consent: true, source: 'phone', source_ref: 'AS24-4711' },
        }),
      ])

      expect(screen.getByText(c.consent)).toBeInTheDocument()
      expect(screen.getByText(c.source)).toBeInTheDocument()
      expect(screen.getByText(c.sourceRef)).toBeInTheDocument()
      expect(screen.getByText(new RegExp(`→ ${c.phone}$`))).toBeInTheDocument()
      for (const raw of ['marketing_consent', 'source_ref', 'marketingConsent', 'sourceRef']) {
        expect(screen.queryByText(raw)).not.toBeInTheDocument()
      }
      expect(screen.queryByText(/→ phone$|walk_in/)).not.toBeInTheDocument()
    })
  }
})
