/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import '../test/texts' // KAN-1114: this file reads texts, so it loads them first
import { afterEach, describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import i18n from '../i18n'
import de from '../i18n/locales/de'
import en from '../i18n/locales/en'
import fr from '../i18n/locales/fr'
import it_ from '../i18n/locales/it'
import { ApiError, NoAnswerError } from '../api/client'
import { apiRefusalText, asksToReload, isStaleVersion, refusalReasonKey, TRANSLATED_REFUSAL_REASONS } from './apiRefusal'
import textParts from '../i18n/textParts.json'
import notARefusalReasons from './notARefusalReasons.json'

// KAN-437 — the one helper every converted screen says an API refusal with.

const t = i18n.t.bind(i18n)
const FALLBACK = 'stockDetail.purchase.error'
const ENGLISH = 'The API said this in English.'

const refusal = (status: number, details: Record<string, unknown> | null = null, code = 'conflict') =>
  new ApiError(status, code, ENGLISH, details)

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('a request nobody answered (KAN-1719)', () => {
  const EARLIER = refusal(409, { idempotencyKey: 'k-1' })

  it('is never said to have failed: a change may be saved, a reading is to be tried again, a second attempt met the first', async () => {
    for (const [language, bundle] of [['de', de], ['fr', fr], ['it', it_], ['en', en]] as const) {
      await i18n.changeLanguage(language)
      expect(apiRefusalText(t, new NoAnswerError(true), FALLBACK)).toBe(bundle.common.noAnswer.write)
      expect(apiRefusalText(t, new NoAnswerError(false), FALLBACK)).toBe(bundle.common.noAnswer.read)
      expect(apiRefusalText(t, EARLIER, FALLBACK)).toBe(bundle.common.noAnswer.earlierAttempt)
    }
  })

  it('is looked at again before the next try, as a stale record is', () => {
    for (const error of [new NoAnswerError(true), new NoAnswerError(false), EARLIER, refusal(409, { currentVersion: 4 })]) {
      expect(asksToReload(error)).toBe(true)
    }
    for (const error of [refusal(409, { reason: 'no_signed_contract' }), refusal(500), new TypeError('Failed to fetch')]) {
      expect(asksToReload(error)).toBe(false)
    }
  })
})

describe('apiRefusalText — the API refusal in the UI language, never its English message', () => {
  it('says a known reason by its key, in the active language', async () => {
    await i18n.changeLanguage('fr')
    expect(apiRefusalText(t, refusal(409, { reason: 'no_signed_contract' }), FALLBACK)).toBe(fr.apiRefusal.reasons.no_signed_contract)
    await i18n.changeLanguage('it')
    expect(apiRefusalText(t, refusal(400, { reason: 'last_manager' }, 'bad_request'), FALLBACK)).toBe(it_.apiRefusal.reasons.last_manager)
  })

  it('names the value a reason carries', async () => {
    await i18n.changeLanguage('fr')
    const text = apiRefusalText(t, refusal(409, { reason: 'vin_already_in_stock', stockNumber: 'S-000042' }), FALLBACK)
    expect(text).toBe(fr.apiRefusal.reasons.vin_already_in_stock.replace('{{stockNumber}}', 'S-000042'))
  })

  // KAN-1587: the contract that holds the car, by its number, or without one when nobody knows it.
  it('names the contract that holds a reserved car', async () => {
    for (const [language, bundle] of [['de', de], ['fr', fr], ['it', it_], ['en', en]] as const) {
      await i18n.changeLanguage(language)
      const say = (reservedByContractNumber: string | null) =>
        apiRefusalText(t, refusal(409, { reason: 'vehicle_reserved', reservedByContractNumber }), FALLBACK)
      const { vehicle_reserved, vehicle_reserved_unnamed } = bundle.apiRefusal.reasons
      expect(say('V-000042')).toBe(vehicle_reserved.replace('{{contractNumber}}', 'V-000042'))
      expect(say(null)).toBe(vehicle_reserved_unnamed)
    }
  })

  // KAN-1005 D2 = A: a payment below the total names what was paid, the total and what is missing, in CHF.
  it('names the amounts of a payment below the total in CHF', async () => {
    await i18n.changeLanguage('de')
    const details = { reason: 'service_stay_payment_below_total', amount: '129.65', total: '129.70', missing: '0.05' }
    expect(apiRefusalText(t, refusal(409, details), FALLBACK)).toBe(
      de.apiRefusal.reasons.service_stay_payment_below_total
        .replace('{{amount}}', "CHF 129.65")
        .replace('{{total}}', "CHF 129.70")
        .replace('{{missing}}', "CHF 0.05"),
    )
  })

  // KAN-509: one configuration, one stock car.
  it('names the stock car that already holds the configuration', async () => {
    await i18n.changeLanguage('it')
    const text = apiRefusalText(t, refusal(409, { reason: 'configuration_held_by_stock_item', stockItemId: 'si-1', stockNumber: 'S-000007' }), FALLBACK)
    expect(text).toBe(it_.apiRefusal.reasons.configuration_held_by_stock_item.replace('{{stockNumber}}', 'S-000007'))
  })

  // KAN-472: the reasons whose sentence names what the refusal carries.
  it('names the containers an offer still misses, by their names in the UI language', async () => {
    await i18n.changeLanguage('it')
    const text = apiRefusalText(t, refusal(409, { reason: 'missing_containers', missingContainers: ['contact', 'trade_in'] }), FALLBACK)
    expect(text).toBe(it_.apiRefusal.reasons.missing_containers.replace('{{containers}}', `${it_.offerContainers.contact}, ${it_.offerContainers.tradeIn}`))
  })

  it('names the do-not-contact contact, the mapping in place, the image limit and the missing settings', async () => {
    await i18n.changeLanguage('fr')
    const r = fr.apiRefusal.reasons
    expect(apiRefusalText(t, refusal(409, { reason: 'contact_do_not_contact', contactNumber: 'K-1001' }), FALLBACK)).toBe(
      r.contact_do_not_contact.replace('{{contactNumber}}', 'K-1001'),
    )
    expect(
      apiRefusalText(t, refusal(409, { reason: 'provider_code_already_mapped', canonicalListCode: 'fuel_type', canonicalValueCode: 'petrol' }), FALLBACK),
    ).toBe(r.provider_code_already_mapped.replace('{{mapping}}', 'fuel_type/petrol'))
    expect(apiRefusalText(t, refusal(409, { reason: 'too_many_images', maxImages: 16 }), FALLBACK)).toBe(r.too_many_images.replace('{{max, number}}', '16'))
    expect(
      apiRefusalText(t, refusal(422, { reason: 'missing_config_fields', missingConfigKeys: ['username', 'notAKnownKey'] }, 'unprocessable_entity'), FALLBACK),
    ).toBe(r.missing_config_fields.replace('{{fields}}', `${fr.integrationEnums.configKey.username}, notAKnownKey`))
    // KAN-741: a sandbox connection to a provider without test access; a provider flipped
    // to «no sandbox» while sandbox connections to it remain, with their count.
    expect(apiRefusalText(t, refusal(422, { reason: 'provider_has_no_sandbox', providerCode: 'autoscout24' }, 'unprocessable_entity'), FALLBACK)).toBe(
      r.provider_has_no_sandbox,
    )
    expect(apiRefusalText(t, refusal(409, { reason: 'provider_sandbox_connections_exist', count: 2 }), FALLBACK)).toBe(
      r.provider_sandbox_connections_exist.replace('{{count, number}}', '2'),
    )
  })

  it("names the access window's days in the user's locale, as calendar days", async () => {
    await i18n.changeLanguage('de')
    const closed = (details: Record<string, unknown>) =>
      apiRefusalText(t, refusal(403, { reason: 'access_window_closed', ...details }, 'forbidden'), FALLBACK)
    const sentence = (window: string) => de.apiRefusal.reasons.access_window_closed.replace('{{window}}', window)
    expect(closed({ validFrom: '2026-11-01', validTo: null })).toBe(sentence(de.apiRefusal.accessWindow.from.replace('{{from}}', '01.11.2026')))
    expect(closed({ validFrom: null, validTo: '2026-10-01' })).toBe(sentence(de.apiRefusal.accessWindow.until.replace('{{to}}', '01.10.2026')))
    expect(closed({ validFrom: '2026-11-01', validTo: '2026-12-31' })).toBe(
      sentence(de.apiRefusal.accessWindow.between.replace('{{from}}', '01.11.2026').replace('{{to}}', '31.12.2026')),
    )
    expect(closed({})).toBe(sentence(de.apiRefusal.accessWindow.none))
    expect(closed({ validFrom: 'not a day', validTo: 42 })).toBe(sentence(de.apiRefusal.accessWindow.none))
    expect(closed({ validFrom: '2026-13-45' })).toBe(sentence(de.apiRefusal.accessWindow.none))
  })

  // KAN-808: the planner's grid and slot length by their minutes, a block note's limit, a
  // setting not set by its label, and the divisor a setting must divide.
  it("names the planner's grid, the slot length, the note's limit, the missing setting and the divisor", async () => {
    await i18n.changeLanguage('fr')
    const r = fr.apiRefusal.reasons
    const say = (status: number, details: Record<string, unknown>) => apiRefusalText(t, refusal(status, details), FALLBACK)
    expect(say(422, { reason: 'planning_time_off_grid', gridMinutes: 15, fields: ['startsAt'] })).toBe(
      r.planning_time_off_grid.replace('{{minutes}}', '15'),
    )
    expect(say(422, { reason: 'planning_slot_length_fixed', slotMinutes: 30 })).toBe(r.planning_slot_length_fixed.replace('{{minutes}}', '30'))
    expect(say(422, { reason: 'planning_note_too_long', maxLength: 200 })).toBe(r.planning_note_too_long.replace('{{maxLength}}', '200'))
    expect(say(409, { reason: 'planning_setting_not_set', setting: 'planning.grid_minutes' })).toBe(
      r.planning_setting_not_set.replace('{{setting}}', fr.settings.keys.planning.grid_minutes.label),
    )
    expect(say(409, { reason: 'planning_setting_not_set', setting: 'planning.slot_minutes' })).toBe(
      r.planning_setting_not_set.replace('{{setting}}', fr.settings.keys.planning.slot_minutes.label),
    )
    expect(say(422, { reason: 'setting_value_not_a_divisor', divides: '60' })).toBe(r.setting_value_not_a_divisor.replace('{{divides}}', '60'))
    // A detail the API did not send reads as a dash, never as the placeholder.
    expect(say(422, { reason: 'planning_time_off_grid' })).toBe(r.planning_time_off_grid.replace('{{minutes}}', '—'))
  })

  // KAN-963 PR 13: raised through `_refuse(…)`, pinned in tests/refusal_reason_value_sites.json.
  it('says an article named both to add and to remove as an alternative', async () => {
    await i18n.changeLanguage('de')
    expect(apiRefusalText(t, refusal(422, { reason: 'parts_alternative_add_and_remove', field: 'removeAlternativeIds.0' }), FALLBACK)).toBe(
      de.apiRefusal.reasons.parts_alternative_add_and_remove,
    )
  })

  // KAN-963: Parts' field rules — the latest day, the decimals kept, the quantity asked about.
  it("names the latest day, the decimals and the quantity of Parts' field rules", async () => {
    await i18n.changeLanguage('de')
    const r = de.apiRefusal.reasons
    const say = (status: number, details: Record<string, unknown>) => apiRefusalText(t, refusal(status, details), FALLBACK)
    expect(say(422, { reason: 'parts_date_too_far_ahead', field: 'expectedOn', latest: '2027-01-03', daysAhead: 30 })).toBe(
      r.parts_date_too_far_ahead.replace('{{latest}}', '03.01.2027'),
    )
    expect(say(422, { reason: 'parts_price_too_precise', field: 'price', decimals: 4 })).toBe(
      r.parts_price_too_precise.replace('{{decimals}}', '4'),
    )
    expect(say(422, { reason: 'parts_quantity_too_precise', field: 'quantity', decimals: 3 })).toBe(
      r.parts_quantity_too_precise.replace('{{decimals}}', '3'),
    )
    expect(say(409, { reason: 'parts_quantity_far_above', quantity: '40', measure: '10', factor: '3', figures: {} })).toBe(
      r.parts_quantity_far_above.replace('{{quantity}}', '40'),
    )
    // A detail the API did not send reads as a dash, never as the placeholder.
    for (const reason of ['parts_date_too_far_ahead', 'parts_price_too_precise', 'parts_quantity_too_precise', 'parts_quantity_far_above'] as const) {
      const text = say(reason === 'parts_quantity_far_above' ? 409 : 422, { reason })
      expect(text).not.toContain('{{')
      expect(text).toContain('—')
    }
  })

  it('names how many articles hold a fraction when a unit is to take whole numbers only (KAN-1018)', async () => {
    await i18n.changeLanguage('it')
    const text = apiRefusalText(t, refusal(409, { reason: 'parts_unit_fractions_held', field: 'takesDecimals', articles: 3 }), FALLBACK)
    expect(text).toBe(it_.apiRefusal.reasons.parts_unit_fractions_held.replace('{{articles}}', '3'))
    expect(text).toMatch(/^3 /)
  })

  it('names both settings of a «multiple of» refusal by their labels (KAN-840)', async () => {
    await i18n.changeLanguage('fr')
    const r = fr.apiRefusal.reasons
    const slot = fr.settings.keys.planning.slot_minutes.label
    const grid = fr.settings.keys.planning.grid_minutes.label
    const say = (details: Record<string, unknown>) => apiRefusalText(t, refusal(422, details), FALLBACK)
    const details = { setting: 'planning.slot_minutes', multipleOf: 'planning.grid_minutes', locationId: null }
    expect(say({ reason: 'setting_not_a_multiple_of_setting', ...details })).toBe(
      r.setting_not_a_multiple_of_setting.replaceAll('{{setting}}', slot).replaceAll('{{multipleOf}}', grid),
    )
    expect(say({ reason: 'setting_no_longer_divides_setting', ...details })).toBe(
      r.setting_no_longer_divides_setting.replaceAll('{{setting}}', slot).replaceAll('{{multipleOf}}', grid),
    )
    for (const reason of ['setting_not_a_multiple_of_setting', 'setting_no_longer_divides_setting']) {
      const said = say({ reason, ...details })
      expect(said).toContain(slot)
      expect(said).toContain(grid)
      expect(said).not.toContain('—')
    }
  })

  it('says a stale If-Match 409 as such, before any reason', () => {
    expect(apiRefusalText(t, refusal(409, { currentVersion: 4, reason: 'contract_not_pending' }), FALLBACK)).toBe(de.apiRefusal.staleVersion)
  })

  it('says a 403, a 404 and a schema 422 without a reason by their status', async () => {
    await i18n.changeLanguage('it')
    expect(apiRefusalText(t, refusal(403, null, 'forbidden'), FALLBACK)).toBe(it_.apiRefusal.forbidden)
    expect(apiRefusalText(t, refusal(404, null, 'not_found'), FALLBACK)).toBe(it_.apiRefusal.notFound)
    expect(apiRefusalText(t, refusal(422, { errors: [{ loc: ['body', 'x'] }] }, 'unprocessable_entity'), FALLBACK)).toBe(it_.apiRefusal.invalid)
  })

  // The review of KAN-437: a business rule refused without a reason is a
  // 400 or 422 too (the last usable phone, a closed accounting period, a
  // passkey that does not verify) — never "check your entries", always the
  // screen's own wording for what failed.
  it("says a business rule's 400 or 422 without a reason with the screen's own key", async () => {
    await i18n.changeLanguage('it')
    expect(apiRefusalText(t, refusal(400, null, 'bad_request'), FALLBACK)).toBe(it_.stockDetail.purchase.error)
    expect(apiRefusalText(t, refusal(422, null, 'unprocessable_entity'), FALLBACK)).toBe(it_.stockDetail.purchase.error)
    expect(apiRefusalText(t, refusal(422, { location: 'body' }, 'unprocessable_entity'), FALLBACK)).toBe(it_.stockDetail.purchase.error)
  })

  it("falls back to the screen's own key for an unknown reason, any other status and an error that is not the API's", () => {
    expect(apiRefusalText(t, refusal(409, { reason: 'not_a_reason_the_bundles_know' }), FALLBACK)).toBe(de.stockDetail.purchase.error)
    expect(apiRefusalText(t, refusal(503, null, 'unavailable'), FALLBACK)).toBe(de.stockDetail.purchase.error)
    expect(apiRefusalText(t, new Error(ENGLISH), FALLBACK)).toBe(de.stockDetail.purchase.error)
    expect(apiRefusalText(t, 'boom', FALLBACK)).toBe(de.stockDetail.purchase.error)
  })

  it("says a response without the API's error body as a failed request (KAN-271)", () => {
    expect(apiRefusalText(t, refusal(504, null, 'unknown_error'), FALLBACK)).toBe(de.common.requestFailed)
  })

  it("never returns the API's message, whatever the refusal", () => {
    for (const status of [400, 401, 403, 404, 409, 422, 500, 503]) {
      for (const details of [null, { reason: 'x' }, { reason: 'credit_block' }, { currentVersion: 1 }]) {
        expect(apiRefusalText(t, refusal(status, details), FALLBACK)).not.toContain(ENGLISH)
      }
    }
  })
})

// KAN-473: only a stale If-Match 409 offers a reload; a business rule's 409
// (a phone already on the contact) is not fixed by one.
describe('isStaleVersion', () => {
  it('is a 409 naming the current version, and nothing else', () => {
    expect(isStaleVersion(refusal(409, { currentVersion: 4, ifMatchVersion: 3 }))).toBe(true)
    expect(isStaleVersion(refusal(409, { reason: 'phone_already_on_contact' }))).toBe(false)
    expect(isStaleVersion(refusal(409, null))).toBe(false)
    expect(isStaleVersion(refusal(400, { currentVersion: 4 }))).toBe(false)
    expect(isStaleVersion(new Error('409'))).toBe(false)
  })
})

describe('the reason table', () => {
  const bundles: Record<string, Record<string, unknown>> = { de, en, fr, it: it_ }
  const lookup = (bundle: Record<string, unknown>, key: string): unknown =>
    key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], bundle)

  it('names a key that exists in all four bundles for every reason', () => {
    const missing: string[] = []
    for (const reason of TRANSLATED_REFUSAL_REASONS) {
      const key = refusalReasonKey(reason)!
      for (const [lang, bundle] of Object.entries(bundles)) {
        if (typeof lookup(bundle, key) !== 'string') missing.push(`${lang}: ${reason} → ${key}`)
      }
    }
    expect(missing).toEqual([])
  })

  // KAN-1068: this table is start-up code, so every text it names is fetched before the first paint.
  // A key in a screen's namespace would pull that whole namespace into `core` (ADR-305); a reason's
  // text lives in apiRefusal's own shards (ADR-203) or another namespace already in core.
  it('names only keys of namespaces in core (KAN-1068)', () => {
    const core = new Set<string>(textParts.core)
    const outside = TRANSLATED_REFUSAL_REASONS.map((reason) => `${reason} → ${refusalReasonKey(reason)}`).filter(
      (entry) => !core.has(entry.split(' → ')[1].split('.')[0]),
    )
    expect(outside).toEqual([])
  })

  it('knows no reason by inheritance (toString, constructor)', () => {
    expect(refusalReasonKey('toString')).toBeNull()
    expect(refusalReasonKey('constructor')).toBeNull()
  })

  // A reason the API starts raising without a sentence here would still read
  // as the screen's translated generic — never English — but the user would
  // lose what went wrong. The scan reads every literal `"reason": "…"` the
  // backend puts in a refusal's details (and the module constants passed as
  // one), so a new reason ships with its four sentences. The same literal
  // also names why a session ended or a login failed in an auth event's
  // details, and why a contract confirmation was logged — never a refusal
  // body, so never on screen; and a refusal no SPA request can reach (a path
  // only a seed or another context's call takes). Those are listed by name,
  // with where each is raised, in notARefusalReasons.json.
  //
  // KAN-679: a backend-only change never runs this file (scripts/dev/check
  // picks the frontend lane by a frontend/ diff), so
  // tests/test_frontend_knows_backend_refusals.py runs the same scan in the
  // backend lane. It reads the same JSON list, and the reason names straight
  // from REASON_KEYS' source — the test below keeps that reading faithful.
  const NOT_A_REFUSAL = new Set(Object.keys(notARefusalReasons))
  // The literal forms a raised reason takes; the backend-lane twin reads the same three.
  const REASON_LITERALS = [
    /"reason":\s*"([a-z0-9_]+)"/g,
    /^(?:REFUSAL_REASON|COLLEAGUE_CANNOT_ACT_THERE)\s*=\s*"([a-z0-9_]+)"/gm,
    /reason: str = "([a-z0-9_]+)"/g,
  ]
  // KAN-796 — a reason raised through a named constant (`"reason": RECIPIENT_REFUSED`)
  // resolves to the raising module's own string constant of that name, else to every
  // module's (an imported constant). The twin reads with the same two patterns.
  const REASON_CONSTANT_USE = /"reason":\s*([A-Z][A-Z0-9_]*)(?![\w.])/g
  const REASON_CONSTANT_DEFINITION = /^([A-Z][A-Z0-9_]*)(?::[^=\n]*)?\s*=\s*"([a-z0-9_]+)"/gm
  const raisedIn = (sources: string[]): Set<string> => {
    const raised = new Set<string>()
    const everywhere = new Map<string, Set<string>>()
    for (const source of sources)
      for (const [, name, value] of source.matchAll(REASON_CONSTANT_DEFINITION)) {
        if (!everywhere.has(name)) everywhere.set(name, new Set())
        everywhere.get(name)?.add(value)
      }
    for (const source of sources) {
      for (const pattern of REASON_LITERALS) for (const m of source.matchAll(pattern)) raised.add(m[1])
      const own = new Map([...source.matchAll(REASON_CONSTANT_DEFINITION)].map((m) => [m[1], m[2]] as const))
      for (const [, name] of source.matchAll(REASON_CONSTANT_USE)) {
        const values = own.has(name) ? [own.get(name) as string] : [...(everywhere.get(name) ?? [])]
        expect(values, `the reason constant ${name} names no module-level string this scan can read`).not.toEqual([])
        for (const value of values) raised.add(value)
      }
    }
    return raised
  }
  // KAN-801 — a reason raised as an expression is read by tests/refusal_reason_values.py
  // (an AST: a helper's callers, a local, a hinted attribute) and pinned, site by site, in
  // tests/refusal_reason_value_sites.json, which the backend lane keeps equal to app/.
  // This file reads that list's values, so removing a sentence here fails here too.
  const reasonsRaisedAsValues = (): string[] => {
    const file = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..', '..', 'tests', 'refusal_reason_value_sites.json')
    const { sites } = JSON.parse(readFileSync(file, 'utf-8')) as { sites: Record<string, { kind: string; values?: string[] }> }
    const kinds = new Set(Object.values(sites).map((entry) => entry.kind))
    expect([...kinds].filter((kind) => !['refusal', 'problem', 'notARefusal'].includes(kind))).toEqual([])
    return Object.values(sites).flatMap((entry) => (entry.kind === 'refusal' ? (entry.values ?? []) : []))
  }
  it('resolves a reason raised through a named constant, with the same patterns as its twin (KAN-796)', () => {
    const twin = readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..', '..', 'tests', 'test_frontend_knows_backend_refusals.py'), 'utf-8')
    const declared = (name: string) => twin.match(new RegExp(`^${name} = re\\.compile\\(r'(.*)'(, re\\.MULTILINE)?\\)$`, 'm'))
    expect(declared('_REASON_CONSTANT_USE')?.[1]).toBe(REASON_CONSTANT_USE.source)
    expect(declared('_REASON_CONSTANT_USE')?.[2]).toBeUndefined()
    expect(declared('_REASON_CONSTANT_DEFINITION')?.[1]).toBe(REASON_CONSTANT_DEFINITION.source)
    expect(declared('_REASON_CONSTANT_DEFINITION')?.[2]).toBe(', re.MULTILINE')
    expect(REASON_CONSTANT_DEFINITION.flags).toContain('m')
    const raised = raisedIn([
      'KAN_796_PROBE = "kan_796_probe"\nIMPORTED: Final = "kan_796_imported"\nraise ConflictError("x", details={"reason": KAN_796_PROBE})\n',
      'raise ConflictError("x", details={"reason": IMPORTED, "other": Model.reason})\n',
    ])
    expect([...raised].sort()).toEqual(['kan_796_imported', 'kan_796_probe'])
  })
  // KAN-732: the flags too — a pattern without `re.MULTILINE` (or `m`) quietly misses the
  // `REFUSAL_REASON = "…"` form, whose `^` would then match the file's start only.
  it('scans app/ for the same literal forms, with the same flags, as its backend-lane twin (KAN-679, KAN-732)', () => {
    const twin = readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..', '..', 'tests', 'test_frontend_knows_backend_refusals.py'), 'utf-8')
    const declared = [...twin.matchAll(/^\s*re\.compile\(r'(.*)'(, re\.MULTILINE)?\),$/gm)].map((m) => ({
      source: m[1],
      multiline: m[2] !== undefined,
    }))
    expect(declared).toEqual(REASON_LITERALS.map((pattern) => ({ source: pattern.source, multiline: pattern.flags.includes('m') })))
    // matchAll needs `g`; the twin's findall has no such flag.
    expect(REASON_LITERALS.filter((pattern) => !pattern.flags.includes('g'))).toEqual([])
  })
  it("lists REASON_KEYS' reasons where the backend-lane twin reads them (KAN-679)", () => {
    const here = dirname(fileURLToPath(import.meta.url))
    const source = readFileSync(join(here, 'apiRefusal.ts'), 'utf-8')
    const table = source.match(/^const REASON_KEYS: Record<string, string> = \{\n([\s\S]*?)^\}\n/m)?.[1] ?? ''
    expect(table).toContain('...WORKTIME_REFUSAL_REASONS,')
    const worktime = readFileSync(join(here, 'apiRefusalWorktime.ts'), 'utf-8')
    const named = [...`${table}${worktime}`.matchAll(/^\s*([a-z0-9_]+):|^\s*'([a-z0-9_]+)',?$/gm)].map((m) => m[1] ?? m[2])
    expect(named.length).toBeGreaterThan(0)
    expect([...named].sort()).toEqual([...TRANSLATED_REFUSAL_REASONS].sort())
  })
  it('translates every literal reason the API raises', () => {
    const appRoot = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..', '..', 'app')
    const sources: string[] = []
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir)) {
        const full = join(dir, entry)
        if (statSync(full).isDirectory()) walk(full)
        else if (entry.endsWith('.py')) sources.push(readFileSync(full, 'utf-8'))
      }
    }
    walk(appRoot)
    const raised = raisedIn(sources)
    // KAN-801: the reasons raised as a value (`_refuse(reason, …)`, `refusal.code`, an
    // f-string over an enum), as the backend-lane twin reads and pins them.
    for (const reason of reasonsRaisedAsValues()) raised.add(reason)
    expect(raised).toContain('logo_png_damaged')
    expect(raised).toContain('export_requested')
    // KAN-796: the send route's reasons are raised through named constants.
    expect(raised).toContain('recipient_refused')
    expect(raised).toContain('document_has_no_contact')
    // The scan read the backend: these are raised today.
    expect(raised).toContain('no_signed_contract')
    expect(raised).toContain('contract_not_pending')
    expect(raised).toContain('last_manager')
    for (const reason of NOT_A_REFUSAL) expect(raised, `${reason} is no longer raised — drop it from the list`).toContain(reason)
    expect([...raised].filter((reason) => !NOT_A_REFUSAL.has(reason) && refusalReasonKey(reason) === null).sort()).toEqual([])
  })
})

// The blocking-condition banner says the API's German-only sentence from its
// marketplace field (KAN-437); a field the API starts naming without a
// sentence there would read as the generic one. The scan keeps the two lists
// together.
// KAN-1320: every inventory module that builds a listing check or a blocking condition, keyword
// or positional — the pattern the backend-lane twin (`_CHECK_CALL`) reads with. A call whose field
// is not a literal cannot be read, so it fails the scan (`self.field`, the derivation, excepted).
// KAN-1320: a constructor bound to another name cannot be read: it fails the scan (`_CHECK_ALIAS`).
const CHECK_ALIAS = /(?:\bimport\b[^\n]*\b(?:BlockingCondition|ListingCheck|Check)\s+as\b|=\s*(?:BlockingCondition|ListingCheck|Check)\s*$)/gm
const CHECK_CALL = /(?<![\w])(?<!class )(?:BlockingCondition|ListingCheck|Check)(?:\.model_(?:validate|construct))?\(\s*(?:field\s*=\s*)?(?:"([^"]*)"|([^\s,)][^,)]*))/g

function listingCheckFields(sources: string[]): { named: string[]; unreadable: string[] } {
  const named: string[] = []
  const unreadable: string[] = []
  for (const source of sources) {
    for (const match of source.matchAll(CHECK_CALL)) {
      if (match[1] !== undefined) named.push(match[1])
      else if (match[2] !== undefined && match[2].trim() !== 'self.field') unreadable.push(match[0].trim())
    }
    for (const match of source.matchAll(CHECK_ALIAS)) unreadable.push(`alias ${match[0].trim()}`)
  }
  return { named, unreadable }
}

function unlabelledFields(named: string[], banner: string): string[] {
  const known = banner.match(/const BLOCKING_FIELDS = new Set\(\[([^\]]*)\]\)/)?.[1] ?? ''
  expect(known, 'blockingConditionText.ts declares BLOCKING_FIELDS as this test reads it').not.toBe('')
  const missing = named.filter((field) => !known.includes(`'${field}'`)).map((field) => `BLOCKING_FIELDS: ${field}`)
  for (const field of named) {
    for (const [lang, bundle] of Object.entries({ de, en, fr, it: it_ })) {
      const sentence = (bundle.stockDetail.publishing.blockingCondition as Record<string, string>)[field]
      if (typeof sentence !== 'string') missing.push(`${lang} sentence: ${field}`)
      // KAN-1265 PR 2: the car page's open points name each field on a chip, in the board's words.
      const label = (bundle.stockDetail.openPoints.notPublished.field as Record<string, string>)[field]
      if (typeof label !== 'string') missing.push(`${lang} chip label: ${field}`)
    }
  }
  return [...new Set(missing)].sort()
}

// The blocking-condition banner says the API's German-only sentence from its
// marketplace field (KAN-437); a field the API starts naming without a
// sentence there would read as the generic one. The scan keeps the two lists
// together.
describe('the blocking-condition banner knows every field the API names', () => {
  const here = dirname(fileURLToPath(import.meta.url))
  // KAN-1265 PR 2: the list moved out of BlockingConditionBanner.tsx; the banner and the car
  // page's open points both read it here.
  const banner = readFileSync(join(here, '..', 'modules', 'stock', 'components', 'stock-detail', 'blockingConditionText.ts'), 'utf-8')

  it('has a sentence and a chip label for each field any inventory module names a condition by', () => {
    const sources: string[] = []
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir)) {
        const full = join(dir, entry)
        if (statSync(full).isDirectory()) walk(full)
        else if (entry.endsWith('.py')) sources.push(readFileSync(full, 'utf-8'))
      }
    }
    walk(join(here, '..', '..', '..', '..', '..', 'app', 'inventory'))
    const { named, unreadable } = listingCheckFields(sources)
    expect(unreadable).toEqual([])
    // KAN-1320: the marketplace's identity checks and the website's own, built positionally elsewhere.
    for (const field of ['Bilder', 'Energieetikette', 'Marke', 'Typ', 'VehicleType', 'Lagerstatus', 'publishingProfile']) {
      expect(named).toContain(field)
    }
    expect(unlabelledFields(named, banner)).toEqual([])
  })

  it('KAN-1320: a positional or unknown field fails the scan, a field in a variable cannot be read', () => {
    const source = [
      'checks = [Check("Kan1320Positional", "x", met=False), BlockingCondition(field="Kan1320Keyword", message="y")]',
      "other = Check(field_name, 'z', met=True)",
      'qualified = listing_conditions.Check("Kan1320Qualified", "q", met=False)',
      'built = BlockingCondition.model_validate(payload)',
      'chip = ListingCheck(field="Kan1320Chip", met=True)',
      'C = Check',
      'class Check(BaseModel):',
      'return BlockingCondition(field=self.field, message=self.message)',
    ].join('\n')
    const { named, unreadable } = listingCheckFields([source])
    expect(named).toEqual(['Kan1320Positional', 'Kan1320Keyword', 'Kan1320Qualified', 'Kan1320Chip'])
    expect(unreadable).toEqual(['Check(field_name', 'BlockingCondition.model_validate(payload', 'alias = Check'])
    const missing = unlabelledFields(named, banner)
    expect(missing).toContain('BLOCKING_FIELDS: Kan1320Positional')
    expect(missing).toContain('de chip label: Kan1320Keyword')
  })

  it('reads with the same pattern as its backend-lane twin', () => {
    const twin = readFileSync(join(here, '..', '..', '..', '..', '..', 'tests', 'test_frontend_knows_backend_refusals.py'), 'utf-8')
    const pattern = twin.match(/_CHECK_CALL = re\.compile\(\s*r'([^']+)'\s*\)/)?.[1]
    expect(pattern).toBe(CHECK_CALL.source)
    const alias = twin.match(/_CHECK_ALIAS = re\.compile\(\s*r'([^']+)',/)?.[1]
    expect(alias).toBe(CHECK_ALIAS.source)
  })
})
