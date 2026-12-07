import { Alert, Button, Group, Loader, Stack, Text, Title, UnstyledButton } from '@mantine/core'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { OverviewCard, slate } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsSupplierPage } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { supplierHref } from '../partsOptions'

const PAGE = 50

/**
 * T14 — the suppliers (KAN-963; slice 2, section 3.2, ruling 199): the group's company contacts
 * holding the role «supplier», with our customer number there and «order by». A contact that
 * lost the role leaves the list (what Parts kept about it stays readable on T15). The open
 * purchase orders and returns the design shows come with them (KAN-966, KAN-967). The list is
 * the server's, page by page (the cursor is Contact's).
 */
export function SuppliersListPage() {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const pages = useInfiniteQuery({
    queryKey: ['parts-suppliers', dealershipId, 'list'],
    queryFn: ({ pageParam }) =>
      api.get<PartsSupplierPage>(
        `/dealerships/${dealershipId}/parts/suppliers?${new URLSearchParams({ limit: String(PAGE), ...(pageParam ? { cursor: pageParam } : {}) }).toString()}`,
      ),
    initialPageParam: '',
    getNextPageParam: (last) => last.nextCursor ?? undefined,
    enabled: dealershipId !== '',
  })
  const items = pages.data?.pages.flatMap((page) => page.items) ?? []
  const total = pages.data?.pages[0]?.total ?? 0

  return (
    <Stack gap="md">
      <div>
        <Title order={2}>{t('parts.suppliers.title')}</Title>
        <Text c="dimmed" fz="sm">
          {t('parts.suppliers.subtitle')}
        </Text>
      </div>
      <OverviewCard title={t('parts.suppliers.title')}>
        {pages.isLoading ? (
          <Loader size="sm" />
        ) : pages.isError ? (
          <Alert color="red">{t('parts.suppliers.loadError')}</Alert>
        ) : items.length === 0 ? (
          <Text c="dimmed" fz="sm">
            {t('parts.suppliers.none')}
          </Text>
        ) : (
          <Stack gap={0}>
            {items.map((supplier) => (
              <UnstyledButton
                key={supplier.contactId}
                component={Link}
                to={supplierHref(supplier.contactId)}
                py="xs"
                style={{ display: 'block', borderBottom: `1px solid ${slate[1]}` }}
              >
                <Group gap={6} wrap="nowrap">
                  <Text fw={600} fz="sm">
                    {supplier.name}
                  </Text>
                  {supplier.accountNumber && (
                    <Text c="dimmed" fz="sm">
                      {t('parts.supplier.accountNumberInline', { number: supplier.accountNumber })}
                    </Text>
                  )}
                </Group>
                {supplier.orderCutoff && (
                  <Text c="dimmed" fz="sm">
                    {t('parts.supplier.orderCutoffInline', { cutoff: supplier.orderCutoff })}
                  </Text>
                )}
              </UnstyledButton>
            ))}
          </Stack>
        )}
        {pages.hasNextPage && (
          <Group mt="sm">
            <Button variant="default" size="xs" loading={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
              {t('parts.suppliers.more')}
            </Button>
          </Group>
        )}
        {items.length > 0 && (
          <Text c="dimmed" fz="xs" mt="sm">
            {t('parts.suppliers.shown', { shown: items.length, total })}
          </Text>
        )}
        <Text c="dimmed" fz="xs" mt="sm">
          {t('parts.suppliers.note')}
        </Text>
      </OverviewCard>
    </Stack>
  )
}
