// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { BETRIEBS_ADMIN_SESSION, installFakeBackend } from '../../../test/fakeBackend'
import { REQUEST_LIMIT_MS } from '../../../api/requestLimits'
import { SalesDocumentsSection } from './SalesDocumentsSection'

// KAN-217 PR-6 — the offer's documents open the kit's send dialog: the
// connected channels only, the preferred one pre-selected, the text as it
// will be sent, a refusal with its reason, the send, and the delivery chip.

const EMAIL = {
  channel: 'email', ready: true, notReadyReason: null, senderAddress: 'lea@garage-muster.ch',
  address: 'anna.muster@example.ch', allowed: true, refusal: null, language: 'de',
  text: 'Sehr geehrte Frau Muster\nIhre Offerte O-1', textEditable: true, delivery: 'attachment', blocked: null,
}
const SMS = {
  channel: 'sms', ready: true, notReadyReason: null, senderAddress: null, address: null, allowed: false,
  refusal: 'no_usable_contact', language: 'de', text: 'Ihre Offerte', textEditable: true, delivery: 'secure_link',
  blocked: 'recipient_refused',
}
const WHATSAPP = {
  channel: 'whatsapp', ready: false, notReadyReason: 'messaging_not_connected', senderAddress: null,
  address: '+41790000217', allowed: true, refusal: null, language: 'de', text: 'Hallo', textEditable: false,
  delivery: 'secure_link', blocked: 'messaging_not_connected',
}

function installWith(channels: unknown[]) {
  return install({ channels })
}

function install({ sentStatus = 'sent', channels = [EMAIL, SMS, WHATSAPP], betriebsAdmin = true, slowly = (sent) => sent() }: { sentStatus?: string; channels?: unknown[]; betriebsAdmin?: boolean; slowly?: (sent: () => unknown) => unknown } = {}) {
  let delivered: Record<string, unknown> | null = null
  const backend = installFakeBackend([
    {
      ...BETRIEBS_ADMIN_SESSION,
      handler: (req) => ({ ...(BETRIEBS_ADMIN_SESSION.handler(req) as object), isActiveDealershipManager: betriebsAdmin }),
    },
    {
      method: 'GET',
      match: /^\/sales\/offers\/o1\/documents$/,
      handler: () => ({
        items: [{ id: 'd1', ownerType: 'offer', ownerId: 'o1', version: 1, correspondenceLanguage: 'de', renderedAt: '2026-11-23T10:00:00Z', renderedBy: null, lastDelivery: delivered }],
      }),
    },
    { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
    {
      method: 'GET',
      match: /^\/sales\/documents\/d1\/send-options$/,
      handler: () => ({ documentId: 'd1', contactLabel: 'Anna Muster', preselectedChannel: 'email', channels }),
    },
    {
      method: 'POST',
      match: /^\/sales\/documents\/d1\/send$/,
      handler: () => slowly(() => {
        delivered = { deliveryId: 'x1', channel: 'email', status: sentStatus, sentAt: '2026-11-23T11:00:00Z', failureCode: null, providerStatus: null }
        return { __status: 201, body: { deliveryId: 'x1', channel: 'email', status: sentStatus, senderAddress: 'lea@garage-muster.ch', failureCode: null, providerStatus: null } }
      }),
    },
  ])
  return backend
}

afterEach(() => {
  vi.useRealTimers()
  cleanup()
})

async function openDialog() {
  const user = userEvent.setup()
  renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" />)
  await user.click(await screen.findByRole('button', { name: i18n.t('salesDocuments.send.action') }))
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByText('Anna Muster')
  return { user, dialog }
}

describe('DocumentSendDialog — the one send dialog on an offer (KAN-217 PR-6)', () => {
  it('offers the connected channels only and opens on the preferred one with its text', async () => {
    install()
    const { dialog } = await openDialog()
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.channel.email'))).toBeInTheDocument()
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.channel.sms'))).toBeInTheDocument()
    expect(within(dialog).queryByText(i18n.t('salesDocuments.send.channel.whatsapp'))).toBeNull()
    expect(within(dialog).getByRole('textbox', { name: i18n.t('salesDocuments.send.text') })).toHaveValue(EMAIL.text)
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.to', { address: EMAIL.address }))).toBeInTheDocument()
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.note.attachment', { sender: 'lea@garage-muster.ch' }))).toBeInTheDocument()
  })

  it("says Contacts' refusal by its reason and does not send", async () => {
    const backend = install()
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByText(i18n.t('salesDocuments.send.channel.sms')))
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.refusal.no_usable_contact'))).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') })).toBeDisabled()
    expect(backend.callsTo(/\/send$/, 'POST')).toHaveLength(0)
  })

  it('sends no text when the author did not edit it, and the document then shows its delivery chip', async () => {
    const backend = install()
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/send$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/send$/, 'POST')
    expect(call.body).toEqual({ channel: 'email' })
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
    expect(await screen.findByText(i18n.t('salesDocuments.send.success', { channel: i18n.t('salesDocuments.send.channel.email') }))).toBeInTheDocument()
    expect(await screen.findByText((text) => text.startsWith(`${i18n.t('salesDocuments.send.status.sent')} · ${i18n.t('salesDocuments.send.channel.email')}`))).toBeInTheDocument()
  })

  it('KAN-1719: a slow provider is waited for, and its answer closes no dialog opened since', async () => {
    let answer = () => {}
    const backend = install({ slowly: (sent) => new Promise((resolve) => (answer = () => resolve(sent()))) })
    const { dialog } = await openDialog()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/send$/, 'POST')).toHaveLength(1))
    // The dialog lets go after 30 seconds (ADR-466); the mail server may take longer, so the request goes on.
    await act(() => vi.advanceTimersByTimeAsync(REQUEST_LIMIT_MS))
    expect(within(dialog).queryByText(i18n.t('common.noAnswer.write'))).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: i18n.t('salesDocuments.send.action') }))
    await screen.findByRole('dialog')
    answer()
    expect(await screen.findByText(i18n.t('salesDocuments.send.success', { channel: i18n.t('salesDocuments.send.channel.email') }))).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(1_000))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it("sends the author's own wording when they changed it", async () => {
    const backend = install()
    const { user, dialog } = await openDialog()
    const text = within(dialog).getByRole('textbox', { name: i18n.t('salesDocuments.send.text') })
    await user.clear(text)
    await user.type(text, 'Guten Tag Frau Muster')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/send$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/send$/, 'POST')[0].body).toEqual({ channel: 'email', text: 'Guten Tag Frau Muster' })
  })

  it('an own mailbox in error is offered with its reason, a channel with nothing connected is not', async () => {
    installWith([{ ...EMAIL, ready: false, notReadyReason: 'own_mailbox_in_error', senderAddress: null, blocked: 'own_mailbox_in_error' }, SMS, WHATSAPP])
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByText(i18n.t('salesDocuments.send.channel.email')))
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.blocked.own_mailbox_in_error'))).toBeInTheDocument()
    expect(within(dialog).queryByText(i18n.t('salesDocuments.send.channel.whatsapp'))).toBeNull()
  })

  it('without a standard text the author writes their own, which is sent', async () => {
    const backend = installWith([{ ...EMAIL, text: null, blocked: 'message_text_missing' }])
    const { user, dialog } = await openDialog()
    expect(within(dialog).getByText((text) => text.startsWith(i18n.t('salesDocuments.send.blocked.message_text_missing')))).toBeInTheDocument()
    const submit = within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') })
    // KAN-847: «Senden» is not held back; a send without a text says so and sends nothing.
    expect(submit).toBeEnabled()
    await user.click(submit)
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.textMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/send$/, 'POST')).toHaveLength(0)
    await user.type(within(dialog).getByRole('textbox', { name: i18n.t('salesDocuments.send.text') }), 'Guten Tag')
    await user.click(submit)
    await waitFor(() => expect(backend.callsTo(/\/send$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/send$/, 'POST')[0].body).toEqual({ channel: 'email', text: 'Guten Tag' })
  })

  it('an own mailbox in error without a standard text says the mailbox first, not the missing text', async () => {
    installWith([{ ...EMAIL, ready: false, notReadyReason: 'own_mailbox_in_error', senderAddress: null, text: null, blocked: 'own_mailbox_in_error' }])
    const { dialog } = await openDialog()
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.blocked.own_mailbox_in_error'))).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') })).toBeDisabled()
  })

  it('WhatsApp without a standard text asks for an approved one, not for a text to write', async () => {
    installWith([{ ...WHATSAPP, ready: true, notReadyReason: null, text: null, blocked: 'message_text_missing' }])
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByText(i18n.t('salesDocuments.send.channel.whatsapp')))
    expect(within(dialog).getByText(i18n.t('salesDocuments.send.blocked.message_text_missing_fixed'))).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') })).toBeDisabled()
  })

  it('a send the provider refused says it was not delivered', async () => {
    install({ sentStatus: 'failed' })
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('salesDocuments.send.submit') }))
    expect(await screen.findByText(i18n.t('salesDocuments.send.failedResult'))).toBeInTheDocument()
  })
})

// KAN-1331 — the text named the screens a channel is connected on as plain words (in German
// «Administration», which the menu calls «Verwaltung»), and sent a manager to «Integrationen» for the
// Betrieb's mailbox, which is connected under «Mails an Kontakte» (KAN-787).
describe('DocumentSendDialog — nothing connected names the screens as links (KAN-1331)', () => {
  const NOTHING = [WHATSAPP]
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  it.each([
    ['de', 'Mein Postfach', 'Verwaltung › Erweitert › Mails an Kontakte', 'Verwaltung › Erweitert › Integrationen'],
    ['fr', 'Ma boîte', 'Administration › Avancé › E-mails aux contacts', 'Administration › Avancé › Intégrations'],
    ['it', 'La mia casella', 'Amministrazione › Avanzate › E-mail ai contatti', 'Amministrazione › Avanzate › Integrazioni'],
    ['en', 'My mailbox', 'Administration › Advanced › Mail to contacts', 'Administration › Advanced › Integrations'],
  ])('in %s', async (language, mailbox, businessMailbox, integrations) => {
    await i18n.changeLanguage(language)
    install({ channels: NOTHING })
    const { dialog } = await openDialog()

    expect(await within(dialog).findByRole('link', { name: integrations })).toHaveAttribute('href', '/administration/advanced/integrations')
    expect(within(dialog).getByRole('link', { name: mailbox })).toHaveAttribute('href', '/account/mailbox')
    expect(within(dialog).getByRole('link', { name: businessMailbox })).toHaveAttribute('href', '/administration/advanced/mail')
    expect(dialog).not.toHaveTextContent(/<\/?(mailbox|businessMailbox|integrations)>/)
  })

  it('a seller without the Verwaltung reads the same words, only their own mailbox linked', async () => {
    install({ channels: NOTHING, betriebsAdmin: false })
    const { dialog } = await openDialog()

    expect(within(dialog).getByRole('link', { name: 'Mein Postfach' })).toBeInTheDocument()
    expect(within(dialog).queryByRole('link', { name: 'Verwaltung › Erweitert › Mails an Kontakte' })).toBeNull()
    expect(within(dialog).queryByRole('link', { name: 'Verwaltung › Erweitert › Integrationen' })).toBeNull()
    expect(dialog).toHaveTextContent('unter Verwaltung › Erweitert › Mails an Kontakte und')
    expect(dialog).toHaveTextContent('unter Verwaltung › Erweitert › Integrationen.')
  })
})

describe('DocumentSendDialog — a code the app has no text for (KAN-1026)', () => {
  it('an unknown refusal says the generic sentence, never the missing-key marker', async () => {
    installWith([EMAIL, { ...SMS, refusal: 'a_reason_from_the_future' }])
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByText(i18n.t('salesDocuments.send.channel.sms')))

    expect(await within(dialog).findByText(i18n.t('salesDocuments.send.refusal.generic'))).toBeInTheDocument()
    expect(within(dialog).queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })

  it('an unknown block code says the generic sentence, never the missing-key marker', async () => {
    installWith([{ ...EMAIL, blocked: 'a_block_from_the_future' }, SMS])
    const { user, dialog } = await openDialog()
    await user.click(within(dialog).getByText(i18n.t('salesDocuments.send.channel.email')))

    expect(await within(dialog).findByText(i18n.t('salesDocuments.send.blocked.generic'))).toBeInTheDocument()
    expect(within(dialog).queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })
})
