// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent, { type UserEvent } from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { BETRIEBS_ADMIN_SESSION, installFakeBackend, status, unansweredFakeRequests } from '../../../../test/fakeBackend'
import type { EquipmentRead } from '../../../../api/types'
import { PublishingTab } from './PublishingTab'

// KAN-506 — every request a test starts is answered while its screen is
// still there. Two tests here end with a listing-text save at the server
// (the last one, and the slow third save of "an earlier save landing");
// when the file's last test did, the save settled after vitest had torn
// jsdom down, the save queue's state update read `window`, and the whole
// run exited 1 with every test green (1 run in 3). So each test waits for
// its saves, then unmounts — a draft still waiting is saved then — and
// waits for that save too, before the shared cleanup runs.
const answered = async () => {
  await waitFor(() => expect(unansweredFakeRequests()).toEqual([]))
  // The client and the save queue finish on the answer's own promise
  // chain; one task later they are done.
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
}
afterEach(async () => {
  await answered()
  cleanup()
  await answered()
})

// KAN-152 item 3 — the equipment card reads the generated EquipmentRead
// (the endpoint now declares its response_model), never a hand-written
// interface. This pins that the card still renders what the API returns.

/** KAN-1330: «Foto hinzufügen» asks for the picture's address in a dialog; `url` is typed, or the one it offers is sent. */
const addPhotoByUrl = async (user: UserEvent, url?: string) => {
  await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.media.addPhoto') }))
  const dialog = await screen.findByRole('dialog', { name: i18n.t('stockDetail.publishing.media.addPhoto') })
  if (url !== undefined) await user.type(within(dialog).getByRole('textbox'), url)
  await user.click(within(dialog).getByRole('button', { name: i18n.t('stockDetail.publishing.media.addDialog.submit') }))
}

const EQUIPMENT: EquipmentRead = {
  ausstattungCodes: ['A1'],
  extras: ['Anhängerkupplung'],
  eigenschaften: ['Nichtraucher'],
  providerAusstattung: { de: 'Navigationssystem' },
}

describe('PublishingTab — equipment card', () => {
  it('renders the three equipment lists the API returns', async () => {
    installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    expect(await screen.findByText(i18n.t('stockDetail.publishing.equipment.title'))).toBeInTheDocument()
    expect(screen.getByText('A1')).toBeInTheDocument()
    expect(screen.getByText('Anhängerkupplung')).toBeInTheDocument()
    expect(screen.getByText('Nichtraucher')).toBeInTheDocument()
  })
})

describe('PublishingTab — one Idempotency-Key per photo added (KAN-266)', () => {
  it('the same photo added twice in a row is two submissions, each under its own key', async () => {
    // A successful add retires its key: the second, identical request is a
    // new photo, never a replay of the first answer that adds nothing.
    const user = userEvent.setup()
    const media: { id: string; url: string; position: number }[] = []
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => media },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items\/st-1\/media$/,
        handler: (req) => {
          const row = { id: `m-${media.length + 1}`, url: (req.body as { url: string }).url, position: media.length + 1 }
          media.push(row)
          return { __status: 201, body: row }
        },
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const keys = () => backend.callsTo(/\/media$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))

    await addPhotoByUrl(user, 'https://cdn.example.ch/1.jpg')
    await waitFor(() => expect(keys()).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await addPhotoByUrl(user, 'https://cdn.example.ch/1.jpg')
    await waitFor(() => expect(keys()).toHaveLength(2))

    expect(keys()[0]).toBeTruthy()
    expect(keys()[1]).toBeTruthy()
    expect(keys()[1]).not.toBe(keys()[0])
  })
})

describe('PublishingTab — «Foto hinzufügen» asks in a dialog of the app (KAN-1330)', () => {
  it('without an address nothing is sent and the field says so; «Abbrechen» drops what was typed', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await addPhotoByUrl(user, '  ')
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(i18n.t('stockDetail.publishing.media.addDialog.urlRequired'))).toBeInTheDocument()
    expect(backend.callsTo(/\/media$/, 'POST')).toHaveLength(0)

    await user.type(within(dialog).getByRole('textbox'), 'https://cdn.example.ch/1.jpg')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.publishing.media.addPhoto') }))
    expect(within(await screen.findByRole('dialog')).getByRole('textbox')).toHaveValue('')
    expect(backend.callsTo(/\/media$/, 'POST')).toHaveLength(0)
  })
})

describe('PublishingTab — one Idempotency-Key per channel write (KAN-266)', () => {
  it('publish, unpublish and publish again are three submissions, each under its own key', async () => {
    // A successful publish or unpublish retires the channel's key, so a later
    // identical request is a new submission, never a replay that writes nothing.
    const user = userEvent.setup()
    let state: 'not_published' | 'published' = 'not_published'
    const publishing = () => ({
      id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state, transmissionStatus: 'not_sent',
      lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null,
      bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
      pdfDocumentRef: null, version: 1, blockingConditions: [],
    })
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: publishing },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24\/publish$/,
        handler: () => {
          state = 'published'
          return publishing()
        },
      },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24\/unpublish$/,
        handler: () => {
          state = 'not_published'
          return publishing()
        },
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const keys = () =>
      backend.calls
        .filter((call) => call.method === 'POST' && /\/publishing\/autoscout24\/(un)?publish$/.test(call.pathname))
        .map((call) => call.headers.get('Idempotency-Key'))
    const publishButton = () =>
      screen.findByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) })

    await user.click(await publishButton())
    await waitFor(() => expect(keys()).toHaveLength(1))
    await user.click(
      await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.unpublish', { channel: 'AutoScout24' }) }),
    )
    await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.unpublishConfirmSubmit') }))
    await waitFor(() => expect(keys()).toHaveLength(2))
    await user.click(await publishButton())
    await waitFor(() => expect(keys()).toHaveLength(3))

    const [first, unpublish, again] = keys()
    expect(first).toBeTruthy()
    expect(unpublish).toBeTruthy()
    expect(again).toBeTruthy()
    expect(new Set([first, unpublish, again]).size).toBe(3)
  })

  it('a second identical publish after a successful one is a new submission, not a replay', async () => {
    // The listing still reads unpublished (say the transmission was refused):
    // the same publish again must reach the server, so it needs a new key.
    const user = userEvent.setup()
    const publishing = () => ({
      id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state: 'not_published', transmissionStatus: 'failed',
      lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null,
      bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
      pdfDocumentRef: null, version: 1, blockingConditions: [],
    })
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: publishing },
      { method: 'POST', match: /\/publishing\/autoscout24\/publish$/, handler: publishing },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const keys = () => backend.callsTo(/\/publish$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    const publish = async () =>
      user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) }))

    await publish()
    await waitFor(() => expect(keys()).toHaveLength(1))
    await publish()
    await waitFor(() => expect(keys()).toHaveLength(2))

    expect(keys()[0]).toBeTruthy()
    expect(keys()[1]).toBeTruthy()
    expect(keys()[1]).not.toBe(keys()[0])
  })
})

describe('PublishingTab — one Idempotency-Key per photo reorder (KAN-266)', () => {
  it('the same reorder sent again after a successful one is a new submission', async () => {
    // The server answers with the order it keeps (here: unchanged), so the
    // same move is sent twice; the second must not replay the first answer.
    const user = userEvent.setup()
    const media = [
      { id: 'm-1', url: 'https://cdn.example.ch/1.jpg', position: 1 },
      { id: 'm-2', url: 'https://cdn.example.ch/2.jpg', position: 2 },
    ]
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => media },
      { method: 'POST', match: /^\/inventory\/stock-items\/st-1\/media\/reorder$/, handler: () => media },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const keys = () => backend.callsTo(/\/media\/reorder$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    const moveFirstRight = async () =>
      user.click((await screen.findAllByRole('button', { name: i18n.t('stockDetail.publishing.media.moveRight') }))[0])

    await moveFirstRight()
    await waitFor(() => expect(keys()).toHaveLength(1))
    await moveFirstRight()
    await waitFor(() => expect(keys()).toHaveLength(2))

    const calls = backend.callsTo(/\/media\/reorder$/, 'POST')
    expect(calls[1].body).toEqual(calls[0].body)
    expect(keys()[0]).toBeTruthy()
    expect(keys()[1]).toBeTruthy()
    expect(keys()[1]).not.toBe(keys()[0])
  })
})

describe('PublishingTab — a failed save says so and keeps its key (KAN-272)', () => {
  const refusal = (message: string) => status(503, { error: { code: 'unavailable', message, details: null } })
  // A dropped connection: no API message, so the action's translated fallback.
  const dropped = () => Promise.reject(new TypeError('Failed to fetch'))
  const publishingRow = (state: 'not_published' | 'published') => ({
    id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state, transmissionStatus: 'transmitted',
    lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null,
    bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
    pdfDocumentRef: null, version: 1, blockingConditions: [],
  })
  const media = [
    { id: 'm-1', url: 'https://cdn.example.ch/1.jpg', position: 1 },
    { id: 'm-2', url: 'https://cdn.example.ch/2.jpg', position: 2 },
  ]
  /** The first request fails with `failure()`; every later one gets `ok()`. */
  const failOnce = (failure: () => unknown, ok: () => unknown) => {
    let failed = false
    return () => {
      if (failed) return ok()
      failed = true
      return failure()
    }
  }
  const keys = (backend: ReturnType<typeof installFakeBackend>, pattern: RegExp) =>
    backend.callsTo(pattern, 'POST').map((call) => call.headers.get('Idempotency-Key'))

  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  it('a refused publish is said on the card in the UI language, and the retry reuses the key', async () => {
    const user = userEvent.setup()
    let state: 'not_published' | 'published' = 'not_published'
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /\/publishing\/autoscout24$/, handler: () => publishingRow(state) },
      {
        method: 'POST',
        match: /\/publishing\/autoscout24\/publish$/,
        handler: failOnce(() => refusal('Marketplace unavailable'), () => {
          state = 'published'
          return publishingRow(state)
        }),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const publish = async () =>
      user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) }))

    await publish()
    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('stockDetail.publishing.publishError'))

    await publish()
    await waitFor(() => expect(keys(backend, /\/publish$/)).toHaveLength(2))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())

    const [failedKey, retryKey] = keys(backend, /\/publish$/)
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })

  it('a failed unpublish keeps the confirmation open with a translated message, and the retry reuses the key', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    let state: 'not_published' | 'published' = 'published'
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /\/publishing\/autoscout24$/, handler: () => publishingRow(state) },
      {
        method: 'POST',
        match: /\/publishing\/autoscout24\/unpublish$/,
        handler: failOnce(dropped, () => {
          state = 'not_published'
          return publishingRow(state)
        }),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="fr-CH" />)

    await user.click(
      await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.unpublish', { channel: 'AutoScout24' }) }),
    )
    const confirm = await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.unpublishConfirmSubmit') })
    await user.click(confirm)

    const dialog = await screen.findByRole('dialog')
    expect((await within(dialog).findByRole('alert')).textContent).toBe(i18n.t('stockDetail.publishing.unpublishError'))

    await user.click(within(dialog).getByRole('button', { name: i18n.t('stockDetail.publishing.unpublishConfirmSubmit') }))
    await waitFor(() => expect(keys(backend, /\/unpublish$/)).toHaveLength(2))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    const [failedKey, retryKey] = keys(backend, /\/unpublish$/)
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })

  // KAN-735 (Anto, 2026-11-15): the marketplace still shows the car while its
  // connection is off — the refusal says so and names the way out, where the
  // dealer acted, and the listing stays published.
  it.each([
    ['de', 'Verwaltung › Erweitert › Integrationen'],
    ['fr', 'Administration › Avancé › Intégrations'],
    ['it', 'Amministrazione › Avanzate › Integrazioni'],
    ['en', 'Administration › Advanced › Integrations'],
  ])('says an unpublish refused while the connection is off, in %s, inside the confirmation', async (lng, wayOut) => {
    await i18n.changeLanguage(lng)
    const user = userEvent.setup()
    installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /\/publishing\/autoscout24$/, handler: () => publishingRow('published') },
      {
        method: 'POST',
        match: /\/publishing\/autoscout24\/unpublish$/,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'The autoscout24 connection is switched off: the marketplace still shows this listing.',
              details: { reason: 'marketplace_connection_disabled', channel: 'autoscout24' },
            },
          }),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await user.click(
      await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.unpublish', { channel: 'AutoScout24' }) }),
    )
    await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.unpublishConfirmSubmit') }))

    const dialog = await screen.findByRole('dialog')
    const text = (await within(dialog).findByRole('alert')).textContent ?? ''
    expect(text).toBe(i18n.t('apiRefusal.reasons.marketplace_connection_disabled', { channel: 'AutoScout24' }))
    expect(text).toContain('AutoScout24')
    expect(text).toContain(wayOut)
    expect(text).not.toContain('{{')
    expect(screen.queryByText(/switched off: the marketplace/)).not.toBeInTheDocument()
  })

  it('a failed photo add says so, offers the same URL again, and the retry reuses the key', async () => {
    const user = userEvent.setup()
    const rows: { id: string; url: string; position: number }[] = []
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => rows },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items\/st-1\/media$/,
        handler: failOnce(() => refusal('Photo store unavailable'), () => {
          const row = { id: 'm-1', url: 'https://cdn.example.ch/1.jpg', position: 1 }
          rows.push(row)
          return status(201, row)
        }),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await addPhotoByUrl(user, 'https://cdn.example.ch/1.jpg')
    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('stockDetail.publishing.media.addError'))

    // The dialog offers the URL typed before; sent unchanged it is the same request.
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await addPhotoByUrl(user)
    await waitFor(() => expect(keys(backend, /\/media$/)).toHaveLength(2))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())

    expect(backend.callsTo(/\/media$/, 'POST')[1].body).toEqual({ url: 'https://cdn.example.ch/1.jpg' })
    const [failedKey, retryKey] = keys(backend, /\/media$/)
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })

  it('a failed photo removal shows a translated message', async () => {
    await i18n.changeLanguage('it')
    const user = userEvent.setup()
    installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => media },
      { method: 'DELETE', match: /^\/inventory\/stock-items\/st-1\/media\/m-1$/, handler: dropped },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="it-CH" />)

    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockDetail.publishing.media.remove') }))[0])
    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('stockDetail.publishing.media.removeError'))
  })

  it('a failed reorder says so, and the same move sent again reuses the key', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => media },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items\/st-1\/media\/reorder$/,
        handler: failOnce(dropped, () => media),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const moveFirstRight = async () =>
      user.click((await screen.findAllByRole('button', { name: i18n.t('stockDetail.publishing.media.moveRight') }))[0])

    await moveFirstRight()
    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('stockDetail.publishing.media.reorderError'))

    await moveFirstRight()
    await waitFor(() => expect(keys(backend, /\/media\/reorder$/)).toHaveLength(2))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())

    const [failedKey, retryKey] = keys(backend, /\/media\/reorder$/)
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })
})

describe('PublishingTab — listing text sends If-Match (KAN-396)', () => {
  const row = (version: number, zusatztitel: string | null) => ({
    id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state: 'not_published', transmissionStatus: 'not_sent',
    lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel,
    bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
    pdfDocumentRef: null, version, blockingConditions: [],
  })

  it('each save carries the version the previous save returned', async () => {
    const user = userEvent.setup()
    let current = row(4, null)
    // The first save is held at the server until the test releases it, so
    // the second is queued behind it (KAN-396) — never sent with version 4.
    let releaseFirst: () => void = () => {}
    const firstHeld = new Promise<void>((resolve) => {
      releaseFirst = resolve
    })
    let patches = 0
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: () => current },
      {
        method: 'PATCH',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: async (req) => {
          patches += 1
          if (patches === 1) await firstHeld
          const sent = Number(req.headers.get('If-Match'))
          if (sent !== current.version) return status(409, { error: { code: 'conflict', message: 'stale', details: null } })
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const title = await screen.findByLabelText(i18n.t('stockDetail.publishing.fields.zusatztitel'))
    const remarks = screen.getByLabelText(i18n.t('stockDetail.publishing.fields.bemerkungen'))
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'GET').length).toBeGreaterThan(0))

    // Two fields, each left (KAN-425 saves on leaving a field): two saves.
    await user.type(title, 'A')
    await user.type(remarks, 'B')
    await user.tab()
    // The second waits in the queue while the first is at the server.
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    releaseFirst()

    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(2))
    const sent = backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH').map((call) => call.headers.get('If-Match'))
    expect(sent).toEqual(['4', '5'])
    await waitFor(() => expect(current.version).toBe(6))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('a stale version says someone else changed the text', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: () => row(1, null) },
      {
        method: 'PATCH',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'stale', details: null } }),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    await user.type(await screen.findByLabelText(i18n.t('stockDetail.publishing.fields.zusatztitel')), 'A')
    await user.tab()
    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('stockDetail.publishing.listingTextConflict'))
  })
})

describe('PublishingTab — listing text keeps a local draft (KAN-425)', () => {
  const row = (version: number, texts: Partial<Record<'zusatztitel' | 'bemerkungen', string | null>> = {}) => ({
    id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state: 'not_published', transmissionStatus: 'not_sent',
    lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null,
    bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
    pdfDocumentRef: null, version, blockingConditions: [], ...texts,
  })
  const label = (field: string) => i18n.t(`stockDetail.publishing.fields.${field}`)

  const backendFor = (initial: ReturnType<typeof row>) => {
    let current = initial
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: () => current },
      {
        method: 'PATCH',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: async (req) => {
          // A slow server: every keystroke lands before the first save returns.
          await new Promise((resolve) => setTimeout(resolve, 50))
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
    ])
    return backend
  }

  it('a word typed quickly is saved whole, in one save, and the field keeps every character', async () => {
    const user = userEvent.setup()
    const backend = backendFor(row(1))
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const field = await screen.findByLabelText(label('zusatztitel'))
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'GET').length).toBeGreaterThan(0))

    await user.type(field, 'Sportwagen')

    expect(field).toHaveValue('Sportwagen')
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    const [save] = backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')
    expect(save.body).toEqual({ zusatztitel: 'Sportwagen' })
    await waitFor(() => expect(field).toHaveValue('Sportwagen'))
    // Nothing else is queued behind it.
    await new Promise((resolve) => setTimeout(resolve, 700))
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1)
  })

  it("the fields appear only once the channel's row has loaded, so no first keystroke is lost", async () => {
    // Seen in the running app: typed while the row was still loading, the
    // first character was dropped when the row arrived.
    const user = userEvent.setup()
    let current = row(1)
    let rowLoaded: () => void = () => {}
    const rowArrives = new Promise<void>((resolve) => {
      rowLoaded = resolve
    })
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      {
        method: 'GET',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: async () => {
          await rowArrives
          return current
        },
      },
      {
        method: 'PATCH',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: (req) => {
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    expect(await screen.findByText(i18n.t('stockDetail.publishing.equipment.title'))).toBeInTheDocument()
    expect(screen.queryByLabelText(label('zusatztitel'))).not.toBeInTheDocument()

    rowLoaded()
    const field = await screen.findByLabelText(label('zusatztitel'))
    await user.type(field, 'Scheckheftgepflegt')
    await user.tab()

    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')[0].body).toEqual({ zusatztitel: 'Scheckheftgepflegt' })
  })

  it('each of the four fields is named by its label', async () => {
    backendFor(row(1, { bemerkungen: 'Scheckheftgepflegt' }))
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    for (const name of ['zusatztitel', 'bemerkungen', 'zustandsbeschreibung', 'haendlerbemerkungen']) {
      expect(await screen.findByLabelText(label(name))).toBeInTheDocument()
    }
    await waitFor(() => expect(screen.getByLabelText(label('bemerkungen'))).toHaveValue('Scheckheftgepflegt'))
  })

  it("a newer server copy shows while nothing is being typed, and the next edit builds on it", async () => {
    // Someone else saved; a refetch brings their text. The field must show
    // it — an edit on top of the old text, sent with the refreshed version,
    // would overwrite theirs without a conflict.
    const user = userEvent.setup()
    let current = row(1, { zusatztitel: 'Alt' })
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: () => current },
      {
        method: 'PATCH',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: (req) => {
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
    ])
    const { queryClient } = renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const field = await screen.findByLabelText(label('zusatztitel'))
    await waitFor(() => expect(field).toHaveValue('Alt'))

    current = row(2, { zusatztitel: 'Von B' })
    await act(() => queryClient.invalidateQueries({ queryKey: ['stock-item', 'st-1', 'publishing', 'autoscout24'] }))
    await waitFor(() => expect(field).toHaveValue('Von B'))

    await user.type(field, '!')
    await user.tab()
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    const [save] = backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')
    expect(save.body).toEqual({ zusatztitel: 'Von B!' })
    expect(save.headers.get('If-Match')).toBe('2')
  })

  it("an earlier save landing while a newer one is out never puts older text back", async () => {
    // A slow server: "Sport" is saved, then "Sportwagen" while the first is
    // still out. The first save's answer must not turn the field back into
    // "Sport", or the next edit would build on it and lose "wagen".
    const user = userEvent.setup()
    let current = row(1)
    let releaseFirst: () => void = () => {}
    const firstHeld = new Promise<void>((resolve) => {
      releaseFirst = resolve
    })
    let patches = 0
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: () => current },
      {
        method: 'PATCH',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: async (req) => {
          patches += 1
          // The first is held until released; every later one takes a while
          // too, so the first one's answer shows before the second lands.
          if (patches === 1) await firstHeld
          else await new Promise((resolve) => setTimeout(resolve, 200))
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    const field = await screen.findByLabelText(label('zusatztitel'))

    await user.type(field, 'Sport')
    await user.tab()
    await user.type(field, 'wagen')
    await user.tab()
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    releaseFirst()
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(2))
    // While "Sportwagen" is at the server, the field keeps it.
    expect(field).toHaveValue('Sportwagen')
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(field).toHaveValue('Sportwagen')
    await waitFor(() => expect(current.zusatztitel).toBe('Sportwagen'))
    expect(field).toHaveValue('Sportwagen')

    await user.type(field, 'X')
    await user.tab()
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(3))
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH').map((call) => call.body)).toEqual([
      { zusatztitel: 'Sport' },
      { zusatztitel: 'Sportwagen' },
      { zusatztitel: 'SportwagenX' },
    ])
  })

  it("a channel whose texts cannot be loaded says so instead of waiting forever", async () => {
    installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      {
        method: 'GET',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: () => status(503, { error: { code: 'unavailable', message: 'down', details: null } }),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    expect(await screen.findByText(i18n.t('stockDetail.publishing.listingTextLoadError'))).toBeInTheDocument()
    expect(screen.queryByLabelText(label('zusatztitel'))).not.toBeInTheDocument()
  })
  // KAN-949: the two tests that switched to Carmarket here («a refused save on one channel
  // keeps the draft being typed on another», «a draft still waiting when the channel changes is
  // saved to the channel it was typed for») went with the channel selector: AutoScout24 is the
  // one marketplace, so the tab has no second channel to switch to.
})

// KAN-430 hid the writes from a role that may not publish; KAN-511 pins it
// on the component itself, and the read-only Händlerbemerkungen keep the
// hint that they are internal.
describe('PublishingTab — read-only for a role that may not publish (canPublish={false})', () => {
  const READ_ONLY_ROW = {
    id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state: 'not_published', transmissionStatus: 'not_sent',
    lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: 'Top gepflegt',
    bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: 'Kunde Meier fragt nach', youtubeUrl: null,
    pdfDocumentRef: null, version: 1, blockingConditions: [],
  }

  const install = () =>
    installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [{ id: 'm-1', stockItemId: 'st-1', url: 'https://cdn.example.ch/1.jpg', position: 1 }] },
      {
        method: 'GET',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/(\w+)$/,
        handler: (req) => ({ ...READ_ONLY_ROW, channel: req.pathname.split('/').pop() }),
      },
    ])

  it('shows the texts and the photos, and offers no publishing, no editing and no photo change', async () => {
    install()
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" canPublish={false} />)

    expect(await screen.findByText('Top gepflegt')).toBeInTheDocument()
    expect(screen.getByText('Kunde Meier fragt nach')).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) }),
    ).not.toBeInTheDocument()
    expect(await screen.findByText(i18n.t('stockDetail.publishing.media.mainImage'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.publishing.media.addPhoto') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.publishing.media.remove') })).not.toBeInTheDocument()
  })

  it('says the Händlerbemerkungen are internal, as their input does', async () => {
    install()
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" canPublish={false} />)

    const label = await screen.findByText(i18n.t('stockDetail.publishing.fields.haendlerbemerkungen'))
    const row = label.parentElement as HTMLElement
    expect(within(row).getByRole('img', { name: i18n.t('common.fieldHintIcon') })).toBeInTheDocument()
    expect(within(row).getByText(i18n.t('stockDetail.publishing.haendlerbemerkungenHint'))).toBeInTheDocument()
    // Only the internal field carries the hint.
    expect(screen.getAllByRole('img', { name: i18n.t('common.fieldHintIcon') })).toHaveLength(1)
  })

  it('offers no «Text vorschlagen»', async () => {
    install()
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" canPublish={false} />)
    expect(await screen.findByText('Top gepflegt')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.publishing.suggestion.open') })).not.toBeInTheDocument()
  })
})

describe('PublishingTab — «Text vorschlagen» (KAN-227)', () => {
  const row = (version: number) => ({
    id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state: 'not_published', transmissionStatus: 'not_sent',
    lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null,
    bemerkungen: null as string | null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
    pdfDocumentRef: null, version, blockingConditions: [],
  })
  const t = (key: string) => i18n.t(`stockDetail.publishing.suggestion.${key}`)

  const backendFor = (suggestion: () => unknown, bemerkungen: string | null = null, betriebsAdmin = false) => {
    let current = { ...row(1), bemerkungen }
    return installFakeBackend([
      ...(betriebsAdmin ? [BETRIEBS_ADMIN_SESSION] : []),
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: () => current },
      {
        method: 'PATCH',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: (req) => {
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
      { method: 'POST', match: /^\/inventory\/stock-items\/st-1\/listing-text-suggestions$/, handler: suggestion },
    ])
  }

  it('the suggestion is edited in the dialog and saved into the description only when taken', async () => {
    const user = userEvent.setup()
    const backend = backendFor(() => ({ text: 'Gepflegter Kombi.', language: 'de', promptAdapted: false, providerName: 'OpenAI' }))
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await user.click(await screen.findByRole('button', { name: t('open') }))
    await user.click(await screen.findByRole('button', { name: t('generate') }))
    const draft = await screen.findByRole('textbox', { name: (n) => n.startsWith(t('draft')) })
    expect(draft).toHaveValue('Gepflegter Kombi.')
    expect(backend.callsTo(/listing-text-suggestions$/, 'POST')[0].body).toEqual({ language: 'de' })
    // Nothing is written until the user takes it.
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(0)

    await user.type(draft, ' Ab MFK.')
    await user.click(screen.getByRole('button', { name: t('take') }))

    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')[0].body).toEqual({ bemerkungen: 'Gepflegter Kombi. Ab MFK.' })
    await waitFor(() =>
      expect(screen.getByLabelText(i18n.t('stockDetail.publishing.fields.bemerkungen'))).toHaveValue('Gepflegter Kombi. Ab MFK.'),
    )
  })

  it('a description with text already is replaced only after the user confirms', async () => {
    const user = userEvent.setup()
    const backend = backendFor(
      () => ({ text: 'Gepflegter Kombi.', language: 'de', promptAdapted: false, providerName: 'OpenAI' }),
      'Unser eigener Text.',
    )
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)
    await screen.findByDisplayValue('Unser eigener Text.')

    await user.click(screen.getByRole('button', { name: t('open') }))
    await user.click(await screen.findByRole('button', { name: t('generate') }))
    await screen.findByRole('textbox', { name: (n) => n.startsWith(t('draft')) })
    await user.click(screen.getByRole('button', { name: t('take') }))

    // Asked first; «Nicht ersetzen» writes nothing and keeps the suggestion.
    expect(await screen.findByText(t('replaceBody'))).toBeInTheDocument()
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: t('replaceCancel') }))
    expect(screen.queryByText(t('replaceBody'))).not.toBeInTheDocument()
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(0)
    expect(screen.getByLabelText(i18n.t('stockDetail.publishing.fields.bemerkungen'))).toHaveValue('Unser eigener Text.')

    await user.click(screen.getByRole('button', { name: t('take') }))
    await user.click(await screen.findByRole('button', { name: t('replaceConfirm') }))
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')[0].body).toEqual({ bemerkungen: 'Gepflegter Kombi.' })
  })

  it('a suggestion over the 4000 characters shows its count and is never cut: taking over waits until it fits', async () => {
    const user = userEvent.setup()
    const long = 'A'.repeat(4001)
    const backend = backendFor(() => ({ text: long, language: 'de', promptAdapted: false, providerName: 'OpenAI' }))
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await user.click(await screen.findByRole('button', { name: t('open') }))
    await user.click(await screen.findByRole('button', { name: t('generate') }))
    const draft = await screen.findByRole('textbox', { name: (n) => n.startsWith(t('draft')) })

    expect(draft).toHaveValue(long)
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText(i18n.t('stockDetail.publishing.suggestion.tooLong', { count: 4000 }))).toBeInTheDocument()
    expect(within(dialog).getByText(/4.?001 \/ 4.?000/)).toBeInTheDocument()
    // KAN-847: «Übernehmen» is never greyed out; taken while too long, it takes nothing.
    await user.click(screen.getByRole('button', { name: t('take') }))
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(0)
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    await user.type(draft, '{Backspace}')
    await user.click(screen.getByRole('button', { name: t('take') }))
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(1))
    expect((backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')[0].body as { bemerkungen: string }).bemerkungen).toHaveLength(4000)
  })

  // KAN-847 — an emptied draft is said on «Übernehmen», which takes nothing.
  it('taking an emptied suggestion says it is empty and writes nothing', async () => {
    const user = userEvent.setup()
    const backend = backendFor(() => ({ text: 'Kurz.', language: 'de', promptAdapted: false, providerName: 'OpenAI' }))
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await user.click(await screen.findByRole('button', { name: t('open') }))
    await user.click(await screen.findByRole('button', { name: t('generate') }))
    const draft = await screen.findByRole('textbox', { name: (n) => n.startsWith(t('draft')) })
    await user.clear(draft)
    await user.click(screen.getByRole('button', { name: t('take') }))

    expect(await screen.findByText(t('missingDraft'))).toBeInTheDocument()
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(0)
  })

  it('without an AI provider it says so in the UI language and links the integrations', async () => {
    const user = userEvent.setup()
    const backend = backendFor(
      () => status(409, { error: { code: 'conflict', message: 'No AI provider is connected.', details: { reason: 'ai_not_connected' } } }),
      null,
      true,
    )
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await user.click(await screen.findByRole('button', { name: t('open') }))
    await user.click(await screen.findByRole('button', { name: t('generate') }))

    expect(await screen.findByText(i18n.t('apiRefusal.reasons.ai_not_connected'))).toBeInTheDocument()
    expect(screen.getByRole('link', { name: t('connect') })).toHaveAttribute('href', '/administration/advanced/integrations')
    expect(backend.callsTo(/\/publishing\/autoscout24$/, 'PATCH')).toHaveLength(0)
  })

  // KAN-987 (Anto, 2026-12-15, option B): «Integrationen» is Verwaltung's — without the Betriebs-Admin
  // flag the refusal is said and no link is rendered.
  it('without an AI provider and without the Betriebs-Admin flag it says so, with no link into Verwaltung', async () => {
    const user = userEvent.setup()
    backendFor(() =>
      status(409, { error: { code: 'conflict', message: 'No AI provider is connected.', details: { reason: 'ai_not_connected' } } }),
    )
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    await user.click(await screen.findByRole('button', { name: t('open') }))
    await user.click(await screen.findByRole('button', { name: t('generate') }))

    expect(await screen.findByText(i18n.t('apiRefusal.reasons.ai_not_connected'))).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: t('connect') })).not.toBeInTheDocument()
  })
})

describe('PublishingTab — each channel is blocked by its own conditions (KAN-925)', () => {
  it('a motorcycle blocks AutoScout24 only, and the banner says why in the UI language', async () => {
    const row = (channel: string, blockingConditions: { field: string; message: string }[]) => ({
      id: `pub-${channel}`, stockItemId: 'st-1', channel, state: 'not_published', transmissionStatus: 'not_sent',
      lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null,
      bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
      pdfDocumentRef: null, version: 1, blockingConditions,
    })
    installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      {
        method: 'GET',
        match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/,
        handler: () => row('autoscout24', [{ field: 'VehicleType', message: 'Dieser Marktplatz nimmt diese Fahrzeugart nicht an.' }]),
      },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    const publishTo = (channel: string) =>
      screen.findByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel }) })
    await waitFor(async () => expect(await publishTo('AutoScout24')).toBeDisabled())
    expect(await screen.findByText(i18n.t('stockDetail.publishing.blockingCondition.VehicleType'), { exact: false })).toBeTruthy()
    expect(i18n.t('stockDetail.publishing.blockingCondition.VehicleType')).toMatch(/MotoScout24/)
  })
})

describe('PublishingTab — AutoScout24 is the one marketplace (KAN-949)', () => {
  it('shows no Carmarket or Autolina card, no channel selector, and asks the API for no other channel', async () => {
    const row = {
      id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state: 'not_published', transmissionStatus: 'not_sent',
      lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null,
      bemerkungen: null, zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null,
      pdfDocumentRef: null, version: 1, blockingConditions: [],
    }
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items\/st-1\/equipment$/, handler: () => EQUIPMENT },
      { match: /^\/inventory\/stock-items\/st-1\/media$/, handler: () => [] },
      { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/publishing\/autoscout24$/, handler: () => row },
    ])
    renderWithProviders(<PublishingTab stockItemId="st-1" locale="de-CH" />)

    expect(
      await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) }),
    ).toBeInTheDocument()
    expect(await screen.findByLabelText(i18n.t('stockDetail.publishing.fields.zusatztitel'))).toBeInTheDocument()
    expect(screen.queryByText(/Carmarket|Autolina/)).not.toBeInTheDocument()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    expect(backend.callsTo(/\/publishing\/(carmarket|autolina)$/)).toHaveLength(0)
  })
})
