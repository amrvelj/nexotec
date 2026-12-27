import { useMemo } from 'react'
import { Group, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge, type ColumnRegistryEntry, type GridColumnDef } from '@nexotec/ui-kit'
import type { GridSchemaRead, PartsArticleSummary } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { defaultVisibilityOf } from '../../../shared/grid/gridDefaults'
import { formatDateTime, formatNumber } from '../../../shared/format'
import { articleHref } from '../partsOptions'
import type { ArticleRowMenuHandlers } from './articleRowMenu'

/**
 * The articles' columns (KAN-963, T2): one definition for every grid of articles — T2 and T15's
 * «Artikel». A column's id is its field in the served grid schema (ADR-179), which also says
 * which columns sort on the server and which show by default. Each says what T2's export writes
 * for it (KAN-1076, `exportValue`); no column carries a price, so no export does (check 152).
 */
export function useArticleColumns(): GridColumnDef<PartsArticleSummary>[] {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const yesNo = (value: boolean) => (value ? t('common.yes') : t('common.no'))
  return useMemo<GridColumnDef<PartsArticleSummary>[]>(
    () => [
      {
        id: 'number',
        header: t('parts.articles.columns.number'),
        cell: ({ row }) => row.original.number,
        meta: { pinned: 'left', mono: true, locked: true, exportValue: (row) => row.number },
      },
      {
        id: 'name',
        header: t('parts.articles.columns.name'),
        // The marks of T2 beside the name: «Listenpreis alt», «Neu, nicht geprüft», «Inaktiv».
        meta: { width: 360, exportValue: (row) => row.name },
        cell: ({ row }) => (
          <Group gap={6} wrap="nowrap">
            <Text fz="sm" fw={600} truncate>
              {row.original.name}
            </Text>
            {row.original.isListPriceOld && <Badge tone="warning">{t('parts.articles.marks.listPriceOld')}</Badge>}
            {row.original.isUnchecked && <Badge tone="informational">{t('parts.articles.marks.unchecked')}</Badge>}
            {!row.original.isActive && <Badge tone="slate">{t('parts.articles.marks.inactive')}</Badge>}
          </Group>
        ),
      },
      {
        id: 'articleGroupName',
        header: t('parts.articles.columns.articleGroup'),
        cell: ({ row }) => row.original.articleGroupName ?? '',
        meta: { exportValue: (row) => row.articleGroupName ?? '' },
      },
      {
        id: 'kind',
        header: t('parts.articles.columns.kind'),
        cell: ({ row }) => (
          <Badge tone={row.original.kind === 'stock' ? 'success' : 'slate'} dot>
            {t(`parts.article.kind.${row.original.kind}`)}
          </Badge>
        ),
        meta: { exportValue: (row) => t(`parts.article.kind.${row.kind}`) },
      },
      {
        id: 'unitName',
        header: t('parts.articles.columns.unit'),
        cell: ({ row }) => row.original.unitName ?? '',
        meta: { exportValue: (row) => row.unitName ?? '' },
      },
      {
        id: 'manufacturer',
        header: t('parts.articles.columns.manufacturer'),
        cell: ({ row }) => row.original.manufacturer ?? '',
        meta: { exportValue: (row) => row.manufacturer ?? '' },
      },
      {
        id: 'manufacturerNumber',
        header: t('parts.articles.columns.manufacturerNumber'),
        cell: ({ row }) => row.original.manufacturerNumber ?? '',
        meta: { mono: true, exportValue: (row) => row.manufacturerNumber ?? '' },
      },
      {
        id: 'isActive',
        header: t('parts.articles.columns.isActive'),
        cell: ({ row }) => yesNo(row.original.isActive),
        meta: { exportValue: (row) => yesNo(row.isActive) },
      },
      {
        id: 'isUnchecked',
        header: t('parts.articles.columns.isUnchecked'),
        cell: ({ row }) => yesNo(row.original.isUnchecked),
        meta: { exportValue: (row) => yesNo(row.isUnchecked) },
      },
      {
        id: 'inHouse',
        header: t('parts.articles.columns.inHouse'),
        cell: ({ row }) => yesNo(row.original.inHouse),
        meta: { exportValue: (row) => yesNo(row.inHouse) },
      },
      {
        id: 'purchaseUnitName',
        header: t('parts.articles.columns.purchaseUnitName'),
        cell: ({ row }) => row.original.purchaseUnitName ?? '',
        meta: { exportValue: (row) => row.purchaseUnitName ?? '' },
      },
      {
        id: 'purchaseUnitContent',
        header: t('parts.articles.columns.purchaseUnitContent'),
        cell: ({ row }) => (row.original.purchaseUnitContent ? formatNumber(Number(row.original.purchaseUnitContent)) : ''),
        // The export keeps the raw decimal, like every other export value.
        meta: { align: 'right', exportValue: (row) => row.purchaseUnitContent ?? '' },
      },
      {
        // Decision 121, check 196: the old number's row names its successor.
        id: 'replacedByNumber',
        header: t('parts.articles.columns.replacedByNumber'),
        cell: ({ row }) => row.original.replacedByNumber ?? '',
        meta: { mono: true, exportValue: (row) => row.replacedByNumber ?? '' },
      },
      {
        id: 'createdAt',
        header: t('parts.articles.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { align: 'right', exportValue: (row) => formatDateTime(row.createdAt, locale) },
      },
      {
        id: 'updatedAt',
        header: t('parts.articles.columns.updatedAt'),
        cell: ({ row }) => formatDateTime(row.original.updatedAt, locale),
        meta: { align: 'right', exportValue: (row) => formatDateTime(row.updatedAt, locale) },
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [t, locale],
  )
}

/** The column panel's entries: a column shows by default where the schema says so (ADR-060), its
 * bundled copy until the served one has answered (KAN-946). */
export function articleColumnRegistry(columns: GridColumnDef<PartsArticleSummary>[], schema: GridSchemaRead | undefined): ColumnRegistryEntry[] {
  const defaultVisible = defaultVisibilityOf(schema, '/v1/dealerships/{dealership_id}/parts/articles')
  return columns.map((c) => ({
    id: String(c.id),
    label: typeof c.header === 'string' ? c.header : String(c.id),
    defaultVisible: defaultVisible.get(String(c.id)) ?? false,
    locked: c.meta?.locked,
  }))
}

/**
 * An article's changes from a list (T2, T15 «Artikel»): each opens on the article's page, which
 * holds the article and the version it changes (ADR-061, ADR-056). None for a role that may not
 * change articles (ADR-104); the shelf's only with the module Parts (ADR-258).
 */
export function articleChangesOnItsPage(
  navigate: (to: string) => void,
  articleId: string,
  { canWrite, shelfModule }: { canWrite: boolean; shelfModule: boolean },
): ArticleRowMenuHandlers {
  if (!canWrite) return {}
  const open = (dialog: string) => () => navigate(`${articleHref(articleId)}?dialog=${dialog}`)
  return {
    onEdit: open('edit'),
    onSuccessor: open('successor'),
    onAlternative: open('alternative'),
    onCheck: open('check'),
    onDeactivate: open('deactivate'),
    onActivate: open('activate'),
    ...(shelfModule ? { onKeepOnShelf: open('keep'), onTakeOffShelf: open('takeoff') } : {}),
    onMerge: open('merge'),
  }
}
