import type { TFunction, i18n as I18n } from 'i18next'
import type { StaffChangeRead } from '../../../../api/types'
import { formatIban } from '../../businessOptions'
import { formatCurrencyChf, formatDateOnly, formatDateTime } from '../../../../shared/format'
import { settingLabel } from '../settings/settingValue'

type Change = StaffChangeRead['changes'][number]
type Show = (value: string, locale: string) => string | null

const asWritten: Show = (value) => value
const chf: Show = (value) => formatCurrencyChf(Number(value))
const iban: Show = (value) => formatIban(value)
const day: Show = (value, locale) => formatDateOnly(value, locale)
// A time of day only: another record's field of the same name may hold an instant.
const timeOfDay: Show = (value) => (/^\d{2}:\d{2}$/.test(value) ? value : null)
const stamp: Show = (value, locale) => formatDateTime(value, locale)

/**
 * How a changed field's value reads. A field that is not here is named without its values: the audit log
 * keeps a code there («logo_left», «technician»), and a code is never shown to a user. A switch needs no
 * entry — its value is a boolean.
 */
const SHOWN: Record<string, Show> = {
  ...Object.fromEntries(
    [
      'accountHolder', 'accountingSystem', 'addressCanton', 'addressCountry', 'addressHouseNumber', 'addressLocality',
      'addressPostalCode', 'addressStreet', 'agbUrl', 'astraOperatorNumber', 'bankName', 'bic', 'body', 'brandPrimaryColor',
      'brandSecondaryColor', 'cashRounding', 'commercialRegisterOffice', 'contactPerson', 'countedTimeFactor',
      'creditorReferencePrefix', 'currency', 'defaultPaymentTermsDays', 'department', 'email', 'employeeNumber',
      'financingEffectiveRatePct', 'financingNominalRatePct', 'financingProvider', 'financingTermMonths', 'firstName',
      'headerNoteDe', 'headerNoteEn', 'headerNoteFr', 'headerNoteIt', 'hrNumber', 'label', 'lastName', 'lastValue', 'leadEmail',
      'legalName', 'letterheadAddressOverride', 'mandant', 'markupPercent', 'name', 'pattern', 'phone', 'rank', 'reason',
      'salesAdvisorCode', 'sessionAbsoluteHours', 'sessionIdleMinutes', 'startValue', 'templateName', 'title', 'tradeName', 'uid', 'vatNumber',
      'vatRate', 'website', 'websiteDomain',
    ].map((field) => [field, asWritten]),
  ),
  amount: chf,
  deliveryFeeChf: chf,
  financingDownPaymentChf: chf,
  financingResidualValueChf: chf,
  iban,
  qrIban: iban,
  endsOn: day,
  startsOn: day,
  validFrom: day,
  validTo: day,
  startsAt: timeOfDay,
  endsAt: timeOfDay,
  frozenAt: stamp,
  withdrawnAt: stamp,
}

/** What was changed, by its name: the record's own, or in the user's language where the log keeps a code. */
export function staffChangeSubject(t: TFunction, entry: StaffChangeRead): string {
  if (entry.subjectCode) {
    return entry.area === 'settings' ? settingLabel(t, entry.subjectCode) : t(`numberRanges.documentType.${entry.subjectCode}`)
  }
  return entry.subject ?? '—'
}

function valueText(t: TFunction, i18n: I18n, entry: StaffChangeRead, change: Change, value: Change['after'], locale: string): string | null {
  if (value === null || value === '') return t('staffChanges.value.none')
  if (typeof value === 'boolean') return t(value ? 'staffChanges.value.yes' : 'staffChanges.value.no')
  if (entry.area === 'settings' && change.field === 'value') {
    const option = `settings.keys.${entry.subjectCode}.options.${value}`
    return i18n.exists(option) ? t(option) : value
  }
  return SHOWN[change.field]?.(value, locale) ?? null
}

const fieldLabel = (t: TFunction, i18n: I18n, field: string) =>
  t(i18n.exists(`staffChanges.fields.${field}`) ? `staffChanges.fields.${field}` : 'staffChanges.fields.other')

/**
 * What a write did, field by field: «Telefon: +41 … → +41 …». Something entered says what it holds,
 * something removed what it held — there a field without a value that reads is left out, not named.
 */
export function staffChangeTexts(t: TFunction, i18n: I18n, entry: StaffChangeRead, locale: string): string[] {
  const texts = entry.changes.flatMap((change) => {
    const field = fieldLabel(t, i18n, change.field)
    const before = change.hasValues ? valueText(t, i18n, entry, change, change.before, locale) : null
    const after = change.hasValues ? valueText(t, i18n, entry, change, change.after, locale) : null
    if (entry.kind !== 'changed') {
      const value = entry.kind === 'created' ? after : before
      const said = entry.kind === 'created' ? change.after : change.before
      return value === null || said === null || said === '' ? [] : [t('staffChanges.change.entered', { field, after: value })]
    }
    return [before === null || after === null ? field : t('staffChanges.change.changed', { field, before, after })]
  })
  return [...new Set(texts)]
}
