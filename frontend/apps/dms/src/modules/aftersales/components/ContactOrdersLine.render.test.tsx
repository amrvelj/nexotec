// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import i18n from '../../../i18n'
import type { ContactOrderCounts } from '../../../api/types'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, readerSession, status, type FakeRoute } from '../../../test/fakeBackend'
import { ContactOrdersLine, type ContactOrdersLineProps } from './ContactOrdersLine'

// KAN-1668, criteria 7 to 9: the words of the line, what is a link and where it leads, and that a user
// who may not know sees nothing.

const COUNTS = /^\/service-orders\/contact-counts$/
const counts = (...entries: ContactOrderCounts[]): FakeRoute => ({ method: 'GET', match: COUNTS, handler: () => entries })
const refused = (code: number): FakeRoute => ({ method: 'GET', match: COUNTS, handler: () => status(code, { error: { code: 'x', message: 'x' } }) })

const show = (props: Partial<ContactOrdersLineProps> = {}) =>
  renderWithProviders(
    <>
      <p>around it</p>
      <ContactOrdersLine contactId="c1" {...props} />
    </>,
  )
const line = () => screen.findByTestId('contact-orders')
/** The spaces before a French colon and the like do not break; the words are what is asked here. */
const words = async () => (await line()).textContent!.replace(/\s+/g, ' ')

afterEach(() => i18n.changeLanguage('de'))

describe('ContactOrdersLine (KAN-1668)', () => {
  it('says how many are open and done, each a link to these orders', async () => {
    const backend = installFakeBackend([counts({ contactId: 'c1', open: 1, done: 6 })])
    show()
    expect(await words()).toBe('Werkstattaufträge: 1 offen · 6 erledigt')
    const open = screen.getByRole('link', { name: '1 offen' })
    const done = screen.getByRole('link', { name: '6 erledigt' })
    expect(open.getAttribute('href')).toBe('/aftersales?contactId=c1&contactOrders=open')
    expect(done.getAttribute('href')).toBe('/aftersales?contactId=c1&contactOrders=done')
    // «offen» in the amber of a thing that is running, «erledigt» in the link colour.
    expect(open.style.color).toBe('var(--warn-ink)')
    expect(done.style.color).toBe('')
    expect(open.getAttribute('target')).toBeNull()
    expect(backend.callsTo(COUNTS, 'GET')[0].params.toString()).toBe('contactId=c1')
  })

  it('a zero is plain text', async () => {
    installFakeBackend([counts({ contactId: 'c1', open: 0, done: 6 })])
    show()
    expect(await words()).toBe('Werkstattaufträge: 0 offen · 6 erledigt')
    expect(screen.getAllByRole('link').map((link) => link.textContent)).toEqual(['6 erledigt'])
  })

  it('no order at all: «noch keiner», no link', async () => {
    installFakeBackend([counts({ contactId: 'c1', open: 0, done: 0 })])
    show({ saysBusiness: true })
    expect(await words()).toBe('Werkstattaufträge: noch keiner')
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('names the contact, says «in diesem Betrieb», opens a new tab where the place asks for it', async () => {
    installFakeBackend([counts({ contactId: 'c1', open: 1, done: 1204 })])
    show({ name: 'Thomas Meier', saysBusiness: true, newTab: true })
    expect(await words()).toBe("Werkstattaufträge von Thomas Meier: 1 offen · 1'204 erledigt · in diesem Betrieb")
    for (const link of screen.getAllByRole('link')) expect(link.getAttribute('target')).toBe('_blank')
  })

  it("on an order: the contact's other orders, or «keine»", async () => {
    const backend = installFakeBackend([counts({ contactId: 'c1', open: 0, done: 0 })])
    show({ name: 'Hans Muster', exceptOrderId: 'o1' })
    expect(await words()).toBe('Weitere Werkstattaufträge von Hans Muster: keine')
    expect(backend.callsTo(COUNTS, 'GET')[0].params.get('exceptOrderId')).toBe('o1')
  })

  it('on an order with others it counts those', async () => {
    installFakeBackend([counts({ contactId: 'c1', open: 1, done: 14 })])
    show({ name: 'Hans Muster', exceptOrderId: 'o1' })
    expect(await words()).toBe('Weitere Werkstattaufträge von Hans Muster: 1 offen · 14 erledigt')
  })

  it('several contacts on one screen share one request, each line with its own numbers', async () => {
    const backend = installFakeBackend([counts({ contactId: 'c1', open: 1, done: 6 }, { contactId: 'c2', open: 0, done: 0 })])
    renderWithProviders(
      <>
        <ContactOrdersLine contactId="c1" contactIds={['c2', 'c1', 'c1']} />
        <ContactOrdersLine contactId="c2" contactIds={['c2', 'c1', 'c1']} />
      </>,
    )
    const lines = await screen.findAllByTestId('contact-orders')
    expect(lines.map((each) => each.textContent)).toEqual(['Werkstattaufträge: 1 offen · 6 erledigt', 'Werkstattaufträge: noch keiner'])
    expect(backend.callsTo(COUNTS, 'GET').map((call) => call.params.getAll('contactId'))).toEqual([['c1', 'c2']])
  })

  it('while the numbers are read the line keeps its height and says nothing', async () => {
    installFakeBackend([{ method: 'GET', match: COUNTS, handler: () => new Promise(() => {}) }])
    show()
    await waitFor(() => expect(document.querySelector('[aria-hidden="true"]')?.textContent).toBe('\u00a0'))
    expect(screen.queryByTestId('contact-orders')).toBeNull()
    expect(screen.queryByText(/Werkstattauftr/)).toBeNull()
  })

  it.each([403, 404])('a refusal (%s) leaves no trace and is not asked again', async (code) => {
    const backend = installFakeBackend([refused(code)])
    show()
    await waitFor(() => expect(backend.callsTo(COUNTS, 'GET')).toHaveLength(1))
    await waitFor(() => expect(document.querySelector('[aria-hidden="true"]')).toBeNull())
    expect(screen.queryByTestId('contact-orders')).toBeNull()
    expect(screen.getByText('around it')).toBeTruthy()
    expect(backend.callsTo(COUNTS, 'GET')).toHaveLength(1)
  })

  it('a user who does not read workshop orders sees no line, and nothing is asked', async () => {
    const backend = installFakeBackend([readerSession({ workshop: null }), counts({ contactId: 'c1', open: 1, done: 6 })])
    show()
    await waitFor(() => expect(backend.callsTo(/\/auth\/me$/, 'GET').length).toBeGreaterThan(0))
    expect(screen.queryByTestId('contact-orders')).toBeNull()
    expect(backend.callsTo(COUNTS, 'GET')).toEqual([])
  })

  it.each([
    ['fr', "Ordres d'atelier de Thomas Meier : 1 ouvert · 6 terminés · dans cette entreprise"],
    ['it', "Ordini d'officina di Thomas Meier: 1 aperto · 6 conclusi · in questa azienda"],
    ['en', 'Workshop orders of Thomas Meier: 1 open · 6 done · in this business'],
  ])('says it in %s', async (language, text) => {
    await i18n.changeLanguage(language)
    installFakeBackend([counts({ contactId: 'c1', open: 1, done: 6 })])
    show({ name: 'Thomas Meier', saysBusiness: true })
    expect(await words()).toBe(text)
  })
})
