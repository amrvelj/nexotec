import { useEffect, useState } from 'react'
import { Modal, Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Picker, useHoldWhileSending, type PickerRow } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsArticlePage, PartsArticleRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { ArticleDialog } from './ArticleDialog'
import { ArticleRefusal } from './ArticleRefusal'

export interface ChosenArticle {
  id: string
  number: string
  name: string
}

interface ArticleChooseDialogProps {
  opened: boolean
  title: string
  onClose: () => void
  /** The article chosen; the caller saves what it is chosen for and closes the dialog. */
  onChosen: (article: ChosenArticle) => void
  /** Articles not offered: the article itself, the ones it names already. */
  exclude: readonly string[]
  /** The caller's save is running. */
  saving?: boolean
  /** The caller's save was refused: said in the dialog, which stays open. */
  error?: unknown
  /** The fallback sentence for `error`. */
  errorKey: string
  /** Reads the article again after a stale version (`error` a 409 naming the current one). */
  onReload: () => void
}

/**
 * «Which article?» (KAN-963, T3): the successor or an alternative of an article (decision 121).
 * The kit's Picker over the articles list's search (decision 141: number, name, manufacturer's
 * number, a supplier's number, storage place), with T4 as its create path — the same dialog,
 * never a thinner copy. It leaves out the articles the caller names (the article itself, the
 * alternatives it has); whether the one chosen may be linked (a circle of successors, a merged
 * one) is the server's answer when the caller saves.
 */
export function ArticleChooseDialog({ opened, title, onClose, onChosen, exclude, saving, error, errorKey, onReload }: ArticleChooseDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const [query, setQuery] = useState('')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  const [createOpen, setCreateOpen] = useState(false)

  useEffect(() => {
    if (opened) setQuery('')
  }, [opened])

  const search = useQuery({
    queryKey: ['parts-article-choose', dealershipId, debouncedQuery],
    queryFn: () =>
      api.get<PartsArticlePage>(
        // Ten rows after the ones left out, so leaving them out does not empty the list.
        `/dealerships/${dealershipId}/parts/articles?${new URLSearchParams({ q: debouncedQuery, limit: String(Math.min(10 + exclude.length, 60)) }).toString()}`,
      ),
    enabled: opened && dealershipId !== '' && debouncedQuery.trim().length > 0,
  })

  const rows: PickerRow[] = (search.data?.items ?? [])
    .filter((item) => !exclude.includes(item.id))
    .slice(0, 10)
    .map((item) => ({ id: item.id, identifier: item.number, label: item.name, sublabel: item.articleGroupName ?? undefined }))
  const choose = (row: PickerRow) => {
    if (saving) return
    onChosen({ id: row.id, number: row.identifier ?? '', name: row.label })
  }

  // KAN-1700: the caller's save is sent from here, so its refusal is read here.
  const shown = opened && !createOpen
  const hold = useHoldWhileSending({ opened: shown, submitting: Boolean(saving), onClose })

  return (
    <>
      <Modal opened={shown} onClose={hold.close} closeButtonProps={hold.closeButtonProps} title={title}>
        <Stack gap="sm">
          {hold.noAnswer}
          {error != null && <ArticleRefusal error={error} fallbackKey={errorKey} onReload={onReload} />}
          <Picker
            rows={rows}
            query={query}
            onQueryChange={setQuery}
            onSelect={choose}
            loading={search.isFetching || saving}
            inputLabel={t('parts.choose.searchLabel')}
            placeholder={t('parts.choose.placeholder')}
            promptLabel={t('parts.choose.placeholder')}
            emptyLabel={search.isError ? t('parts.choose.searchError') : t('parts.choose.noMatches')}
            onCreateNew={() => setCreateOpen(true)}
            createLabel={t('parts.articles.newArticle')}
            autoFocus
          />
        </Stack>
      </Modal>
      <ArticleDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onSaved={(created: PartsArticleRead) => {
          setCreateOpen(false)
          onChosen({ id: created.id, number: created.number, name: created.name })
        }}
      />
    </>
  )
}
