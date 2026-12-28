import type { TFunction } from 'i18next'
import i18n, { toSwissLocale, type SupportedLanguage } from '../i18n'
import { checklistItemTitle, settingLabel } from './checklistItem'
import { formatCurrencyChf, formatDate, formatDateOnly } from './format'

/**
 * The values a refusal's sentence names (`apiRefusal.ts`'s `REASON_PARAMS`), each in the UI
 * language — split from `apiRefusal.ts` along this seam (KAN-1006 PR-2; the source-file size
 * ratchet). The table of reasons and the one helper that says them stay there.
 */

type Details = Record<string, unknown>

function orderNumbersText(value: unknown): string {
  return Array.isArray(value) && value.length > 0 ? value.map(String).join(', ') : '—'
}

// The few reasons whose sentence names a value the refusal carries — said
// in the UI language too (a container's name, a date in the user's locale).
export const REASON_PARAMS: Record<string, (details: Details, t: TFunction) => Record<string, unknown>> = {
  access_window_closed: (d, t) => ({ window: accessWindowText(d, t) }),
  configuration_held_by_stock_item: (d) => ({ stockNumber: String(d.stockNumber ?? '—') }),
  // KAN-808: the planner's grid, a slot's length and a block note's limit, as the API names them;
  // a setting not set, by its label.
  planning_time_off_grid: (d) => ({ minutes: String(d.gridMinutes ?? '—') }),
  planning_slot_length_fixed: (d) => ({ minutes: String(d.slotMinutes ?? '—') }),
  planning_note_too_long: (d) => ({ maxLength: String(d.maxLength ?? '—') }),
  // KAN-814 part 3: the order of the other clock a correction would overlap.
  service_order_clock_overlap: (d) => ({ orderNumber: String(d.orderNumber ?? '—') }),
  service_order_billing_invoiced: (d) => ({ version: String(d.version ?? '—') }),
  // KAN-1005 D2 = A: what was paid, what the orders cost, what is missing — in CHF.
  service_stay_payment_below_total: (d) => ({
    amount: chfText(d.amount),
    total: chfText(d.total),
    missing: chfText(d.missing),
  }),
  planning_setting_not_set: (d, t) => ({ setting: settingLabel(t, String(d.setting ?? '')) }),
  setting_value_not_a_divisor: (d) => ({ divides: String(d.divides ?? '—') }),
  // KAN-808: the two settings of a multiple, by their labels.
  setting_not_a_multiple_of_setting: (d, t) => ({
    setting: settingLabel(t, String(d.setting ?? '')),
    multipleOf: settingLabel(t, String(d.multipleOf ?? '')),
  }),
  setting_no_longer_divides_setting: (d, t) => ({
    setting: settingLabel(t, String(d.setting ?? '')),
    multipleOf: settingLabel(t, String(d.multipleOf ?? '')),
  }),
  // KAN-856: the date of the end a withdrawn agreed rate would leave ending nothing.
  labour_rate_agreement_end_follows: (d) => ({ date: isoDayText(d.endValidFrom) }),
  // KAN-214 (FR-A-26): the checklist item that blocks the action, by its name.
  setup_checklist_item_missing: (d, t) => ({ item: checklistItemTitle(t, String(d.item ?? '')) }),
  // KAN-1328: the most a discount may be, in its own unit.
  discount_exceeds_price: (d) => ({ maximum: d.discountType === 'percent' ? `${String(d.maximum ?? '—')} %` : chfText(d.maximum) }),
  // KAN-1667: how many packages the «Schnellwahl» holds.
  service_quick_choice_too_many: (d) => ({ maximum: String(d.maximum ?? '—') }),
  credit_block: (d) => ({ reason: String(d.creditBlockReason ?? '—') }),
  // KAN-1376: the deposit and what limits it; nothing to pay (no price yet) limits it to CHF 0.
  deposit_above_payable: (d) => ({ depositAmount: chfText(d.depositAmount), payable: chfText(d.payable ?? '0') }),
  deposit_below_signed: (d) => ({ signedAmount: chfText(d.signedAmount) }),
  deposit_due_date_past: (d) => ({ date: isoDayText(d.dueDate) }),
  // KAN-810: a blocked contact's reason, named on the refusal (Contacts FR-21).
  service_order_contact_blocked: (d) => ({ reason: String(d.blockedReason ?? '—') }),
  // KAN-813: a text's limit, as the API names it.
  service_stay_text_too_long: (d) => ({ maxLength: String(d.maxLength ?? '—') }),
  // KAN-817: the orders that hold the car or are not ready, by their numbers.
  service_stay_order_not_ready_for_billing: (d) => ({ orderNumbers: orderNumbersText(d.orderNumbers) }),
  service_stay_held_by_other_order: (d) => ({ orderNumbers: orderNumbersText(d.orderNumbers) }),
  // KAN-935: the orders that keep a VIN from being corrected; the VIN a correction left unfinished.
  service_order_vin_correction_ready_for_billing: (d) => ({ orderNumbers: orderNumbersText(d.orderNumbers) }),
  service_order_vin_correction_orders_together: (d) => ({ orderNumbers: orderNumbersText(d.orderNumbers) }),
  service_order_vin_correction_other_make: (d) => ({ orderNumbers: orderNumbersText(d.orderNumbers) }),
  configuration_vin_correction_unfinished: (d) => ({ vin: String(d.vin ?? '—') }),
  // KAN-811: the people clocked on the job, named before a change (ruling 49, check 6).
  service_order_job_clocked_confirm: (d) => ({
    names: Array.isArray(d.people) ? d.people.map((p) => String((p as { label?: unknown }).label ?? '—')).join(', ') : '—',
  }),
  // KAN-963: the latest day a date may lie on, the decimals a figure keeps, the quantity asked about.
  parts_date_too_far_ahead: (d) => ({ latest: isoDayText(d.latest) }),
  parts_price_too_precise: (d) => ({ decimals: String(d.decimals ?? '—') }),
  parts_quantity_too_precise: (d) => ({ decimals: String(d.decimals ?? '—') }),
  parts_quantity_far_above: (d) => ({ quantity: String(d.quantity ?? '—') }),
  // KAN-963: the article the number or the manufacturer's number belongs to already.
  parts_article_number_taken: (d) => ({ number: String(d.number ?? '—') }),
  parts_article_double: (d) => ({ number: String(d.number ?? '—'), name: String(d.name ?? '') }),
  parts_target_below_minimum: (d) => ({ target: String(d.target ?? '—'), minimum: String(d.minimum ?? '—') }),
  parts_unit_fractions_held: (d) => ({ articles: String(d.articles ?? '—') }),
  parts_article_merge_units_differ: (d) => ({ unit: String(d.unit ?? '—'), otherUnit: String(d.otherUnit ?? '—') }),
  // KAN-539: the instant of the first request, as a day in the user's locale.
  invoice_already_requested: (d) => ({ date: instantDayText(d.invoiceRequestedAt) }),
  // KAN-1566: since when the trade-in is noted.
  trade_in_already_received: (d) => ({ date: instantDayText(d.tradeInReceivedAt) }),
  contact_do_not_contact: (d) => ({ contactNumber: String(d.contactNumber ?? '—') }),
  // KAN-680: the surviving record's VIN, where the entry is edited instead.
  vehicle_merged_party_row: (d) => ({ vin: String(d.mergedIntoVehicleVin ?? '—') }),
  // KAN-552: the provider's own reason, as delivered (ADR-044).
  provider_cannot_value: (d) => ({ message: typeof d.providerMessage === 'string' ? d.providerMessage : '—' }),
  // KAN-146: the contract whose invoice request keeps the purchase booked.
  purchase_storno_invoice_requested: (d) => ({ contractNumber: String(d.contractNumber ?? '—') }),
  // A connection's settings by their labels on the connect form; a key the
  // bundles do not name yet as the API spells it, never the missing-key marker.
  missing_config_fields: (d, t) => ({
    fields: listed(d.missingConfigKeys, (key) =>
      i18n.exists(`integrationEnums.configKey.${key}`) ? t(`integrationEnums.configKey.${key}`) : key,
    ),
  }),
  // KAN-205: the upload's pixel size and the minimum it falls short of.
  logo_dimensions_too_large: (d) => ({ max: typeof d.maxLongEdge === 'number' ? d.maxLongEdge : 10000 }),
  logo_too_many_pixels: (d) => ({
    width: typeof d.width === 'number' ? d.width : '—',
    height: typeof d.height === 'number' ? d.height : '—',
    max: typeof d.maxMegapixels === 'number' ? d.maxMegapixels : 16,
  }),
  logo_too_small: (d) => ({
    width: typeof d.width === 'number' ? d.width : '—',
    height: typeof d.height === 'number' ? d.height : '—',
    min: typeof d.minLongEdge === 'number' ? d.minLongEdge : 600,
  }),
  missing_containers: (d, t) => ({
    containers: Array.isArray(d.missingContainers)
      ? d.missingContainers.map((id) => t(`offerContainers.${id === 'trade_in' ? 'tradeIn' : String(id)}`)).join(', ')
      : '—',
  }),
  offer_has_contract: (d) => ({ contractNumber: String(d.contractNumber ?? '—') }),
  offer_has_contract_record: (d) => ({ contractNumber: String(d.contractNumber ?? '—') }),
  // KAN-741: how many sandbox connections still hold the provider.
  provider_sandbox_connections_exist: (d) => ({ count: typeof d.count === 'number' ? d.count : '—' }),
  provider_code_already_mapped: (d) => ({
    mapping: d.canonicalListCode != null && d.canonicalValueCode != null ? `${String(d.canonicalListCode)}/${String(d.canonicalValueCode)}` : '—',
  }),
  // KAN-208 (A-RULE-4): the tokens at fault, as the text spells them.
  standard_text_placeholder_invalid: (d) => ({ placeholders: placeholderTokens(d.placeholders) }),
  standard_text_placeholder_unresolved: (d) => ({ placeholders: placeholderTokens(d.placeholders) }),
  too_many_images: (d) => ({ max: typeof d.maxImages === 'number' ? d.maxImages : 16 }),
  vin_already_in_stock: (d) => ({ stockNumber: String(d.stockNumber ?? '—') }),
  // KAN-1587: the contract that holds the car, unless its number is not known (i18next's context
  // picks `vehicle_reserved_unnamed`).
  vehicle_reserved: (d) =>
    d.reservedByContractNumber ? { contractNumber: String(d.reservedByContractNumber) } : { context: 'unnamed' },
  // KAN-667: the caller's own Betrieb's stock car that holds the record.
  vin_change_needs_vin_correction: (d) => ({ stockNumber: String(d.stockNumber ?? '—') }),
  vehicle_merge_both_in_stock: (d) => ({
    duplicate: String(d.duplicateStockNumber ?? '—'),
    survivor: String(d.survivorStockNumber ?? '—'),
  }),
  // KAN-557: the vehicle-mdm record that already carries the VIN.
  vin_belongs_to_other_vehicle: (d) => ({ vehicleNumber: String(d.vehicleNumber ?? '—') }),
  // KAN-735: the marketplace, as the Publishing tab names it.
  marketplace_connection_disabled: (d) => ({ channel: MARKETPLACE_LABEL[String(d.channel)] ?? String(d.channel ?? '—') }),
  // KAN-1265 PR 6: the listings the car is on, as the Publikation tab names them (the website's
  // name in the refusal's own namespace: this file is start-up code, KAN-992).
  not_for_listing_while_listed: (d, t) => ({
    channels: Array.isArray(d.channels) && d.channels.length > 0
      ? d.channels.map((c) => (c === 'website' ? t('apiRefusal.channel.website') : MARKETPLACE_LABEL[String(c)] ?? String(c))).join(', ')
      : '—',
  }),
  // KAN-723: the record the car lives on since the merge, and its VIN.
  vin_names_merged_vehicle: (d) => ({ vehicleNumber: String(d.vehicleNumber ?? '—'), vin: String(d.vin ?? '—') }),
  // KAN-583: the future holder in the way — who, in which role, from when
  // (a timestamp, as a day in the user's locale).
  vehicle_party_future_holder: (d, t) => ({
    contact: typeof d.contactName === 'string' && d.contactName ? d.contactName : '—',
    role: typeof d.role === 'string' ? t(`contactEnums.vehiclePartyRole.${d.role}`) : '—',
    date:
      typeof d.effectiveFrom === 'string' && !Number.isNaN(Date.parse(d.effectiveFrom))
        ? formatDate(d.effectiveFrom, toSwissLocale(i18n.language as SupportedLanguage))
        : '—',
  }),
}

// Marketplace names are brands, the same in every language.
const MARKETPLACE_LABEL: Record<string, string> = { autoscout24: 'AutoScout24' }

const placeholderTokens = (value: unknown): string =>
  Array.isArray(value) && value.length > 0
    ? value.map((item) => (item && typeof item === 'object' && 'token' in item && item.token ? `{{${String(item.token)}}}` : '{{ }}')).join(', ')
    : '—'

const listed = (value: unknown, label: (item: string) => string = (item) => item): string =>
  Array.isArray(value) && value.length > 0 ? value.map((item) => label(String(item))).join(', ') : '—'

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/

/** The day of an instant in the user's locale, else '—'. */
function instantDayText(value: unknown): string {
  return typeof value === 'string' && !Number.isNaN(Date.parse(value))
    ? formatDate(value, toSwissLocale(i18n.language as SupportedLanguage))
    : '—'
}

/** An ISO calendar day in the user's locale, else '—' (a refusal never throws on a bad value). */
export function isoDayText(value: unknown): string {
  return typeof value === 'string' && ISO_DAY.test(value) && !Number.isNaN(Date.parse(value))
    ? formatDateOnly(value, toSwissLocale(i18n.language as SupportedLanguage))
    : '—'
}

// KAN-472 — the acceptance's 403 names the user's access window (two
// date-only values, `user.valid_from`/`valid_to`): "from …", "until …" or
// both, each a calendar day in the user's locale.
function accessWindowText(details: Details, t: TFunction): string {
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  // Only a real ISO calendar day is formatted: anything else names no day
  // (and formatDateOnly would throw on it inside the refusal path).
  const day = (value: unknown): string | null =>
    typeof value === 'string' && ISO_DAY.test(value) && !Number.isNaN(Date.parse(value)) ? formatDateOnly(value, locale) : null
  const from = day(details.validFrom)
  const to = day(details.validTo)
  if (from && to) return t('apiRefusal.accessWindow.between', { from, to })
  if (from) return t('apiRefusal.accessWindow.from', { from })
  if (to) return t('apiRefusal.accessWindow.until', { to })
  return t('apiRefusal.accessWindow.none')
}

/** A CHF amount the API sends as a decimal string, as the screen shows money (ADR-076). */
function chfText(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' ? formatCurrencyChf(value) : '—'
}

