import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack, Text, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, ExternalLink, Printer, Star, Users } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  Badge,
  type ColumnRegistryEntry,
  ContactTypeBadge,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  type GridColumnDef,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  LanguageBadge,
  LifecycleStatusBadge,
  offeredPredicates,
  registryFromColumns,
  resolveColumnLayout,
  type SavedView,
  SelectionBar,
  semantic,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  useSetBreadcrumb,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { useGridToolbarLabels } from '../../../hooks/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../hooks/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../hooks/useGridFilterLabels'
import { useIdempotencyKey } from '../../../hooks/useIdempotencyKey'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useCountryOptions } from '../../../hooks/useCountryOptions'
import { useAdvisorOptions } from '../../../hooks/useAdvisorOptions'
import { useContactGroups } from '../../../hooks/useContactGroups'
import { api, ApiError } from '../../../api/client'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { buildContactRowMenu } from '../components/contactRowMenu'
import { ContactBlockDialog, type ContactBlockKind } from '../components/contact-detail/ContactBlockDialog'
import { ContactCreateDialog } from '../components/ContactCreateDialog'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { languageEndonym } from '../../../i18n/languageEndonyms'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import {
  applyContactFilters,
  buildContactFilterFields,
  translatedContactTypeLabel,
  translatedGenderLabel,
  translatedLifecycleLabel,
  showsLifecycleStatus,
  translatedRoleLabel,
  translatedPaymentTermsLabel,
  translatedPreferredChannelLabel,
  translatedSalutationLabel,
  translatedSourceLabel,
  translatedLegalFormLabel,
} from '../contactOptions'
import { formatCurrencyChf, formatDate, formatDateOnly, todayLocalIsoDate } from '../../../utils/format'
import { contactName } from '../../../shared/displayNames'
import { exportRowsToCsv, printRows, type ExportColumn } from '../../../utils/gridExport'
import type { ContactPage, ContactRead, GridSchemaRead, SalesContractRead, SalesOfferRead } from '../../../api/types'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../hooks/useRowMenuLinkLabels'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/filtersParam'
import { contactViewOf, contactViews, type ContactViewId } from '../contactViews'

const GRID_KEY = 'mdm.contacts.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'updatedAt', direction: 'desc' }]

// § ADR-056 — "grid state (search, filter, sort, tab, scope) lives in the
// URL, and the URL is the shareable unit. Layout and density stay out of
// it; those are the reader's own ergonomics, and belong on the user
// preference record." Column layout/density already come from
// useGridPreferences/useUiPreferencesContext, not this file's own state —
// only search/sort/filters are URL-synced below.


/** KAN-1235: the name column starts wide enough for a double name of about twenty characters
 * («Petra Zahler-429922», 142 px); since KAN-1206 the place is its own column, «Ort», so the name
 * stands alone and grows into the spare width (ADR-377 (6)). A user's own width still wins. */
const NAME_COLUMN_WIDTH = 200

export function ContactsListPage() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  // KAN-464 Q3: whether the row menu offers the customer role's actions.
  const mayWriteCustomerRole = useCanWrite('contact_customer_role')
  // KAN-884 (ADR-104): the row menu offers «Neue Offerte» / «Neuer Vertrag» only to a role that may write them.
  const canCreateOffer = useCanWrite('sales_offers')
  const canCreateContract = useCanWrite('sales_contracts')
  useSetBreadcrumb([t('shell.nav.masterData'), t('shell.nav.contacts')])
  const navigate = useNavigate()
  // KAN-377 (D-A-04): "New offer" / "New contract" only for a Betrieb that
  // holds the sales module — a workshop's API answers 404 on `/sales/*`.
  const { entitlements, user } = useAuth()
  const salesEntitled = entitlements.includes('sales')
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  // KAN-1107: every URL write patches the params; several in one handler compose.
  const [searchParams, updateUrl] = useSearchParamsPatch()
  const { options: countryOptions } = useCountryOptions()
  const { options: advisorOptions } = useAdvisorOptions()
  // KAN-1132: the two stable parts, not the hook's result (new each render),
  // so the columns below are built once, not on every column toggle.
  const { items: contactGroupItems, label: contactGroupLabel } = useContactGroups()
  // KAN-461 PR-2: the grid's served column registry (`GET /contacts/grid-schema`).
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'contacts'],
    queryFn: () => api.get<GridSchemaRead>('/contacts/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  const contactGroupOptions = useMemo(
    () => contactGroupItems.map((item) => ({ value: item.valueCode, label: contactGroupLabel(item.valueCode) })),
    [contactGroupItems, contactGroupLabel],
  )

  // ISO 3166-1 alpha-2 -> localised country name, for the `nationality`
  // and `addressCountry` columns. Falls back to the raw code while the
  // reference list is still loading or for a code the list doesn't carry.
  const countryLabel = useMemo(() => {
    const byCode = new Map(countryOptions.map((o) => [o.value, o.label]))
    return (code: string | null | undefined): string => (code ? (byCode.get(code) ?? code) : '')
  }, [countryOptions])

  // "Pasting that URL reproduces the screen" — sort and filters are read
  // straight from the URL on every render (no local mirror to go stale
  // against a pasted/back-navigated URL); the preference is only the
  // fallback for "what to show when there's no URL state yet at all."
  const sort = searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))


  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next) // persists as the future default too (U-01/U-09)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }

  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

  // Search stays local while typing (immediate, no per-keystroke URL
  // churn) and is written to the URL debounced, alongside the fetch —
  // initialized from the URL so a pasted link still opens with the right
  // search text in the box.
  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  // KAN-44 — the credit-block set/clear form is reachable from the shared
  // row menu on this surface too (ADR-061), not only the detail screen.
  const [blockDialog, setBlockDialog] = useState<{ contact: ContactRead; kind: ContactBlockKind } | null>(null)
  // FR-05 / FR-20 — creating a contact opens the shared dialog over the
  // list, not a navigation. `/contacts/new` renders the same dialog for a
  // pasted link (App.tsx → ContactCreatePage).
  const [createOpen, setCreateOpen] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const offerCreateKey = useIdempotencyKey()
  const contractCreateKey = useIdempotencyKey()

  const columns: GridColumnDef<ContactRead>[] = useMemo(() => {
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
      // Anto's default set (KAN-1206, 22.12.2026, answer 2 «A»), in his order.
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
      text('email', t('contactsList.columns.email'), (row) => row.email, { width: 232 }),
      text('addressLocality', t('contactsList.columns.addressLocality'), (row) => row.address?.addressLocality, { width: 128 }),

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
  }, [t, locale, countryLabel, contactGroupLabel])

  // KAN-461 PR-2 (ADR-179): which columns show by default, sort and filter
  // is the endpoint's served registry — no hand list here.
  const defaultVisible = useMemo(
    () => new Map((gridSchema?.fields ?? []).map((f) => [f.field, f.defaultVisible])),
    [gridSchema]
  )
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      // The served schema decides (KAN-461); a column it does not know is hidden. A column the list
      // shows by itself as the width allows (`meta.auto`) is shown by default while it fits.
      registryFromColumns(columns).map((entry) => ({ ...entry, defaultVisible: defaultVisible.get(entry.id) ?? false })),
    [columns, defaultVisible]
  )

  // § ADR-058 — the filter fields are the served schema's (KAN-461 PR-2),
  // the advisor and contact groups their own selects.
  const filterFields = useMemo(
    () => buildContactFilterFields(t, gridSchema, advisorOptions, contactGroupOptions),
    [t, gridSchema, advisorOptions, contactGroupOptions]
  )
  // KAN-458: a predicate from the URL or a saved view that this grid does
  // not offer is neither sent nor shown as an active filter.
  const predicates = offeredPredicates(urlPredicates, filterFields)

  // The effective layout: the user's saved one, or the module default
  // (which honours each column's `defaultVisible`). DataGrid,
  // ColumnConfigPanel and the export column set all read the SAME value,
  // so "what you see" is one definition — never the grid showing every
  // column just because no preference has been saved yet.
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry]
  )
  const conditionLabels = useViewsAndFiltersLabels().filters
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()

  const sortParam = sortSpecToQueryParam(sort)

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } =
    useInfiniteQuery({
      queryKey: ['contacts', GRID_KEY, debouncedQuery, sortParam, predicates],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (sortParam) params.set('sort', sortParam)
        applyContactFilters(params, predicates, filterFields)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<ContactPage>(`/contacts?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
      // Filters are read through the schema: wait for it, so a link's
      // predicate is sent, not dropped while the schema loads.
      enabled: gridSchema !== undefined,
    })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false

  // The tabs' views (Anto, answer 1 «A»), each counted by a one-row read of its filters.
  const views = useMemo(() => contactViews(filterFields, user?.id ?? null), [filterFields, user?.id])
  const viewCounts = useQueries({
    queries: views.map((view) => ({
      queryKey: ['contacts', 'view-count', view.id, view.predicates],
      queryFn: () => {
        const params = new URLSearchParams()
        applyContactFilters(params, view.predicates, filterFields)
        params.set('limit', '1')
        return api.get<ContactPage>(`/contacts?${params.toString()}`)
      },
      enabled: gridSchema !== undefined,
    })),
    // Only the counts reach the page: a write marking every answer stale (KAN-993) re-renders
    // nothing, so a column toggle stays one grid commit (KAN-1158).
    combine: (results) => results.map((result) => (result.data ? { total: result.data.total, totalIsEstimate: result.data.totalIsEstimate } : null)),
  })

  // D-25 — Export and Print operate on the SELECTED rows in the CURRENTLY
  // VISIBLE columns, in their on-screen order. `visibleColumnIds` is the
  // same resolution DataGrid does for rendering, so "what you see is what
  // you get" is literally true.
  const visibleColumnIds = useMemo(
    () => resolveColumnLayout(columnRegistry, columnLayout).visibleOrder,
    [columnRegistry, columnLayout]
  )

  const exportColumns: ExportColumn<ContactRead>[] = useMemo(() => {
    const byId = new Map(columns.map((c) => [String(c.id), c]))
    return visibleColumnIds
      .map((id) => byId.get(id))
      .filter((c): c is GridColumnDef<ContactRead> => Boolean(c))
      .map((c) => ({
        header: typeof c.header === 'string' ? c.header : String(c.id),
        value: (row: ContactRead) => {
          const raw = c.meta?.exportValue?.(row)
          return raw == null ? '' : String(raw)
        },
      }))
  }, [columns, visibleColumnIds])

  const selectedRows = useMemo(() => rows.filter((row) => selectedIds.has(row.id)), [rows, selectedIds])

  const exportSelection = () => {
    const stamp = todayLocalIsoDate()
    exportRowsToCsv(`contacts_${stamp}.csv`, exportColumns, selectedRows)
  }
  const printSelection = () => {
    printRows(t('contactsList.title'), exportColumns, selectedRows)
  }

  // Row-menu handlers this surface can do without a modal (link-vehicle
  // and merge stay on the detail screen — same posture ValuationsListPage
  // takes). "New offer" is the same POST-then-PATCH sequence
  // ContactDetailPage runs, started from the row.
  //
  // KAN-266 — each passes its contact as the request: a retry for the same
  // contact keeps its key and replays the first create, another contact
  // gets a new key. As on the contact screen, a retry after a PATCH that
  // landed with its response lost is a version conflict, not a second offer.
  //
  // KAN-273 (ADR-035): a failed create is said above the grid; the retry
  // from the same row carries the same key.
  const createOfferForContact = async (contactId: string) => {
    setActionError(null)
    try {
      const created = await api.post<SalesOfferRead>('/sales/offers', undefined, offerCreateKey.headers([contactId]))
      const updated = await api.patch<SalesOfferRead>(
        `/sales/offers/${created.id}`,
        { contactId },
        { 'If-Match': String(created.version) },
      )
      offerCreateKey.renew()
      navigate(`/sales/offers/${updated.id}`)
    } catch (err) {
      setActionError(apiRefusalText(t, err, 'contactsList.createOfferError'))
    }
  }

  // KAN-58 — "New contract", the contact→contract entry point. Simpler
  // than the offer flow above: ContractCreate accepts contactId directly,
  // so this is one POST, not POST-then-PATCH.
  const createContractForContact = async (contactId: string) => {
    setActionError(null)
    try {
      const body = { contactId }
      const created = await api.post<SalesContractRead>('/sales/contracts', body, contractCreateKey.headers(body))
      contractCreateKey.renew()
      navigate(`/sales/contracts/${created.id}`)
    } catch (err) {
      setActionError(apiRefusalText(t, err, 'contactsList.createContractError'))
    }
  }

  // KAN-308 (ADR-035): a refused toggle is said above the grid like a
  // failed create — a user who believes they flagged a contact
  // do-not-contact (ADR-065) must not be left thinking so. A version
  // conflict means the row changed elsewhere: the grid is refetched so the
  // next click carries the current version.
  const toggleDoNotContact = async (row: ContactRead) => {
    setActionError(null)
    try {
      await api.patch<ContactRead>(
        `/contacts/${row.id}`,
        { lifecycleStatus: row.lifecycleStatus === 'do_not_contact' ? 'active' : 'do_not_contact' },
        { 'If-Match': String(row.version) },
      )
      void queryClient.invalidateQueries({ queryKey: ['contacts'] })
    } catch (err) {
      setActionError(apiRefusalText(t, err, 'contactsList.doNotContactError'))
      if (err instanceof ApiError && err.status === 409) void queryClient.invalidateQueries({ queryKey: ['contacts'] })
    }
  }

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }

  // The tabs (ADR-377 (1)): the standard views, then the user's own (KAN-1284). The current one is
  // the own view applied, else the standard view whose filters these are exactly.
  const standardViewId: ContactViewId | null = appliedViewId ? null : contactViewOf(predicates, views)
  // ADR-102: an own view whose filters the grid narrowed is not the one shown — no tab is current.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    ...views.map((view, i) => {
      const counted = viewCounts[i]
      return {
        id: view.id,
        label: t(`contactsList.views.${view.id}`),
        count: counted?.total ?? null,
        countIsEstimate: counted?.totalIsEstimate ?? false,
      }
    }),
    ...savedViews.views.map((view) => ({ id: view.id, label: view.name, own: true, isDefault: view.isDefault })),
  ]
  const selectView = (id: string) => {
    const standard = views.find((view) => view.id === id)
    if (standard) {
      setPredicates(standard.predicates)
      setAppliedViewId(null)
      return
    }
    const own = savedViews.views.find((view) => view.id === id)
    if (own) applyView(own)
  }

  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    const shown = !columnLayout.hidden.includes(fieldId) && columns.some((c) => c.id === fieldId)
    const entry = columnRegistry.find((e) => e.id === fieldId)
    return (
      <FilterEditor
        field={field}
        predicate={predicates.find((p) => p.fieldId === fieldId)}
        onChange={(next) => setFieldFilter(fieldId, next)}
        sort={
          shown && sortableFields.has(fieldId)
            ? { direction: sort[0]?.field === fieldId ? sort[0].direction : null, onSort: (direction) => setSort([{ field: fieldId, direction }]) }
            : undefined
        }
        onHide={
          shown && entry && !entry.locked
            ? () => {
                gridPrefs.setColumnLayout(toggleColumnVisibility(columnLayout, fieldId, false, Boolean(entry.auto)))
                nav.onClose()
              }
            : undefined
        }
        onClose={nav.onClose}
        onBack={nav.onBack}
        labels={editorLabels}
      />
    )
  }

  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={appliedViewId ? ownViewId : standardViewId}
      onSelectView={selectView}
      ownViews={{
        onSave: (name) =>
          setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      searchValue={query}
      onSearchChange={setQuery}
      searchPlaceholder={t('contactsList.searchPlaceholder')}
      filter={{
        count: predicates.length,
        chips: gridFilterChips(predicates, filterFields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
        onClearAll: () => {
          setPredicates([])
          setAppliedViewId(null)
        },
        panel: (close, fieldId) => (
          <GridFilterPanel
            fields={filterFields}
            predicates={predicates}
            onClose={close}
            initialFieldId={fieldId}
            renderEditor={(id, nav) => renderEditor(id, nav)}
            labels={filterPanelLabels}
          />
        ),
      }}
      density={density}
      onDensityChange={setDensity}
      columns={{ registry: columnRegistry, layout: columnLayout, onLayoutChange: gridPrefs.setColumnLayout }}
      onRefresh={() => void refetch()}
      refreshing={isRefetching}
      selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>{t('contactsList.title')}</Title>
        <PrimaryActionButton onClick={() => setCreateOpen(true)}>{t('contactsList.newContact')}</PrimaryActionButton>
      </Group>

      {actionError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}

      {selectedIds.size > 0 ? (
        <SelectionBar
          count={selectedIds.size}
          onClear={() => setSelectedIds(new Set())}
          countLabel={(n) => t('contactsList.selection.count', { count: n })}
          clearLabel={t('contactsList.selection.clear')}
          actions={[
            {
              // D-25 — the SELECTED rows in the CURRENTLY VISIBLE
              // columns, as a real CSV file. Not "copy IDs".
              label: t('contactsList.selection.export'),
              icon: <Download size={14} />,
              onClick: exportSelection,
            },
            {
              label: t('contactsList.selection.print'),
              icon: <Printer size={14} />,
              onClick: printSelection,
            },
          ]}
        />
      ) : null}

        <DataGrid<ContactRead>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          sortableFields={sortableFields}
          density={density}
          toolbar={toolbar}
          rowHref={(row) => `/contacts/${row.id}`}
          rowMenuLinkLabels={rowMenuLinkLabels}
          linkComponent={Link}
          loading={!schemaFailed && (isLoading || gridSchema === undefined)}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError || schemaFailed ? t('contactsList.loadError') : null}
          onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
          total={total}
          totalIsEstimate={totalIsEstimate}
          isFiltered={isFiltered}
          selection={{
            selectedIds,
            onSelectionChange: setSelectedIds,
            selectAllLabel: t('common.selectAllLabel'),
            selectRowLabel: (row) => t('common.selectRowLabel', { label: contactName(row) || row.contactNumber }),
          }}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          headingFilters={{
            columnIds: new Set(filterFields.map((f) => f.id)),
            filteredIds: new Set(predicates.map((p) => p.fieldId)),
            renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
            labels: headingFilterLabels,
          }}
          labels={{ ...dataGridLabels, sortedBy }}
          emptyState={{
            icon: <Users size={24} />,
            title: t('contactsList.emptyState.title'),
            description: t('contactsList.emptyState.description'),
            action: <Button onClick={() => setCreateOpen(true)}>{t('contactsList.newContact')}</Button>,
          }}
          emptyFilteredState={{
            icon: <Users size={24} />,
            title: t('contactsList.emptyFilteredState.title'),
            description: t('contactsList.emptyFilteredState.description'),
            action: (
              <Button
                variant="default"
                onClick={() => {
                  setQuery('')
                  setPredicates([])
                  setAppliedViewId(null)
                }}
              >
                {t('contactsList.emptyFilteredState.action')}
              </Button>
            ),
          }}
          rowActions={(row) => {
            // KAN-44 / ADR-061 — the SAME builder the detail screen's
            // header/overflow uses, so "New offer" / "New contract" can't
            // drift between the two surfaces. Link-vehicle and merge are
            // modal-heavy and stay on the detail screen.
            const menu = buildContactRowMenu(t, row, {
              onNewOffer: salesEntitled && canCreateOffer ? () => void createOfferForContact(row.id) : undefined,
              onNewContract:
                salesEntitled && canCreateContract ? () => void createContractForContact(row.id) : undefined,
              onCopyContactNumber: () => void navigator.clipboard.writeText(row.contactNumber),
              onToggleDoNotContact: () => void toggleDoNotContact(row),
              onManageCreditBlock: () => setBlockDialog({ contact: row, kind: 'credit' }),
              onManageBlock: () => setBlockDialog({ contact: row, kind: 'contact' }),
            }, { mayWriteCustomerRole })
            return {
              navigate: [
                {
                  label: t('contactsList.rowActions.open'),
                  icon: <ExternalLink size={16} />,
                  onClick: () => navigate(`/contacts/${row.id}`),
                },
              ],
              ...menu.overflow,
            }
          }}
        />

      {blockDialog && (
        <ContactBlockDialog
          kind={blockDialog.kind}
          opened
          onClose={() => setBlockDialog(null)}
          contact={blockDialog.contact}
          onSaved={() => {
            setBlockDialog(null)
            void queryClient.invalidateQueries({ queryKey: ['contacts'] })
          }}
        />
      )}

      <ContactCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(contact) => {
          setCreateOpen(false)
          void queryClient.invalidateQueries({ queryKey: ['contacts'] })
          navigate(`/contacts/${contact.id}`)
        }}
        onOpenExisting={(contactId) => navigate(`/contacts/${contactId}`)}
      />
    </Stack>
  )
}
