import { afterEach, describe, expect, it } from 'vitest'
import { endTheSessionOfRequests } from '../api/client'
import { setSignedInUser } from '../auth/signedInUser'
import { installFakeBackend } from '../test/fakeBackend'
import { rememberOpened } from './recentRecords'

// KAN-1645: records are noted one after the other, each a read and then a write. The session changing between the
// two must neither stop the notes that follow nor put one user's record into the next one's list.

function install() {
  let answer = () => {}
  const waits = new Promise<void>((resolve) => { answer = resolve })
  let first = true
  const backend = installFakeBackend([
    {
      method: 'GET',
      match: /^\/me\/preferences\/recent:contact$/,
      handler: async () => {
        if (first) {
          first = false
          await waits
        }
        return { payload: {} }
      },
    },
    { method: 'PUT', match: /^\/me\/preferences\/recent:contact$/, handler: ({ body }) => ({ payload: body }) },
  ])
  const noted = () => backend.callsTo(/recent:contact$/, 'PUT').map((call) => (call.body as { items: { id: string }[] }).items[0].id)
  return { answer, noted }
}

afterEach(() => setSignedInUser(null))

describe('the records opened last across a change of session (KAN-1645)', () => {
  it('a switch of the Betrieb while a record is being noted: it and the next one are noted', async () => {
    const { answer, noted } = install()
    setSignedInUser('anna')
    const before = rememberOpened({ entity: 'contact', id: 'c-1' }, 'nord')
    await Promise.resolve()
    endTheSessionOfRequests()
    const after = rememberOpened({ entity: 'contact', id: 'c-2' }, 'sued')
    answer()
    await Promise.all([before, after])
    expect(noted()).toEqual(['c-1', 'c-2'])
  })

  it("another person signing in meanwhile: the first one's record is not put into their list", async () => {
    const { answer, noted } = install()
    setSignedInUser('anna')
    const annas = rememberOpened({ entity: 'contact', id: 'c-1' }, 'nord')
    await Promise.resolve()
    endTheSessionOfRequests()
    setSignedInUser('beat')
    const beats = rememberOpened({ entity: 'contact', id: 'c-2' }, 'nord')
    answer()
    await Promise.all([annas, beats])
    expect(noted()).toEqual(['c-2'])
  })
})
