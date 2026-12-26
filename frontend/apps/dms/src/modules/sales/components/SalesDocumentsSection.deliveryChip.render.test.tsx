// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { SalesDocumentsSection } from './SalesDocumentsSection'

// KAN-217 PR-8 — the providers' delivery reports reach the chip on the
// document version: «Zugestellt», «Nicht zugestellt» and, on WhatsApp,
// «Gelesen» (Anto, 2026-12-11, Q1 option 2), in the UI language.

function install(lastDelivery: Record<string, unknown>) {
  installFakeBackend([
    {
      method: 'GET',
      match: /^\/sales\/offers\/o1\/documents$/,
      handler: () => ({
        items: [{ id: 'd1', ownerType: 'offer', ownerId: 'o1', version: 1, correspondenceLanguage: 'de', renderedAt: '2026-12-11T10:00:00Z', renderedBy: null, lastDelivery }],
      }),
    },
    { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
  ])
}

const delivery = (channel: string, status: string, providerStatus: string) => ({
  deliveryId: 'x1', channel, status, sentAt: '2026-12-11T11:00:00Z', failureCode: null, providerStatus,
})

afterEach(() => cleanup())

describe('SalesDocumentsSection — the delivery chip follows the reports (KAN-217 PR-8)', () => {
  it.each([
    ['sms', 'delivered', 'delivered'],
    ['sms', 'undelivered', 'undelivered'],
    ['whatsapp', 'read', 'read'],
    ['whatsapp', 'undelivered', 'failed'],
    ['whatsapp', 'sent', 'accepted'],
    ['sms', 'unknown', ''],
    ['email', 'unknown', ''],
  ])('%s %s', async (channel, status, providerStatus) => {
    install(delivery(channel, status, providerStatus))
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" />)

    const label = i18n.t(`salesDocuments.send.status.${status}`)
    expect(label).not.toMatch(/MISSING/)
    expect(await screen.findByText(new RegExp(`^${label} · ${i18n.t(`salesDocuments.send.channel.${channel}`)}`))).toBeInTheDocument()
  })

  it('has «Zugestellt», «Nicht zugestellt» and «Gelesen» in all four languages', async () => {
    const expected: Record<string, [string, string, string]> = {
      de: ['Zugestellt', 'Nicht zugestellt', 'Gelesen'],
      fr: ['Remis', 'Non remis', 'Lu'],
      it: ['Recapitato', 'Non recapitato', 'Letto'],
      en: ['Delivered', 'Not delivered', 'Read'],
    }
    for (const [language, labels] of Object.entries(expected)) {
      await i18n.changeLanguage(language)
      expect(['delivered', 'undelivered', 'read'].map((s) => i18n.t(`salesDocuments.send.status.${s}`))).toEqual(labels)
    }
    await i18n.changeLanguage('de')
  })

  // KAN-1547 (ADR-458): a send the provider did not answer.
  it('has «Ausgang unbekannt» and its sentence in all four languages', async () => {
    const expected: Record<string, string> = {
      de: 'Ausgang unbekannt',
      fr: 'Résultat inconnu',
      it: 'Esito sconosciuto',
      en: 'Outcome unknown',
    }
    for (const [language, label] of Object.entries(expected)) {
      await i18n.changeLanguage(language)
      expect(i18n.t('salesDocuments.send.status.unknown')).toBe(label)
      expect(i18n.t('salesDocuments.send.unknownResult')).not.toMatch(/MISSING|salesDocuments/)
    }
    await i18n.changeLanguage('de')
  })
})
