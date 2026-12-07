import { useState } from 'react'
import { Alert, Button, Group, Loader, SimpleGrid, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BadgeCheck, Cog, Pencil } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Badge, DetailHeader, DetailTabs, OverviewCard, SpecGrid, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsArticleLocationRead, PartsArticlePriceRead, PartsArticleRead, PartsArticleRefRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { ArticleDialog } from '../components/ArticleDialog'
import { buildArticleRowMenu } from '../components/articleRowMenu'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDateTime, formatNumber } from '../../../utils/format'
import { articleHref, formatUnitPrice, PARTS_PATH, partsTabPath } from '../partsOptions'

const TABS = ['overview', 'prices'] as const
type Tab = (typeof TABS)[number]

const DASH = '–'

/**
 * T3 — the article (KAN-963; slice 2, section 3.1): the header with our number, the group, the unit
 * and the kind; «Übersicht» (the article's own data, where it is kept, its successor, its
 * alternatives) and «Preise» (per location, each with since and by whom; the purchase price only
 * for a reader with «see purchase prices and cost» — the API leaves it out otherwise, check 153).
 * «Bestand», «Bewegungen» and «Einkäufe» come with the shelf (KAN-965) and the purchase order
 * (KAN-1006); the actions (edit, keep on the shelf, merge, confirm the list price) with this
 * ticket's next pull request. The tab lives in the URL (ADR-056).
 */
export function ArticleDetailPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { id = '' } = useParams()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('parts_articles')
  const [confirming, setConfirming] = useState<string | null>(null)
  // A refusal is said in the card of the location it concerns.
  const [confirmError, setConfirmError] = useState<{ locationId: string; error: unknown } | null>(null)
  const editOpen = searchParams.get('dialog') === 'edit'
  const tabParam = searchParams.get('tab')
  const tab: Tab = tabParam && (TABS as readonly string[]).includes(tabParam) ? (tabParam as Tab) : 'overview'

  const articleQuery = useQuery({
    queryKey: ['parts-article', dealershipId, id],
    queryFn: () => api.get<PartsArticleRead>(`/dealerships/${dealershipId}/parts/articles/${id}`),
    enabled: dealershipId !== '' && id !== '',
  })
  const article = articleQuery.data
  useSetBreadcrumb([
    { label: t('shell.nav.parts'), href: PARTS_PATH },
    { label: t('parts.tabs.articles'), href: partsTabPath('articles') },
    article?.number ?? id,
  ])

  const showTab = (next: Tab) =>
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev)
        if (next === 'overview') params.delete('tab')
        else params.set('tab', next)
        return params
      },
      { replace: true },
    )

  const setDialog = (open: boolean) =>
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev)
        if (open) params.set('dialog', 'edit')
        else params.delete('dialog')
        return params
      },
      { replace: true },
    )
  const setArticle = (saved: PartsArticleRead) => {
    queryClient.setQueryData(['parts-article', dealershipId, id], saved)
    void queryClient.invalidateQueries({ queryKey: ['parts-articles'] })
  }
  // Ruling 220: «Listenpreis bestätigen» — the list price in force at the location is still right.
  const confirmListPrice = async (current: PartsArticleRead, locationId: string) => {
    setConfirming(locationId)
    setConfirmError(null)
    try {
      setArticle(
        await api.post<PartsArticleRead>(
          `/dealerships/${dealershipId}/parts/articles/${current.id}/list-price-confirmation`,
          { locationId },
          { 'If-Match': String(current.version) },
        ),
      )
    } catch (err) {
      setConfirmError({ locationId, error: err })
    } finally {
      setConfirming(null)
    }
  }

  if (articleQuery.isLoading) return <Loader />
  if (articleQuery.isError || !article) {
    return (
      <Alert color="red" title={t('parts.article.loadError')}>
        {t('parts.article.loadErrorHint')}
      </Alert>
    )
  }

  const ref = (item: PartsArticleRefRead | null) =>
    item ? (
      <Link to={articleHref(item.articleId)}>
        {item.number} · {item.name}
      </Link>
    ) : (
      DASH
    )
  const pack =
    article.purchaseUnitName && article.purchaseUnitContent
      ? t('parts.article.pack', {
          name: article.purchaseUnitName,
          content: formatNumber(Number(article.purchaseUnitContent)),
          unit: article.unitName ?? '',
        })
      : DASH

  return (
    <Stack gap="lg">
      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<Cog size={24} />}
        title={article.name}
        businessKey={[article.number, article.articleGroupName, article.unitName].filter(Boolean).join(' · ')}
        badges={
          <>
            <Badge tone={article.kind === 'stock' ? 'success' : 'slate'} dot>
              {t(`parts.article.kind.${article.kind}`)}
            </Badge>
            {article.isListPriceOld && <Badge tone="warning">{t('parts.articles.marks.listPriceOld')}</Badge>}
            {article.isUnchecked && <Badge tone="informational">{t('parts.articles.marks.unchecked')}</Badge>}
            {!article.isActive && <Badge tone="slate">{t('parts.articles.marks.inactive')}</Badge>}
            {article.inHouse && <Badge tone="slate">{t('parts.article.inHouse')}</Badge>}
          </>
        }
        // ADR-061: no primary yet (the shelf's «Bestand korrigieren» comes with KAN-965); the alternative
        // is T4, an action the role may not write is hidden (ADR-104); the overflow is the row menu.
        alternativeAction={
          canWrite && !article.mergedInto
            ? { label: t('parts.articles.actions.edit'), icon: <Pencil size={16} />, onClick: () => setDialog(true) }
            : undefined
        }
        overflowActions={buildArticleRowMenu(t, article, { onEdit: canWrite ? () => setDialog(true) : undefined })}
      />

      {article.mergedInto && (
        <Alert color="gray" title={t('parts.article.merged.title')}>
          {t('parts.article.merged.body')} {ref(article.mergedInto)}
        </Alert>
      )}

      <DetailTabs
        tabs={[
          { id: 'overview', label: t('parts.article.tabs.overview') },
          { id: 'prices', label: t('parts.article.tabs.prices'), count: article.locations.length },
        ]}
        activeTab={tab}
        onTabChange={(next) => showTab(next as Tab)}
      />

      {tab === 'overview' && (
        <Stack gap="md">
          <OverviewCard title={t('parts.article.tabs.overview')}>
            <SpecGrid
              columns={3}
              items={[
                { label: t('parts.article.fields.articleGroup'), value: article.articleGroupName ?? DASH },
                { label: t('parts.article.fields.unit'), value: article.unitName ?? DASH },
                { label: t('parts.article.fields.manufacturer'), value: article.manufacturer ?? DASH },
                { label: t('parts.article.fields.manufacturerNumber'), value: article.manufacturerNumber ?? DASH },
                {
                  label: t('parts.article.fields.supplierNumbers'),
                  value:
                    article.supplierNumbers.length === 0
                      ? DASH
                      : article.supplierNumbers
                          .map((item) => t('parts.article.fields.supplierNumber', { supplier: item.supplierName, number: item.number }))
                          .join(', '),
                },
                { label: t('parts.article.fields.pack'), value: pack },
                { label: t('parts.article.fields.replacedBy'), value: ref(article.replacedBy) },
                {
                  label: t('parts.article.fields.alternatives'),
                  value:
                    article.alternatives.length === 0 ? (
                      DASH
                    ) : (
                      <Stack gap={2}>
                        {article.alternatives.map((item) => (
                          <span key={item.articleId}>{ref(item)}</span>
                        ))}
                      </Stack>
                    ),
                },
              ]}
            />
          </OverviewCard>
          {article.locations.some((location) => location.shelf !== null) && (
            <OverviewCard title={t('parts.article.shelf.title')}>
              <SpecGrid
                columns={3}
                items={article.locations.flatMap((location) => (location.shelf ? shelfItems(t, location) : []))}
              />
            </OverviewCard>
          )}
        </Stack>
      )}

      {tab === 'prices' &&
        (article.locations.length === 0 ? (
          <Text c="dimmed">{t('parts.article.prices.none')}</Text>
        ) : (
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            {article.locations.map((location) => (
              <OverviewCard
                key={location.locationId}
                title={location.locationName}
                badge={location.listPriceOld ? <Badge tone="warning">{t('parts.articles.marks.listPriceOld')}</Badge> : undefined}
              >
                <SpecGrid
                  columns={1}
                  items={[
                    // Check 153: without the right the API sends no purchase block at all.
                    ...(location.purchase
                      ? [{ label: t('parts.article.prices.purchase'), value: priceText(t, location.purchase.price, locale) }]
                      : []),
                    { label: t('parts.article.prices.list'), value: priceText(t, location.listPrice, locale) },
                    { label: t('parts.article.prices.manual'), value: priceText(t, location.manualPrice, locale) },
                    {
                      label: t('parts.article.prices.sales'),
                      value: location.salesPrice ? (
                        <Group gap={6}>
                          <span>{formatUnitPrice(location.salesPrice.amount)}</span>
                          <Text span c="dimmed" fz="xs">
                            {t(`parts.article.prices.source.${location.salesPrice.source}`)} ·{' '}
                            {t(`parts.article.prices.entered.${location.salesPrice.entered}`)}
                          </Text>
                        </Group>
                      ) : location.purchase ? (
                        t('parts.article.prices.noSalesPrice')
                      ) : (
                        // A reader without «see purchase prices» gets no proposal worked out from one
                        // (check 153): «no price» would not be true for them.
                        DASH
                      ),
                    },
                  ]}
                />
                {canWrite && location.listPrice && !article.mergedInto && (
                  <Group mt="sm">
                    <Button
                      size="xs"
                      variant={location.listPriceOld ? 'filled' : 'default'}
                      leftSection={<BadgeCheck size={14} />}
                      loading={confirming === location.locationId}
                      onClick={() => void confirmListPrice(article, location.locationId)}
                    >
                      {t('parts.article.prices.confirmList')}
                    </Button>
                  </Group>
                )}
                {confirmError?.locationId === location.locationId && (
                  <Alert color="red" mt="sm">
                    {apiRefusalText(t, confirmError.error, 'parts.article.prices.confirmError')}
                  </Alert>
                )}
              </OverviewCard>
            ))}
          </SimpleGrid>
        ))}


      <ArticleDialog
        opened={editOpen && !article.mergedInto}
        article={article}
        onClose={() => setDialog(false)}
        onSaved={(saved) => {
          setArticle(saved)
          setDialog(false)
        }}
      />
    </Stack>
  )
}

type Translate = (key: string, options?: Record<string, unknown>) => string

function shelfItems(t: Translate, location: PartsArticleLocationRead) {
  const shelf = location.shelf!
  const level = (value: string | null) => (value === null ? DASH : formatNumber(Number(value)))
  return [
    { label: t('parts.article.shelf.storagePlace', { location: location.locationName }), value: shelf.storagePlace },
    { label: t('parts.article.shelf.levels'), value: `${level(shelf.minimum)} / ${level(shelf.target)}` },
    { label: t('parts.article.shelf.preferredSupplier'), value: shelf.preferredSupplierName ?? DASH },
  ]
}

function priceText(t: Translate, price: PartsArticlePriceRead | null | undefined, locale: string) {
  if (!price) return DASH
  return (
    <Stack gap={0}>
      <span>
        {formatUnitPrice(price.amount)}
        {price.entered ? ` · ${t(`parts.article.prices.entered.${price.entered}`)}` : ''}
      </span>
      <Text span c="dimmed" fz="xs">
        {t('parts.article.prices.since', { date: formatDateTime(price.since, locale), name: price.byName ?? DASH })}
      </Text>
    </Stack>
  )
}
