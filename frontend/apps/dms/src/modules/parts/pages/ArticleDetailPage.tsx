import { useRef, useState } from 'react'
import { ActionIcon, Alert, Box, Button, Group, SimpleGrid, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BadgeCheck, Cog, Pencil, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { Badge, DetailHeader, DetailTabs, OverviewCard, SpecGrid, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsArticleLocationRead, PartsArticlePriceRead, PartsArticleRead, PartsArticleRefRead, PartsArticleUpdate } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { ArticleDialog } from '../components/ArticleDialog'
import { ArticleChooseDialog, type ChosenArticle } from '../components/ArticleChooseDialog'
import { ArticleRefusal } from '../components/ArticleRefusal'
import { ArticleMergeDialog } from '../components/ArticleMergeDialog'
import { KeepOnShelfDialog, TakeOffShelfDialog } from '../components/ArticleShelfDialogs'
import { ArticleStateDialog, type ArticleStateChange } from '../components/ArticleStateDialog'
import { buildArticleRowMenu } from '../components/articleRowMenu'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDateTime, formatNumber } from '../../../shared/format'
import { articleHref, formatUnitPrice, PARTS_PATH, partsTabPath } from '../partsOptions'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { PageLoading } from '../../../shared/PageLoading'

const TABS = ['overview', 'prices'] as const
type Tab = (typeof TABS)[number]

const DASH = '–'

/** The dialogs of T3, in the URL (ADR-056): T2's row menu opens them here. */
const DIALOGS = ['edit', 'successor', 'alternative', 'check', 'deactivate', 'activate', 'keep', 'takeoff', 'merge'] as const
type ArticleDialogParam = (typeof DIALOGS)[number]
const STATE_CHANGES: readonly string[] = ['check', 'deactivate', 'activate'] satisfies ArticleStateChange[]

/**
 * T3 — the article (KAN-963; slice 2, section 3.1): the header with our number, the group, the unit
 * and the kind; «Übersicht» (the article's own data, where it is kept, its successor, its
 * alternatives) and «Preise» (per location, each with since and by whom; the purchase price only
 * for a reader with «see purchase prices and cost» — the API leaves it out otherwise, check 153).
 * «Bestand», «Bewegungen» and «Einkäufe» come with the shelf (KAN-965) and the purchase order
 * (KAN-1006). The actions are the row menu's (ADR-061): T4, the successor and the alternatives
 * (decision 121), «Als geprüft markieren» (decision 122), deactivate and activate; besides it,
 * «Listenpreis bestätigen» on each location's price card (ruling 220); «Ins Lager nehmen» and «Aus
 * dem Lager nehmen» (module Parts, ADR-258); «Zusammenführen» (ruling 205). The tab and the open
 * dialog live in the URL (ADR-056).
 */
export function ArticleDetailPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { id = '' } = useParams()
  const { activeDealership, entitlements } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  // Starting shelf work is the module Parts' (ADR-258): without it, «Ins Lager nehmen» and «Aus dem Lager nehmen» are hidden.
  const shelfModule = entitlements.includes('parts')
  const navigate = useNavigate()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('parts_articles')
  const [confirming, setConfirming] = useState<string | null>(null)
  const confirmKey = useIdempotencyKey()
  // A refusal is said in the card of the location it concerns.
  const [confirmError, setConfirmError] = useState<{ locationId: string; error: unknown } | null>(null)
  const dialogParam = searchParams.get('dialog')
  const dialog = (DIALOGS as readonly string[]).includes(dialogParam ?? '') ? (dialogParam as ArticleDialogParam) : null
  // The successor or an alternative being saved, and a refusal of it (said in the choosing dialog).
  const [linkSaving, setLinkSaving] = useState(false)
  const [linkError, setLinkError] = useState<unknown>(null)
  // A link taken away on the overview, refused: said above the tabs.
  const [removeError, setRemoveError] = useState<unknown>(null)
  const [removing, setRemoving] = useState(false)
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
    patchSearchParams({ tab: next === 'overview' ? null : next })

  const setDialog = (next: ArticleDialogParam | null) => {
    setLinkError(null)
    patchSearchParams({ dialog: next || null })
  }
  // A dialog closes itself, never the one opened after it (KAN-1719), as on the order's page: an answer comes to the
  // `onSaved` of the render it was sent from, so the address is read as it is then. Another article is another page.
  // The same dialog opened again is another entry of the browser's history, so its `opening` differs.
  const { key: opening } = useLocation()
  const address = useRef({ id, dialog, opening, setDialog })
  address.current = { id, dialog, opening, setDialog }
  const closeDialog = (sent: ArticleDialogParam) => {
    if (address.current.id === id && address.current.dialog === sent && address.current.opening === opening) address.current.setDialog(null)
  }
  const setArticle = (saved: PartsArticleRead) => {
    // An answer made before the article on screen is not shown over it.
    queryClient.setQueryData<PartsArticleRead>(['parts-article', dealershipId, id], (shown) => (shown && saved.version < shown.version ? shown : saved))
    void queryClient.invalidateQueries({ queryKey: ['parts-articles'] })
    // A pair or a successor is read from the other article too: its page reads again.
    void queryClient.invalidateQueries({
      predicate: (query) => query.queryKey[0] === 'parts-article' && query.queryKey[1] === dealershipId && query.queryKey[2] !== id,
    })
    setRemoveError(null)
  }
  // «Neu laden»: the article read again, and what was said about the older copy gone with it.
  const reload = () => {
    setRemoveError(null)
    setConfirmError(null)
    void articleQuery.refetch()
  }
  // Ruling 220: «Listenpreis bestätigen» — the list price in force at the location is still right.
  const confirmListPrice = async (current: PartsArticleRead, locationId: string) => {
    setConfirming(locationId)
    setConfirmError(null)
    try {
      const path = `/dealerships/${dealershipId}/parts/articles/${current.id}/list-price-confirmation`
      const body = { locationId }
      setArticle(await api.post<PartsArticleRead>(path, body, { 'If-Match': String(current.version), ...confirmKey.headers([path, body]) }))
      confirmKey.renew()
    } catch (err) {
      setConfirmError({ locationId, error: err })
    } finally {
      setConfirming(null)
    }
  }

  const patch = (current: PartsArticleRead, body: PartsArticleUpdate) =>
    api.patch<PartsArticleRead>(`/dealerships/${dealershipId}/parts/articles/${current.id}`, body, { 'If-Match': String(current.version) })
  // Decision 121: the successor, or one more alternative.
  const chooseLink = async (current: PartsArticleRead, chosen: ChosenArticle, sent: 'successor' | 'alternative') => {
    setLinkSaving(true)
    setLinkError(null)
    try {
      const body: PartsArticleUpdate =
        sent === 'successor'
          ? { replacedByArticleId: chosen.id }
          : // The pair to make, never the list as read: a pair made since from the other side stays.
            { addAlternativeIds: [chosen.id] }
      setArticle(await patch(current, body))
      closeDialog(sent)
    } catch (err) {
      if (address.current.dialog === sent) setLinkError(err)
    } finally {
      setLinkSaving(false)
    }
  }
  const removeLink = async (current: PartsArticleRead, body: PartsArticleUpdate) => {
    if (removing) return
    setRemoving(true)
    setRemoveError(null)
    try {
      setArticle(await patch(current, body))
    } catch (err) {
      setRemoveError(err)
    } finally {
      setRemoving(false)
    }
  }

  if (articleQuery.isLoading) return <PageLoading shape="record" />
  if (articleQuery.isError || !article) {
    return (
      <Alert color="red" title={t('parts.article.loadError')}>
        {t('parts.article.loadErrorHint')}
      </Alert>
    )
  }

  const changeable = canWrite && !article.mergedInto
  // A dialog from the URL opens only where the menu would offer it: by right, by the merge, by state.
  const offered: Record<ArticleStateChange, boolean> = { check: article.isUnchecked, deactivate: article.isActive, activate: !article.isActive }
  const opens = (which: ArticleDialogParam) =>
    dialog === which &&
    changeable &&
    (which === 'keep' ? shelfModule && !article.inHouse : which === 'takeoff' ? shelfModule && article.kind === 'stock' : true)
  const stateChange =
    changeable && dialog !== null && STATE_CHANGES.includes(dialog) && offered[dialog as ArticleStateChange] ? (dialog as ArticleStateChange) : null
  const ref = (item: PartsArticleRefRead | null, remove?: { label: string; body: PartsArticleUpdate }) =>
    item ? (
      <Group gap={4} wrap="nowrap">
        <Link to={articleHref(item.articleId)}>
          {item.number} · {item.name}
        </Link>
        {remove && changeable && (
          <ActionIcon
            variant="subtle"
            color="gray"
            size="sm"
            aria-label={`${remove.label}: ${item.number}`}
            loading={removing}
            onClick={() => void removeLink(article, remove.body)}
          >
            <X size={14} />
          </ActionIcon>
        )}
      </Group>
    ) : (
      DASH
    )
  // ADR-104: what the role may not write is hidden; a merged article shows it disabled with the reason.
  const handlers = canWrite
    ? {
        onEdit: () => setDialog('edit'),
        onSuccessor: () => setDialog('successor'),
        onAlternative: () => setDialog('alternative'),
        onCheck: () => setDialog('check'),
        onDeactivate: () => setDialog('deactivate'),
        onActivate: () => setDialog('activate'),
        ...(shelfModule ? { onKeepOnShelf: () => setDialog('keep'), onTakeOffShelf: () => setDialog('takeoff') } : {}),
        onMerge: () => setDialog('merge'),
      }
    : {}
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
          changeable ? { label: t('parts.articles.actions.edit'), icon: <Pencil size={16} />, onClick: () => setDialog('edit') } : undefined
        }
        overflowActions={buildArticleRowMenu(t, article, handlers)}
      />

      {article.mergedInto && (
        <Alert color="gray" title={t('parts.article.merged.title')}>
          {t('parts.article.merged.body')} {ref(article.mergedInto)}
        </Alert>
      )}

      {removeError !== null && <ArticleRefusal error={removeError} fallbackKey="parts.state.error" onReload={reload} />}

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
                {
                  label: t('parts.article.fields.replacedBy'),
                  value: ref(article.replacedBy, { label: t('parts.articles.actions.removeSuccessor'), body: { replacedByArticleId: null } }),
                },
                {
                  label: t('parts.article.fields.alternatives'),
                  value:
                    article.alternatives.length === 0 ? (
                      DASH
                    ) : (
                      <Stack gap={2}>
                        {article.alternatives.map((item) => (
                          <span key={item.articleId}>
                            {ref(item, {
                              label: t('parts.articles.actions.removeAlternative'),
                              body: { removeAlternativeIds: [item.articleId] },
                            })}
                          </span>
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
                  <Box mt="sm">
                    <ArticleRefusal error={confirmError.error} fallbackKey="parts.article.prices.confirmError" onReload={reload} />
                  </Box>
                )}
              </OverviewCard>
            ))}
          </SimpleGrid>
        ))}


      <ArticleDialog
        opened={dialog === 'edit' && changeable}
        article={article}
        onClose={() => setDialog(null)}
        onSaved={(saved) => {
          setArticle(saved)
          closeDialog('edit')
        }}
      />
      <ArticleChooseDialog
        opened={(dialog === 'successor' || dialog === 'alternative') && changeable}
        title={t(dialog === 'successor' ? 'parts.choose.successorTitle' : 'parts.choose.alternativeTitle')}
        onClose={() => setDialog(null)}
        onChosen={(chosen) => void chooseLink(article, chosen, dialog === 'successor' ? 'successor' : 'alternative')}
        exclude={[article.id, ...(dialog === 'alternative' ? article.alternatives.map((item) => item.articleId) : [])]}
        saving={linkSaving}
        error={linkError}
        errorKey="parts.state.error"
        onReload={() => {
          setLinkError(null)
          reload()
        }}
      />
      <ArticleStateDialog
        change={stateChange}
        article={article}
        onClose={() => setDialog(null)}
        onSaved={(saved) => {
          setArticle(saved)
          if (stateChange) closeDialog(stateChange)
        }}
        onReload={reload}
      />
      <KeepOnShelfDialog
        opened={opens('keep')}
        article={article}
        onClose={() => setDialog(null)}
        onSaved={(saved) => {
          setArticle(saved)
          closeDialog('keep')
        }}
        onReload={reload}
      />
      <TakeOffShelfDialog
        opened={opens('takeoff')}
        article={article}
        onClose={() => setDialog(null)}
        onSaved={(saved) => {
          setArticle(saved)
          closeDialog('takeoff')
        }}
        onReload={reload}
      />
      <ArticleMergeDialog
        opened={opens('merge')}
        article={article}
        onClose={() => setDialog(null)}
        onMerged={(survivor) => {
          // Both articles changed: the one that stays is shown, the other reads again (it names the survivor now).
          queryClient.setQueryData(['parts-article', dealershipId, survivor.id], survivor)
          void queryClient.invalidateQueries({ queryKey: ['parts-articles'] })
          void queryClient.invalidateQueries({
            predicate: (query) => query.queryKey[0] === 'parts-article' && query.queryKey[1] === dealershipId && query.queryKey[2] !== survivor.id,
          })
          if (survivor.id === id) closeDialog('merge')
          else if (address.current.id === id) navigate(articleHref(survivor.id), { replace: true })
        }}
        onReload={reload}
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
