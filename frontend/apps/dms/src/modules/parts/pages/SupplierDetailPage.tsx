import { Alert, Group, Loader, Stack, Text, UnstyledButton } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2, Pencil } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge, DetailHeader, DetailTabs, OverviewCard, slate, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsArticlePage, PartsSupplierRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { SupplierDialog } from '../components/SupplierDialog'
import { SupplierPartsCard } from '../components/SupplierPartsCard'
import { buildSupplierRowMenu } from '../components/supplierRowMenu'
import { articleHref, contactHref, PARTS_PATH, partsTabPath } from '../partsOptions'

const TABS = ['parts', 'articles'] as const
type Tab = (typeof TABS)[number]
const ARTICLES_SHOWN = 100

/**
 * T15 — a supplier (KAN-963; slice 2, section 3.2, rulings 199 and 204), addressed by his contact.
 * The header names him with our customer number there; «Teile» holds what Parts keeps about him and
 * «Artikel» the articles with a number of his. «Bearbeiten» is the alternative action (ADR-061), for
 * the role that changes articles (ruling 204; hidden otherwise, ADR-104); a contact that lost the
 * role is read only. His purchase orders and returns, and «Lieferung erfassen», come with them
 * (KAN-966, KAN-967). Tab and dialog live in the URL (ADR-056).
 */
export function SupplierDetailPage() {
  const { t } = useTranslation()
  const { contactId = '' } = useParams()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const canWrite = useCanWrite('parts_articles')
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const tabParam = searchParams.get('tab')
  const tab: Tab = tabParam && (TABS as readonly string[]).includes(tabParam) ? (tabParam as Tab) : 'parts'
  const editOpen = searchParams.get('dialog') === 'edit'

  const supplierQuery = useQuery({
    queryKey: ['parts-supplier', dealershipId, contactId],
    queryFn: () => api.get<PartsSupplierRead>(`/dealerships/${dealershipId}/parts/suppliers/${contactId}`),
    enabled: dealershipId !== '' && contactId !== '',
  })
  const articlesQuery = useQuery({
    queryKey: ['parts-articles', dealershipId, 'supplier', contactId],
    queryFn: () =>
      api.get<PartsArticlePage>(
        `/dealerships/${dealershipId}/parts/articles?${new URLSearchParams({ supplierContactId: contactId, limit: String(ARTICLES_SHOWN) }).toString()}`,
      ),
    enabled: dealershipId !== '' && contactId !== '',
  })
  const supplier = supplierQuery.data
  useSetBreadcrumb([
    { label: t('shell.nav.parts'), href: PARTS_PATH },
    { label: t('parts.tabs.suppliers'), href: partsTabPath('suppliers') },
    supplier?.name ?? contactId,
  ])

  const setParam = (key: 'tab' | 'dialog', value: string | null) =>
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev)
        if (value) params.set(key, value)
        else params.delete(key)
        return params
      },
      { replace: true },
    )

  if (supplierQuery.isLoading) return <Loader />
  if (supplierQuery.isError || !supplier) {
    return (
      <Alert color="red" title={t('parts.supplier.loadError')}>
        {t('parts.supplier.loadErrorHint')}
      </Alert>
    )
  }

  const changeable = canWrite && supplier.isSupplier
  const articles = articlesQuery.data
  return (
    <Stack gap="lg">
      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<Building2 size={24} />}
        title={supplier.name}
        businessKey={supplier.accountNumber ? t('parts.supplier.accountNumberInline', { number: supplier.accountNumber }) : ''}
        badges={
          supplier.isSupplier ? (
            <Badge tone="slate" dot>
              {t('parts.supplier.badge')}
            </Badge>
          ) : (
            <Badge tone="warning">{t('parts.supplier.notSupplierBadge')}</Badge>
          )
        }
        alternativeAction={changeable ? { label: t('parts.supplier.edit'), icon: <Pencil size={16} />, onClick: () => setParam('dialog', 'edit') } : undefined}
        overflowActions={buildSupplierRowMenu(t, supplier, {
          onEdit: canWrite ? () => setParam('dialog', 'edit') : undefined,
          onOpenContact: () => navigate(contactHref(supplier.contactId)),
        })}
      />

      {!supplier.isSupplier && <Alert color="yellow">{t('parts.supplier.notSupplier')}</Alert>}

      <DetailTabs
        tabs={[
          { id: 'parts', label: t('parts.supplier.tabs.parts') },
          { id: 'articles', label: t('parts.supplier.tabs.articles'), count: articles?.total },
        ]}
        activeTab={tab}
        onTabChange={(next) => setParam('tab', next === 'parts' ? null : next)}
      />

      {tab === 'parts' && <SupplierPartsCard supplier={supplier} />}

      {tab === 'articles' && (
        <OverviewCard title={t('parts.supplier.tabs.articles')}>
          {articlesQuery.isLoading ? (
            <Loader size="sm" />
          ) : articlesQuery.isError ? (
            <Alert color="red">{t('parts.supplier.articlesError')}</Alert>
          ) : !articles || articles.items.length === 0 ? (
            <Text c="dimmed" fz="sm">
              {t('parts.supplier.noArticles')}
            </Text>
          ) : (
            <Stack gap={0}>
              {articles.items.map((item) => (
                <UnstyledButton
                  key={item.id}
                  component={Link}
                  to={articleHref(item.id)}
                  py="xs"
                  style={{ display: 'block', borderBottom: `1px solid ${slate[1]}` }}
                >
                  <Group gap={8} wrap="nowrap">
                    <Text ff="monospace" fz="sm">
                      {item.number}
                    </Text>
                    <Text fz="sm" fw={600}>
                      {item.name}
                    </Text>
                    {item.articleGroupName && (
                      <Text c="dimmed" fz="sm">
                        {item.articleGroupName}
                      </Text>
                    )}
                  </Group>
                </UnstyledButton>
              ))}
              {articles.total > articles.items.length && (
                <Text c="dimmed" fz="xs" mt="sm">
                  {t('parts.supplier.articlesShown', { shown: articles.items.length, total: articles.total })}
                </Text>
              )}
            </Stack>
          )}
        </OverviewCard>
      )}

      <SupplierDialog
        opened={editOpen && changeable}
        supplier={supplier}
        onClose={() => setParam('dialog', null)}
        onSaved={(saved) => {
          queryClient.setQueryData(['parts-supplier', dealershipId, contactId], saved)
          void queryClient.invalidateQueries({ queryKey: ['parts-suppliers'] })
          setParam('dialog', null)
        }}
        onReload={() => void supplierQuery.refetch()}
      />
    </Stack>
  )
}
