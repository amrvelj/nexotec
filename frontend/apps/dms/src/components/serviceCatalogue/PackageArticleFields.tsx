import { useEffect, useState } from 'react'
import { Anchor, Group, Loader, NumberInput, Paper, Stack, Table, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import { api } from '../../api/client'
import type { PackageArticleChoice } from '../../api/types'
import { useFieldHint } from '../../hooks/useFieldHint'

/** An article as a package row holds it: chosen in the search, or as the package names it. */
export interface ChosenArticle {
  articleId: string
  number: string
  name: string
  unitName: string | null
  unitTakesDecimals: boolean
  /** False: the article is inactive now — the package keeps it, a job refuses it. */
  active: boolean
}

/** The search waits for a pause in typing, as D13's does. */
function useDebounced(value: string, delayMs = 300): string {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])
  return debounced
}

/**
 * KAN-964 PR-6 — an article position of a service package (slice 2, section 3.10; check 151):
 * the article, found by the Betrieb's article search (decision 141's rule, the server's), and a
 * quantity in its unit — whole numbers for a unit without decimals (the server refuses any other,
 * `parts_quantity_not_whole`). The text is optional: empty, the job takes the article's name.
 * No price here: the job prices the article on the day it is put on (the price of that day).
 */
export function PackageArticleFields({
  dealershipId,
  position,
  article,
  quantity,
  text,
  showMissing,
  onChange,
}: {
  dealershipId: string
  position: number
  article: ChosenArticle | null
  quantity: number | ''
  text: string
  showMissing: boolean
  onChange: (change: { article?: ChosenArticle | null; quantity?: number | ''; text?: string }) => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const [query, setQuery] = useState('')
  const [searching, setSearching] = useState(article === null)
  const q = useDebounced(query.trim())
  const search = useQuery({
    queryKey: ['service-catalogue', dealershipId, 'articles', q],
    queryFn: () =>
      api.get<PackageArticleChoice[]>(
        `/dealerships/${dealershipId}/aftersales/service-packages/articles?${new URLSearchParams({ q }).toString()}`,
      ),
    enabled: searching && q !== '',
  })

  const choose = (hit: PackageArticleChoice) => {
    const chosen: ChosenArticle = {
      articleId: hit.articleId,
      number: hit.number,
      name: hit.name,
      unitName: hit.unitName,
      unitTakesDecimals: hit.unitTakesDecimals,
      active: true,
    }
    // A unit without decimals takes whole numbers: a fraction typed before is rounded up, never down.
    const next = !hit.unitTakesDecimals && typeof quantity === 'number' ? Math.max(1, Math.ceil(quantity)) : quantity
    onChange({ article: chosen, quantity: next })
    setSearching(false)
    setQuery('')
  }

  const hits = search.data ?? []
  const missingArticle = showMissing && article === null ? t('serviceCatalogue.missing.article') : undefined
  const missingQuantity =
    showMissing && (quantity === '' || quantity <= 0) ? t('serviceCatalogue.missing.quantity') : undefined

  return (
    <Stack gap="xs">
      {article && !searching ? (
        <Group justify="space-between" wrap="nowrap" data-testid={`package-article-${position}`}>
          <Group gap="xs" wrap="nowrap">
            <Text fz="sm" ff="monospace">
              {article.number}
            </Text>
            <Text fz="sm" fw={500}>
              {article.name}
            </Text>
            {!article.active && <Badge tone="warning">{t('serviceCatalogue.dialog.articleInactive')}</Badge>}
          </Group>
          <Anchor component="button" type="button" fz="xs" onClick={() => setSearching(true)}>
            {t('serviceCatalogue.dialog.otherArticle')}
          </Anchor>
        </Group>
      ) : (
        <Stack gap="xs">
          <TextInput
            label={t('serviceCatalogue.dialog.articleSearch')}
            placeholder={t('serviceCatalogue.dialog.articleSearchPlaceholder')}
            required
            value={query}
            onChange={(event) => setQuery(event.currentTarget.value)}
            rightSection={search.isFetching ? <Loader size="xs" /> : null}
            error={search.isError ? t('serviceCatalogue.dialog.articleSearchError') : missingArticle}
            data-autofocus
          />
          {q !== '' && search.isSuccess && hits.length === 0 && (
            <Text fz="xs" c="dimmed">
              {t('serviceCatalogue.dialog.noArticleHits')}
            </Text>
          )}
          {hits.length > 0 && (
            <Paper withBorder radius="sm" mah={200} style={{ overflowY: 'auto' }}>
              <Table highlightOnHover verticalSpacing={6} data-testid="package-article-hits">
                <Table.Tbody>
                  {hits.map((hit) => (
                    <Table.Tr key={hit.articleId} onClick={() => choose(hit)} style={{ cursor: 'pointer' }}>
                      <Table.Td ff="monospace">{hit.number}</Table.Td>
                      <Table.Td>{hit.name}</Table.Td>
                      <Table.Td c="dimmed">{hit.unitName}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Paper>
          )}
        </Stack>
      )}
      <Group grow align="flex-start">
        <TextInput
          {...hint(t('serviceCatalogue.dialog.text'), t('serviceCatalogue.dialog.articleTextHint'))}
          maxLength={1000}
          placeholder={article?.name}
          value={text}
          onChange={(event) => onChange({ text: event.currentTarget.value })}
        />
        <NumberInput
          label={t('serviceCatalogue.dialog.quantity')}
          required
          min={0}
          decimalScale={article && !article.unitTakesDecimals ? 0 : 3}
          decimalSeparator="."
          thousandSeparator="'"
          allowNegative={false}
          rightSection={article?.unitName ? <Text fz="xs">{article.unitName}</Text> : null}
          rightSectionWidth={48}
          value={quantity}
          onChange={(value) => onChange({ quantity: typeof value === 'number' ? value : '' })}
          error={missingQuantity}
        />
      </Group>
    </Stack>
  )
}
