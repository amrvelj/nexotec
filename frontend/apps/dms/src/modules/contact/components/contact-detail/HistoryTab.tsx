import { useCallback, useMemo } from 'react'
import { Box, Button, Loader, Stack, Text } from '@mantine/core'
import { History } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { GridFilterPanel, offeredPredicates, slate, type FilterPredicate } from '@nexotec/ui-kit'
import { useAuth } from '../../../../auth/AuthContext'
import { formatCurrencyChf, formatDateOnly, formatDateTime, formatNumber } from '../../../../shared/format'
import type { AuditEventRead } from '../../../../api/types'
import { languageEndonym } from '../../../../i18n/languageEndonyms'
import {
  buildContactHistoryFilterFields,
  contactHistoryActionLabel,
  filterContactHistory,
  SYSTEM_HISTORY_ACTOR,
} from '../../contactOptions'
import { useBrowserTabGrid } from './useBrowserTabGrid'

type Translate = (key: string, options?: Record<string, unknown>) => string

// KAN-336 — each audit action's headline: `contactHistoryActionLabel` (contactOptions.ts, beside
// the filter that offers them).
function actionLabel(action: string, t: Translate): string {
  return contactHistoryActionLabel(t, action)
}

// KAN-336 — contact-level events snapshot snake_case model attributes
// (address_street); contact-channel, vehicle-party and merge events write
// their own camelCase dicts (phoneE164). Both are looked up by the camelCase
// name. A field the Overview tab shows takes the Overview's label; the rest
// have their own key under contactDetail.history.fields.
const OVERVIEW_FIELD_LABEL: Record<string, string> = {
  salutation: 'contactDetail.overview.fields.salutation',
  firstName: 'contactDetail.overview.fields.firstName',
  lastName: 'contactDetail.overview.fields.lastName',
  title: 'contactDetail.overview.fields.title',
  birthDate: 'contactDetail.overview.fields.dateOfBirth',
  nationality: 'contactDetail.overview.fields.nationality',
  gender: 'contactDetail.overview.fields.gender',
  companyName: 'contactDetail.overview.fields.companyName',
  legalForm: 'contactDetail.overview.fields.legalForm',
  taxId: 'contactCreate.fields.uid',
  language: 'contactDetail.overview.fields.correspondenceLanguage',
  lifecycleStatus: 'contactDetail.overview.fields.lifecycleStatus',
  preferredChannel: 'contactDetail.overview.fields.preferredChannel',
  // KAN-1698: audited since then; the source reference has no Overview field,
  // so it takes the contact list's column header.
  marketingConsent: 'contactDetail.overview.fields.marketingConsent',
  source: 'contactDetail.overview.fields.source',
  sourceRef: 'contactsList.columns.sourceRef',
  paymentTerms: 'contactDetail.overview.fields.paymentTerms',
  creditLimit: 'contactDetail.overview.fields.creditLimit',
  iban: 'contactDetail.overview.fields.iban',
  vatRegistered: 'contactDetail.overview.fields.vatRegistered',
  vatStatusConfirmed: 'contactDetail.overview.fields.vatStatusConfirmed',
  advisorId: 'contactDetail.overview.fields.advisor',
  contactSince: 'contactDetail.overview.fields.contactSince',
  nextFollowUp: 'contactDetail.overview.fields.nextFollowUp',
  website: 'contactDetail.overview.fields.website',
  newsletter: 'contactDetail.overview.fields.newsletter',
  tags: 'contactDetail.overview.fields.tags',
  contactGroups: 'contactDetail.overview.fields.contactGroups',
  roles: 'contactDetail.overview.fields.roles',
  noAdvertising: 'contactDetail.overview.fields.noAdvertising',
  notes: 'contactDetail.overview.fields.notes',
  contactNumber: 'contactDetail.overview.fields.contactNumber',
  addressStreet: 'contactDetail.overview.addressForm.street',
  addressLine2: 'contactDetail.overview.addressForm.line2',
  addressHouseNumber: 'contactDetail.overview.addressForm.houseNumber',
  addressPostalCode: 'contactDetail.overview.addressForm.postalCode',
  addressLocality: 'contactDetail.overview.addressForm.locality',
  addressCountry: 'contactDetail.overview.addressForm.country',
  addressCanton: 'contactDetail.overview.fields.canton',
  label: 'contactDetail.contactPoints.labelColumn',
  isPrimary: 'contactDetail.contactPoints.primary',
  systemName: 'contactDetail.externalIds.systemLabel',
  externalId: 'contactDetail.externalIds.externalIdLabel',
  vehicleId: 'contactDetail.vehicles.columns.vehicle',
  role: 'contactDetail.vehicles.columns.role',
  effectiveFrom: 'contactDetail.vehicles.columns.since',
  effectiveTo: 'contactDetail.vehicles.columns.until',
}

const HISTORY_FIELDS = new Set([
  'dealershipId',
  'phoneType',
  'emailType',
  'addressType',
  'phoneE164',
  'emailAddress',
  'consentGranted',
  'consentScope',
  'consentSource',
  'consentTimestamp',
  'mergedIntoContactId',
  'mergedIntoVehicleId',
  'duplicateOfContactId',
  'creditBlock',
  'creditBlockReason',
  'blocked',
  'blockedReason',
  'vehiclePartiesRepointed',
  'vehiclePartiesKeptClosed',
  'vehiclePartiesKeptClosedIds',
  'earlierMergesRepointedIds',
  'vehiclePartyCopiesRepointedIds',
  'transactionsRepointed',
  'phonesRepointed',
  'phonesDropped',
  'emailsRepointed',
  'emailsDropped',
  'addressesRepointed',
  'addressesDropped',
  'externalIdsRepointed',
  'externalIdsDropped',
  'tagsRepointed',
  'tagsDropped',
  'contactGroupsRepointed',
  'contactGroupsDropped',
  'rolesGained',
  'roleRowsMoved',
  // KAN-843: the duplicate's blocks a merge carried onto the survivor.
  'creditBlockCarried',
  'creditBlockReasonCarried',
  'blockedCarried',
  'blockedReasonCarried',
  // KAN-1683: «Keine Werbung» — its day, its person, and a merge that carried it over.
  'noAdvertisingAt',
  'noAdvertisingById',
  'noAdvertisingCarried',
])

// A field this tab does not know yet is shown under its key exactly as
// recorded — data, not an invented English label.
function fieldLabel(key: string, t: Translate): string {
  const k = camelKey(key)
  if (k in OVERVIEW_FIELD_LABEL) return t(OVERVIEW_FIELD_LABEL[k])
  if (HISTORY_FIELDS.has(k)) return t(`contactDetail.history.fields.${k}`)
  return key
}

// The stored enum values of the contact entity, translated through the same
// contactEnums.* keys the Overview tab's selects use (the language, named in
// itself, aside — KAN-343).
const ENUM_KEY: Record<string, string> = {
  salutation: 'contactEnums.salutation',
  gender: 'contactEnums.gender',
  lifecycleStatus: 'contactEnums.lifecycleStatus',
  preferredChannel: 'contactEnums.preferredChannel',
  source: 'contactEnums.source',
  paymentTerms: 'contactEnums.paymentTerms',
  consentScope: 'contactEnums.consentScope',
  consentSource: 'contactEnums.consentSource',
  role: 'contactEnums.vehiclePartyRole',
  phoneType: 'contactEnums.channelType',
  emailType: 'contactEnums.channelType',
  addressType: 'contactEnums.addressType',
  legalForm: 'contactEnums.legalForm',
}

function enumLabel(key: string, value: string, t: Translate, exists: (key: string) => boolean): string | null {
  const k = camelKey(key)
  // The correspondence language is named in itself for every user (KAN-343).
  if (k === 'language') return languageEndonym(value)
  const base = ENUM_KEY[k]
  // A value with no key (one retired since it was recorded) is shown as stored.
  if (base === undefined || !exists(`${base}.${value}`)) return null
  return t(`${base}.${value}`)
}

// Every event on this tab is a contact's (app/contact/services/
// contact.py), so a value's meaning comes from the entity and key, not typeof
// (KAN-164): credit_limit reaches the audit log as a decimal *string*
// (`"12500.00"`), while contact_number, postal codes and IDs are figures that
// must never be grouped. Formatting is therefore opt-in per field of the
// contact entity; any other key or entity renders as recorded.
// KAN-180 — dates likewise: `_plain` writes a `date` as `1980-05-01` and a
// `datetime` as an offset-bearing ISO string, so the kind says which is a
// calendar day (`date`) and which an instant (`timestamp`).
type FieldKind = 'amountChf' | 'quantity' | 'date' | 'timestamp'

// A calendar day as the backend's `date.isoformat()` writes it.
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/

// KAN-464 PR-3 — rows written before customers became contacts keep their
// names (the audit log is append-only): entity_type "customer", keys such as
// `customer_number` or `mergedIntoCustomerId`. They read as today's.
const CONTACT_ENTITY_TYPES = new Set(['contact', 'customer'])

function camelKey(key: string): string {
  return key
    .replace(/_([a-z0-9])/g, (_, c: string) => c.toUpperCase())
    .replace(/^customer/, 'contact')
    .replace(/Customer/g, 'Contact')
}

function fieldKind(entityType: string, key: string): FieldKind | null {
  if (!CONTACT_ENTITY_TYPES.has(entityType)) return null
  const k = camelKey(key)
  if (k === 'creditLimit') return 'amountChf'
  // The merge event's counts (vehiclePartiesRepointed, vehiclePartiesKeptClosed, tagsDropped, …).
  if (/(Repointed|Dropped|KeptClosed)$/.test(k)) return 'quantity'
  // Contact-level `Date` columns (snake_case in the snapshot).
  if (k === 'birthDate' || k === 'contactSince' || k === 'nextFollowUp') return 'date'
  // Contact-channel consent and vehicle-party events write their own
  // camelCase dicts with `datetime` columns.
  if (k === 'consentTimestamp' || k === 'effectiveFrom' || k === 'effectiveTo') return 'timestamp'
  if (k === 'noAdvertisingAt') return 'timestamp'
  return null
}

interface ValueContext {
  t: Translate
  exists: (key: string) => boolean
  locale: string
  idLabels: Record<string, string>
  countryLabels: Record<string, string>
  contactGroupLabel?: (code: string) => string
}

// Fields that hold an ISO country code from the `country` reference list.
const COUNTRY_KEYS = new Set(['nationality', 'addressCountry'])
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
// KAN-371: the keys whose values reference another record — the ones the
// History endpoint names (`history_labels`). Any other key ending in `Id` is
// data (`externalId` is another system's own identifier) and is shown as
// recorded, UUID-shaped or not.
const REFERENCE_KEYS = new Set([
  'dealershipId',
  'advisorId',
  'noAdvertisingById',
  'contactId',
  'mergedIntoContactId',
  'mergedIntoVehicleId',
  'duplicateOfContactId',
  'vehicleId',
  'earlierMergesRepointedIds',
  'vehiclePartyCopiesRepointedIds',
  'vehiclePartiesKeptClosedIds',
])

function formatValue(
  entityType: string,
  key: string,
  v: unknown,
  { t, exists, locale, idLabels, countryLabels, contactGroupLabel }: ValueContext,
): string {
  if (v === null || v === undefined) return '—'
  if (typeof v === 'boolean') return v ? t('common.yes') : t('common.no')
  // KAN-466: contact groups are reference codes — read as their labels.
  if (Array.isArray(v) && camelKey(key) === 'contactGroups' && contactGroupLabel) {
    return v.length === 0 ? '—' : v.map((code) => contactGroupLabel(String(code))).join(', ')
  }
  // KAN-464: roles are codes — read as their labels (a merge's gained ones too).
  if (Array.isArray(v) && (camelKey(key) === 'roles' || camelKey(key) === 'rolesGained')) {
    return v.length === 0 ? '—' : v.map((code) => t(`contactEnums.role.${String(code)}`)).join(', ')
  }
  // KAN-371: a list of ids (the contacts or party rows a merge moved) reads
  // as their names, an id nothing names as the translated marker.
  if (Array.isArray(v) && REFERENCE_KEYS.has(camelKey(key)) && v.every((item) => typeof item === 'string')) {
    if (v.length === 0) return '—'
    return v.map((item: string) => idLabels[item] ?? (UUID.test(item) ? t('contactDetail.history.unknownReference') : item)).join(', ')
  }
  if (typeof v === 'object') return JSON.stringify(v)
  if (CONTACT_ENTITY_TYPES.has(entityType) && typeof v === 'string') {
    // KAN-336 — an id renders the display label the contact record carries
    // for it (the advisor's name, a linked vehicle's make and model); one the
    // record carries no label for is shown as recorded.
    if (/Id$/.test(camelKey(key)) && idLabels[v] !== undefined) return idLabels[v]
    // KAN-371: an id nothing names (another group's record, one since deleted)
    // reads as a translated marker, never as a bare UUID.
    if (REFERENCE_KEYS.has(camelKey(key)) && UUID.test(v)) return t('contactDetail.history.unknownReference')
    // A country code renders its name in the UI language, as on the Overview.
    if (COUNTRY_KEYS.has(camelKey(key)) && countryLabels[v] !== undefined) return countryLabels[v]
    const label = enumLabel(key, v, t, exists)
    if (label !== null) return label
  }
  const kind = fieldKind(entityType, key)
  // Anything that is not the date the kind promises (a redaction marker,
  // say) is shown as recorded, as the amount path does.
  if (kind === 'date') return typeof v === 'string' && DATE_ONLY.test(v) ? formatDateOnly(v, locale) : String(v)
  if (kind === 'timestamp') {
    return typeof v === 'string' && !Number.isNaN(new Date(v).getTime()) ? formatDateTime(v, locale) : String(v)
  }
  if (kind !== null && (typeof v === 'number' || typeof v === 'string') && v !== '' && Number.isFinite(Number(v))) {
    return kind === 'amountChf' ? formatCurrencyChf(Number(v)) : formatNumber(Number(v))
  }
  return String(v)
}

// before/after are raw entity snapshots (not a pre-computed diff), per
// AuditEventRead — only the keys that actually changed are worth showing,
// per "a human-readable before → after".
// KAN-180 — a key absent from one side (`undefined`) and null on the other
// is the same empty field, not a change: a create event's `before` is null,
// and a field that was never set must not read as `— → —`.
// KAN-348 — an empty collection is the same empty field: a create event's
// `after` carries `tags: []`, which must not read as `— → []`.
function emptyAsNull(value: unknown): unknown {
  if (value === undefined || (Array.isArray(value) && value.length === 0)) return null
  return value
}

function diff(before: Record<string, unknown> | null, after: Record<string, unknown> | null) {
  const keys = new Set([...Object.keys(before ?? {}), ...Object.keys(after ?? {})])
  const changes: { key: string; before: unknown; after: unknown }[] = []
  for (const key of keys) {
    const b = emptyAsNull(before?.[key])
    const a = emptyAsNull(after?.[key])
    if (JSON.stringify(b) !== JSON.stringify(a)) changes.push({ key, before: b, after: a })
  }
  return changes
}

function HistoryEvent({
  event,
  isYou,
  locale,
  idLabels,
  countryLabels,
  contactGroupLabel,
}: {
  event: AuditEventRead
  isYou: boolean
  locale: string
  idLabels: Record<string, string>
  countryLabels: Record<string, string>
  contactGroupLabel?: (code: string) => string
}) {
  const { t, i18n } = useTranslation()
  const changes = diff(event.before, event.after)
  const ctx: ValueContext = { t, exists: (key) => i18n.exists(key), locale, idLabels, countryLabels, contactGroupLabel }
  // KAN-371: the acting user by name where the History endpoint could name them.
  const actor = isYou
    ? t('contactDetail.history.you')
    : event.actorId
      ? (idLabels[event.actorId] ?? t('contactDetail.history.unknownUser'))
      : t('contactDetail.history.system')
  return (
    <div style={{ display: 'flex', gap: 12 }}>
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', flexShrink: 0 }}>
        <div style={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: slate[4], marginTop: 6 }} />
        <div style={{ flex: 1, width: 1, backgroundColor: slate[2] }} />
      </div>
      <Stack gap={4} pb="md" style={{ flex: 1 }}>
        <Text size="sm">
          <Text component="span" fw={600}>
            {actor}
          </Text>
          {' · '}
          {actionLabel(event.action, t)}
        </Text>
        <Text size="xs" c="dimmed">
          {formatDateTime(event.createdAt, locale)}
        </Text>
        {changes.length > 0 && (
          <Stack gap={2} mt={4}>
            {changes.map((c) => (
              <Text key={c.key} size="xs" c="dimmed">
                <Text component="span" fw={500} c={slate[7]}>
                  {fieldLabel(c.key, t)}
                </Text>
                : {formatValue(event.entityType, c.key, c.before, ctx)} → {formatValue(event.entityType, c.key, c.after, ctx)}
              </Text>
            ))}
          </Stack>
        )}
      </Stack>
    </div>
  )
}

export function HistoryTab({
  events,
  loading,
  error,
  locale,
  idLabels = {},
  countryLabels = {},
  contactGroupLabel,
  onRefresh,
  refreshing,
}: {
  events: AuditEventRead[]
  loading: boolean
  error: string | null
  locale: string
  // KAN-336 — id → display label for the ids the contact record carries a
  // label for (advisor, linked vehicles); ContactDetailPage builds it.
  idLabels?: Record<string, string>
  // ISO country code → its name in the UI language (the `country` reference
  // list, as the Overview renders nationality and address country).
  countryLabels?: Record<string, string>
  // KAN-466 — a contact-group code → its label in the UI language.
  contactGroupLabel?: (code: string) => string
  /** The toolbar's refresh: the host reads the audit log again. */
  onRefresh?: () => void
  refreshing?: boolean
}) {
  const { t } = useTranslation()
  const { user } = useAuth()
  // KAN-1106 (Anto, 2026-12-15, option A): the cards stay; they filter by kind of change, by who and
  // by day, in the browser (the tab reads the whole audit log, ADR-338), the filters in the URL as
  // `historyFilters` (ADR-056). KAN-1207 (UIR-04): above the cards, the toolbar line — «Alle» with the
  // count, own views (ADR-058), «Filter», «Ansicht», refresh; no sort (the cards are newest first).
  // «Who» offers the people on this timeline, named as its cards name them.
  const actorOptions = useMemo(() => {
    const options = new Map<string, string>()
    for (const event of events) {
      const value = event.actorId ?? SYSTEM_HISTORY_ACTOR
      if (options.has(value)) continue
      const label = event.actorId === null || event.actorId === undefined
        ? t('contactDetail.history.system')
        : event.actorId === user?.id
          ? t('contactDetail.history.you')
          : (idLabels[event.actorId] ?? t('contactDetail.history.unknownUser'))
      options.set(value, label)
    }
    return [...options].map(([value, label]) => ({ value, label }))
  }, [events, idLabels, user?.id, t])
  const filterFields = useMemo(() => buildContactHistoryFilterFields(t, actorOptions), [t, actorOptions])
  // The timeline has no sort of its own (newest first): `historySort` stays empty.
  const grid = useBrowserTabGrid(
    { gridKey: 'contact.history', filtersParam: 'historyFilters', sortParam: 'historySort' },
    filterFields,
    useCallback((stored: FilterPredicate[]) => offeredPredicates(stored, filterFields), [filterFields]),
  )
  const { predicates } = grid
  // Newest first — audit-log doesn't guarantee order server-side.
  const shown = useMemo(
    () => filterContactHistory(events, predicates, filterFields, locale).sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    [events, predicates, filterFields, locale],
  )

  if (loading) return <Loader size="sm" />
  if (error) {
    return (
      <Text size="sm" c="red">
        {error}
      </Text>
    )
  }
  if (events.length === 0) {
    return (
      <Stack align="center" gap="xs" py="xl">
        <History size={24} color={slate[4]} />
        <Text size="sm" fw={600}>
          {t('contactDetail.history.emptyState.title')}
        </Text>
        <Text size="sm" c="dimmed">
          {t('contactDetail.history.emptyState.description')}
        </Text>
      </Stack>
    )
  }

  return (
    <div>
      <Box mb="sm">
        {grid.toolbar({
          count: events.length,
          onRefresh,
          refreshing,
          panel: (close, fieldId) => <GridFilterPanel fields={filterFields} onClose={close} initialFieldId={fieldId} {...grid.panelProps()} />,
        })}
      </Box>
      {/* The grids' wording when the filters leave nothing (`tabEmptyFiltered`), with the same way back. */}
      {shown.length === 0 && (
        <Stack align="center" gap="xs" py="xl">
          <History size={24} color={slate[4]} />
          <Text size="sm" fw={600}>
            {t('contactDetail.emptyFiltered.title')}
          </Text>
          <Text size="sm" c="dimmed">
            {t('contactDetail.emptyFiltered.description')}
          </Text>
          <Button size="xs" variant="default" onClick={grid.clearFilters}>
            {t('contactDetail.emptyFiltered.action')}
          </Button>
        </Stack>
      )}
      {shown.map((event) => (
        <HistoryEvent key={event.id} event={event} isYou={event.actorId === user?.id} locale={locale} idLabels={idLabels} countryLabels={countryLabels} contactGroupLabel={contactGroupLabel} />
      ))}
    </div>
  )
}
