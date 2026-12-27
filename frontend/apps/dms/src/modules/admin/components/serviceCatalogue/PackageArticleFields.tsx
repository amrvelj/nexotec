import { useState } from 'react'
import { Anchor, Group, NumberInput, Stack, Text, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, SearchPicker, type SearchPickerColumn } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { PackageArticleChoice } from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { fitsUnit } from './packageQuantity'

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

/** The hit table's columns: our number, the name, the unit. */
const HIT_COLUMNS: SearchPickerColumn<PackageArticleChoice>[] = [
  { key: 'number', mono: true, render: (hit) => hit.number },
  { key: 'name', render: (hit) => hit.name },
  { key: 'unit', dimmed: true, render: (hit) => hit.unitName },
]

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
  quantity: quantityEntry,
  text,
  showMissing,
  onChange,
}: {
  dealershipId: string
  position: number
  article: ChosenArticle | null
  quantity: NumberEntry
  text: string
  showMissing: boolean
  onChange: (change: { article?: ChosenArticle | null; quantity?: NumberEntry; text?: string }) => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const quantity = figureOf(quantityEntry)
  const [query, setQuery] = useState('')
  const [searching, setSearching] = useState(article === null)
  // The search waits for a pause in typing, as D13's does (KAN-1142: the kit's SearchPicker).
  const [q] = useDebouncedValue(query.trim(), 300)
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
    const next = !hit.unitTakesDecimals && quantity !== '' ? Math.max(1, Math.ceil(quantity)) : quantityEntry
    onChange({ article: chosen, quantity: next })
    setSearching(false)
    setQuery('')
  }

  const hits = search.data ?? []
  const missingArticle = showMissing && article === null ? t('serviceCatalogue.missing.article') : undefined
  const missingQuantity = !showMissing
    ? undefined
    : quantity === '' || quantity <= 0
      ? t('serviceCatalogue.missing.quantity')
      : fitsUnit(article, quantity)
        ? undefined
        : t('common.wholeNumber')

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
          <SearchPicker<PackageArticleChoice>
            label={t('serviceCatalogue.dialog.articleSearch')}
            placeholder={t('serviceCatalogue.dialog.articleSearchPlaceholder')}
            required
            query={query}
            onQueryChange={setQuery}
            searching={search.isFetching}
            error={search.isError ? t('serviceCatalogue.dialog.articleSearchError') : missingArticle}
            answered={q !== '' && search.isSuccess}
            emptyLabel={t('serviceCatalogue.dialog.noArticleHits')}
            hits={hits}
            hitKey={(hit) => hit.articleId}
            onPick={choose}
            columns={HIT_COLUMNS}
            maxHeight={200}
            hitsTestId="package-article-hits"
          />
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
          decimalScale={3}
          decimalSeparator="."
          thousandSeparator="'"
          rightSection={article?.unitName ? <Text fz="xs">{article.unitName}</Text> : null}
          rightSectionWidth={48}
          value={quantityEntry}
          onChange={(value) => onChange({ quantity: value })}
          error={missingQuantity}
        />
      </Group>
    </Stack>
  )
}
