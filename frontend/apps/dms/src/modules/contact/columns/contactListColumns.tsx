import { Text } from '@mantine/core'
import { Star } from 'lucide-react'
import type { TFunction } from 'i18next'
import { Badge, ContactTypeBadge, type GridColumnDef, LanguageBadge, LifecycleStatusBadge, semantic } from '@nexotec/ui-kit'
import type { ContactRead } from '../../../api/types'
import { languageEndonym } from '../../../i18n/languageEndonyms'
import { contactName } from '../../../shared/displayNames'
import { formatCurrencyChf, formatDate, formatDateOnly } from '../../../shared/format'
import {
  showsLifecycleStatus,
  translatedContactTypeLabel,
  translatedGenderLabel,
  translatedLegalFormLabel,
  translatedLifecycleLabel,
  translatedPaymentTermsLabel,
  translatedPreferredChannelLabel,
  translatedRoleLabel,
  translatedSalutationLabel,
  translatedSourceLabel,
} from '../contactOptions'

/** KAN-1235: the name column starts wide enough for a double name of about twenty characters
 * («Petra Zahler-429922», 142 px); since KAN-1206 the place is its own column, «Ort», so the name
 * stands alone and grows into the spare width (ADR-377 (6)). A user's own width still wins. */
const NAME_COLUMN_WIDTH = 200

interface ContactListColumnsInput {
  t: TFunction
  locale: string
  /** ISO 3166-1 alpha-2 -> the country's name in the UI language. */
  countryLabel: (code: string | null | undefined) => string
  /** A contact group's code -> its label. */
  contactGroupLabel: (code: string) => string
}

/** The contact list's columns (KAN-1206 split them out of `ContactsListPage`, KAN-617): Anto's
 * default set, the automatic columns, then every other stored field (ADR-060). */
export function buildContactListColumns({ t, locale, countryLabel, contactGroupLabel }: ContactListColumnsInput): GridColumnDef<ContactRead>[] {
  // A stored string field: hidden by default, dash for empty on screen,
  // blank for empty in an export.
  const text = (
    id: string,
    header: string,
    pick: (row: ContactRead) => string | null | undefined,
    opts: { mono?: boolean; width?: number } = {},
  ): GridColumnDef<ContactRead> => ({
    id,
    header,
    cell: ({ row }) => pick(row.original) || '—',
    meta: { mono: opts.mono, width: opts.width, exportValue: (row) => pick(row) ?? '' },
  })

  const date = (
    id: string,
    header: string,
    pick: (row: ContactRead) => string | null | undefined,
    // KAN-333: a date-only field names a calendar day and renders through
    // formatDateOnly; timestamps keep formatDate.
    format: (value: string, locale: string) => string = formatDate,
  ): GridColumnDef<ContactRead> => ({
    id,
    header,
    cell: ({ row }) => {
      const value = pick(row.original)
      return value ? format(value, locale) : '—'
    },
    meta: {
      align: 'right',
      exportValue: (row) => {
        const value = pick(row)
        return value ? format(value, locale) : ''
      },
    },
  })

  // «Sperre»: the blocks a contact is under, in words.
  const blockWords = (row: ContactRead) => [
    ...(row.blocked ? [t('contactsList.columns.blocked')] : []),
    ...(row.creditBlock ? [t('contactsList.columns.creditBlock')] : []),
  ]
  const phoneOf = (row: ContactRead) => row.phoneMobile ?? row.phoneLandline ?? row.phoneWork ?? null

  return [
    // Anto's default set (KAN-1206, 22.12.2026, answer 2 «A»), in his order (KAN-1237).
    {
      id: 'contactNumber',
      header: t('contactsList.columns.contactNumber'),
      cell: ({ row }) => row.original.contactNumber,
      meta: {
        pinned: 'left',
        mono: true,
        locked: true,
        // Unsized: the heading measures itself in every language, its sort sign included (KAN-1223).
        exportValue: (row) => row.contactNumber,
      },
    },
    {
      id: 'name',
      header: t('contactsList.columns.name'),
      cell: ({ row }) => <span style={{ fontWeight: 600 }}>{contactName(row.original)}</span>,
      meta: {
        locked: true,
        width: NAME_COLUMN_WIDTH,
        grow: true,
        exportValue: (row) => contactName(row),
      },
    },
    // KAN-464 — the roles a contact holds (Kunde, Lieferant), filterable
    // (`roles`): suppliers are contacts filtered by role.
    {
      id: 'roles',
      header: t('contactsList.columns.roles'),
      cell: ({ row }) => {
        const roles = row.original.roles ?? []
        return roles.length > 0 ? roles.map((role) => translatedRoleLabel(t, role)).join(', ') : '—'
      },
      meta: {
        width: 140,
        exportValue: (row) => (row.roles ?? []).map((role) => translatedRoleLabel(t, role)).join(', '),
      },
    },
    // «Sperre»: «Gesperrt» and the credit block in one column, said in words in the warning colour
    // (calm rows, KAN-1304); each block's reason on hover.
    {
      id: 'blocks',
      header: t('contactsList.columns.blocks'),
      cell: ({ row }) => {
        const words = blockWords(row.original)
        if (words.length === 0) return '—'
        const reasons = [row.original.blocked ? row.original.blockedReason : null, row.original.creditBlock ? row.original.creditBlockReason : null]
        return (
          <Text span size="sm" c={semantic.warning.text} title={reasons.filter(Boolean).join(' · ') || undefined}>
            {words.join(', ')}
          </Text>
        )
      },
      meta: { width: 180, exportValue: (row) => blockWords(row).join(', ') },
    },
    // «Telefon»: the mobile, else the landline, else the work number (as the server sorts it); a ★
    // when the contact prefers the phone.
    {
      id: 'phone',
      header: t('contactsList.columns.phone'),
      cell: ({ row }) => {
        const phone = phoneOf(row.original)
        if (!phone) return '—'
        return (
          <span style={{ fontFamily: 'ui-monospace, SF Mono, Menlo, monospace' }}>
            {phone}
            {row.original.preferredChannel === 'phone' && (
              <Star size={12} aria-label={t('contactsList.phonePreferred')} style={{ marginLeft: 4, verticalAlign: '-1px' }} />
            )}
          </span>
        )
      },
      meta: { width: 180, exportValue: (row) => phoneOf(row) ?? '' },
    },
    // «Ort» before «E-Mail» (Anto, 25.12.2026, KAN-1237): the seven need more than the grid has at
    // 1440 px, and the place, unlike an e-mail address, is what the desk tells namesakes apart by.
    text('addressLocality', t('contactsList.columns.addressLocality'), (row) => row.address?.addressLocality, { width: 128 }),
    text('email', t('contactsList.columns.email'), (row) => row.email, { width: 232 }),

    // Shown by themselves as the width allows (ADR-377 (6)), in Anto's order; else one click away.
    {
      id: 'contactType',
      header: t('contactsList.columns.type'),
      cell: ({ row }) => (
        <ContactTypeBadge type={row.original.contactType} label={translatedContactTypeLabel(t, row.original.contactType)} />
      ),
      meta: {
        auto: 1,
        width: 144,
        exportValue: (row) => translatedContactTypeLabel(t, row.contactType),
      },
    },
    {
      id: 'language',
      header: t('contactsList.columns.language'),
      cell: ({ row }) => <LanguageBadge language={row.original.language} />,
      meta: {
        auto: 2,
        width: 104,
        exportValue: (row) => languageEndonym(row.language),
      },
    },
    {
      id: 'lifecycleStatus',
      header: t('contactsList.columns.status'),
      // KAN-464 (Q1): a contact without the customer role has no lifecycle
      // status — only do-not-contact, which belongs to every contact.
      cell: ({ row }) =>
        showsLifecycleStatus(row.original) ? (
          <LifecycleStatusBadge status={row.original.lifecycleStatus} label={translatedLifecycleLabel(t, row.original.lifecycleStatus)} />
        ) : (
          '—'
        ),
      meta: {
        auto: 3,
        width: 140,
        exportValue: (row) => (showsLifecycleStatus(row) ? translatedLifecycleLabel(t, row.lifecycleStatus) : ''),
      },
    },
    {
      id: 'advisor',
      header: t('contactsList.columns.advisor'),
      cell: ({ row }) => row.original.advisorLabel ?? '—',
      meta: {
        auto: 4,
        width: 152,
        exportValue: (row) => row.advisorLabel ?? '',
      },
    },
    {
      id: 'tags',
      header: t('contactsList.columns.tags'),
      cell: ({ row }) => {
        const tags = row.original.tags ?? []
        return tags.length > 0 ? tags.join(', ') : '—'
      },
      meta: { auto: 5, width: 140, exportValue: (row) => (row.tags ?? []).join(', ') },
    },
    {
      id: 'updatedAt',
      header: t('contactsList.columns.changed'),
      cell: ({ row }) => formatDate(row.original.updatedAt, locale),
      // The grid's default sort.
      meta: {
        auto: 6,
        width: 148,
        align: 'right',
        exportValue: (row) => formatDate(row.updatedAt, locale),
      },
    },

    {
      // FR-17 as amended — the composite Contact cell: mobile primary,
      // email secondary, in ONE cell. When there is no mobile, email
      // takes the primary line and there is no secondary — no stray
      // separator. Since KAN-1206 one click away: «Telefon» and «E-Mail» show both.
      id: 'contact',
      header: t('contactsList.columns.contact'),
      cell: ({ row }) => {
        const { phoneMobile, email } = row.original
        const primary = phoneMobile ?? email ?? '—'
        return (
          <span style={phoneMobile ? { fontFamily: 'ui-monospace, SF Mono, Menlo, monospace' } : undefined}>{primary}</span>
        )
      },
      meta: {
        secondary: (row) => (row.phoneMobile && row.email ? row.email : null),
        exportValue: (row) => [row.phoneMobile, row.email].filter(Boolean).join(' / '),
      },
    },
    // KAN-466 — the contact groups, filterable through the shared mapper
    // (`contactGroup` / `contactGroupNot`). The filter offers every group
    // the platform list has: a contact may carry one this Betrieb has not
    // switched on (a sister Betrieb's).
    {
      id: 'contactGroups',
      header: t('contactsList.columns.contactGroups'),
      cell: ({ row }) => {
        const codes = row.original.contactGroups ?? []
        return codes.length > 0 ? codes.map(contactGroupLabel).join(', ') : '—'
      },
      meta: {
        exportValue: (row) => (row.contactGroups ?? []).map(contactGroupLabel).join(', '),
      },
    },

    // --- everything below: available (ADR-060 — every persisted field is
    // a grid column), hidden by default; the remaining Half 2 columns
    // (vehicles, open deals, lifetime revenue, last contact) land
    // together once the Phase-C reporting projection exists.
    text('salutation', t('contactsList.columns.salutation'), (row) =>
      row.salutation ? translatedSalutationLabel(t, row.salutation) : null,
    ),
    text('contactTitle', t('contactsList.columns.contactTitle'), (row) => row.title),
    text('firstName', t('contactsList.columns.firstName'), (row) => row.firstName),
    text('lastName', t('contactsList.columns.lastName'), (row) => row.lastName),
    text('gender', t('contactsList.columns.gender'), (row) => translatedGenderLabel(t, row.gender)),
    text('companyName', t('contactsList.columns.companyName'), (row) => row.companyName),
    text('legalForm', t('contactsList.columns.legalForm'), (row) => (row.legalForm ? translatedLegalFormLabel(t, row.legalForm) : null)),
    text('website', t('contactsList.columns.website'), (row) => row.website),
    date('birthDate', t('contactsList.columns.birthDate'), (row) => row.birthDate, formatDateOnly),
    text('nationality', t('contactsList.columns.nationality'), (row) => countryLabel(row.nationality)),

    text('phoneMobile', t('contactsList.columns.phoneMobile'), (row) => row.phoneMobile, { mono: true }),
    text('phoneLandline', t('contactsList.columns.phoneLandline'), (row) => row.phoneLandline, { mono: true }),
    text('phoneWork', t('contactsList.columns.phoneWork'), (row) => row.phoneWork, { mono: true }),
    text('emailSecondary', t('contactsList.columns.emailSecondary'), (row) => row.emailSecondary),

    text('addressStreet', t('contactsList.columns.addressStreet'), (row) => row.address?.addressStreet),
    text('addressHouseNumber', t('contactsList.columns.addressHouseNumber'), (row) => row.address?.addressHouseNumber),
    text('addressLine2', t('contactsList.columns.addressLine2'), (row) => row.address?.addressLine2),
    text('addressPostalCode', t('contactsList.columns.addressPostalCode'), (row) => row.address?.addressPostalCode, { mono: true }),
    {
      id: 'addressCanton',
      header: t('contactsList.columns.canton'),
      cell: ({ row }) => row.original.address?.addressCanton ?? '—',
      meta: {
        exportValue: (row) => row.address?.addressCanton ?? '',
      },
    },
    text('addressCountry', t('contactsList.columns.country'), (row) => countryLabel(row.address?.addressCountry)),

    text('preferredChannel', t('contactsList.columns.preferredChannel'), (row) =>
      row.preferredChannel ? translatedPreferredChannelLabel(t, row.preferredChannel) : null,
    ),
    text('source', t('contactsList.columns.source'), (row) => (row.source ? translatedSourceLabel(t, row.source) : null)),
    text('sourceRef', t('contactsList.columns.sourceRef'), (row) => row.sourceRef),
    text('notes', t('contactsList.columns.notes'), (row) => row.notes),
    {
      id: 'marketingConsent',
      header: t('contactsList.columns.marketingConsent'),
      cell: ({ row }) => (row.original.marketingConsent ? '✓' : '—'),
      meta: {
        align: 'right',
        exportValue: (row) => (row.marketingConsent ? t('common.yes') : t('common.no')),
      },
    },
    // KAN-1683 — «Keine Werbung» and its day, hidden by default like the consent beside it.
    {
      id: 'noAdvertising',
      header: t('contactsList.columns.noAdvertising'),
      cell: ({ row }) => (row.original.noAdvertising ? '✓' : '—'),
      meta: {
        align: 'right',
        exportValue: (row) => (row.noAdvertising ? t('common.yes') : t('common.no')),
      },
    },
    date('noAdvertisingAt', t('contactsList.columns.noAdvertisingAt'), (row) => row.noAdvertisingAt),
    {
      id: 'newsletter',
      header: t('contactsList.columns.newsletter'),
      cell: ({ row }) => (row.original.newsletter ? '✓' : '—'),
      meta: {
        align: 'right',
        exportValue: (row) => (row.newsletter ? t('common.yes') : t('common.no')),
      },
    },
    // KAN-50 (FR-17/18 stored fields) — financial/credit facts, hidden
    // by default alongside the other credit-adjacent columns below.
    text('paymentTerms', t('contactsList.columns.paymentTerms'), (row) =>
      row.paymentTerms ? translatedPaymentTermsLabel(t, row.paymentTerms) : null,
    ),
    {
      id: 'creditLimit',
      header: t('contactsList.columns.creditLimit'),
      cell: ({ row }) => (row.original.creditLimit != null ? formatCurrencyChf(Number(row.original.creditLimit)) : '—'),
      // The export keeps the raw decimal, like every other export value.
      meta: { align: 'right', exportValue: (row) => row.creditLimit ?? '' },
    },
    text('iban', t('contactsList.columns.iban'), (row) => row.iban, { mono: true }),
    {
      id: 'vatRegistered',
      header: t('contactsList.columns.vatRegistered'),
      cell: ({ row }) => (row.original.vatRegistered ? '✓' : '—'),
      meta: {
        align: 'right',
        exportValue: (row) => (row.vatRegistered ? t('common.yes') : t('common.no')),
      },
    },
    {
      id: 'vatStatusConfirmed',
      header: t('contactsList.columns.vatStatusConfirmed'),
      cell: ({ row }) => (row.original.vatStatusConfirmed ? '✓' : '—'),
      meta: {
        align: 'right',
        exportValue: (row) => (row.vatStatusConfirmed ? t('common.yes') : t('common.no')),
      },
    },
    // KAN-44 / FR-18 — the credit block as a grid column, hidden by
    // default, badge-rendered with the reason as its title. reason/
    // blocked-at also get their own columns (KAN-51) — the badge's
    // title attribute is a hover hint, not a substitute for either
    // being independently sortable/exportable/visible on its own.
    {
      id: 'creditBlock',
      header: t('contactsList.columns.creditBlock'),
      cell: ({ row }) =>
        row.original.creditBlock ? (
          <span title={row.original.creditBlockReason ?? undefined}>
            <Badge tone="destructive">{t('contactsList.columns.creditBlock')}</Badge>
          </span>
        ) : (
          '—'
        ),
      meta: {
        exportValue: (row) => (row.creditBlock ? (row.creditBlockReason ?? t('common.yes')) : ''),
      },
    },
    text('creditBlockReason', t('contactsList.columns.creditBlockReason'), (row) => row.creditBlockReason),
    date('creditBlockedAt', t('contactsList.columns.creditBlockedAt'), (row) => row.creditBlockedAt),
    // KAN-810 — «Gesperrt», shaped like the credit block's three columns, hidden by default.
    {
      id: 'blocked',
      header: t('contactsList.columns.blocked'),
      cell: ({ row }) =>
        row.original.blocked ? (
          <span title={row.original.blockedReason ?? undefined}>
            <Badge tone="destructive">{t('contactsList.columns.blocked')}</Badge>
          </span>
        ) : (
          '—'
        ),
      meta: {
        exportValue: (row) => (row.blocked ? (row.blockedReason ?? t('common.yes')) : ''),
      },
    },
    text('blockedReason', t('contactsList.columns.blockedReason'), (row) => row.blockedReason),
    date('blockedAt', t('contactsList.columns.blockedAt'), (row) => row.blockedAt),
    date('contactSince', t('contactsList.columns.contactSince'), (row) => row.contactSince, formatDateOnly),
    date('nextFollowUp', t('contactsList.columns.nextFollowUp'), (row) => row.nextFollowUp, formatDateOnly),
    date('createdAt', t('contactsList.columns.created'), (row) => row.createdAt),
  ]
}
