import { useEffect, useState } from 'react'
import { Loader, Radio, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsArticleRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { ArticleChooseDialog, type ChosenArticle } from './ArticleChooseDialog'
import { ArticleRefusal } from './ArticleRefusal'

interface ArticleMergeDialogProps {
  opened: boolean
  article: PartsArticleRead
  onClose: () => void
  /** The article that stays, as the merge answered. */
  onMerged: (survivor: PartsArticleRead) => void
  /** Reads the article again after a stale version. */
  onReload: () => void
}

type Stays = 'this' | 'other'

/**
 * «Zusammenführen» (KAN-963, T3; decision 178, ruling 205): two articles that are one become one.
 * First the other article is found (the picker over the search); then the user says which of the
 * two stays and is told what happens. The merge is sent to the one that stays, with both
 * versions as read: this one's from the page, the other's read when it was chosen. A refusal
 * (different units, a shelf without the module Parts) is said in its sentence.
 */
export function ArticleMergeDialog({ opened, article, onClose, onMerged, onReload }: ArticleMergeDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const [chosen, setChosen] = useState<ChosenArticle | null>(null)
  const [stays, setStays] = useState<Stays>('this')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (!opened) return
    setChosen(null)
    setStays('this')
    setError(null)
  }, [opened, article.id])

  // The other article as it stands: its version goes with the merge.
  const other = useQuery({
    queryKey: ['parts-article', dealershipId, chosen?.id ?? ''],
    queryFn: () => api.get<PartsArticleRead>(`/dealerships/${dealershipId}/parts/articles/${chosen!.id}`),
    enabled: opened && chosen !== null,
    // Read when chosen, whatever a page of it left in the cache: its version goes with the merge
    // (the button waits while it is read).
    staleTime: 0,
    refetchOnMount: 'always',
  })

  const submit = async () => {
    if (!other.data) return
    const [survivor, merged] = stays === 'this' ? [article, other.data] : [other.data, article]
    setSubmitting(true)
    setError(null)
    try {
      onMerged(
        await api.post<PartsArticleRead>(
          `/dealerships/${dealershipId}/parts/articles/${survivor.id}/merge`,
          { articleId: merged.id, articleVersion: merged.version },
          { 'If-Match': String(survivor.version) },
        ),
      )
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  const label = (item: { number: string; name: string }) => `${item.number} · ${item.name}`
  if (chosen === null) {
    return (
      <ArticleChooseDialog
        opened={opened}
        title={t('parts.merge.chooseTitle')}
        onClose={onClose}
        onChosen={setChosen}
        exclude={[article.id]}
        errorKey="parts.merge.error"
        onReload={onReload}
      />
    )
  }
  const goes = stays === 'this' ? chosen : article
  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('parts.merge.title')}
      onSubmit={submit}
      submitLabel={t('parts.articles.actions.merge')}
      cancelLabel={t('common.cancel')}
      submitting={submitting || other.isFetching}
      destructive
    >
      <Stack gap="sm">
        <Radio.Group label={t('parts.merge.stays')} value={stays} onChange={(value) => setStays(value as Stays)}>
          <Stack gap={6} mt={6}>
            <Radio value="this" label={label(article)} />
            <Radio value="other" label={label(chosen)} />
          </Stack>
        </Radio.Group>
        <Text fz="sm">{t('parts.merge.explain', { goes: goes.number })}</Text>
        {other.isLoading && <Loader size="sm" />}
        {other.isError && <ArticleRefusal error={other.error} fallbackKey="parts.merge.loadError" onReload={() => void other.refetch()} />}
        {error !== null && (
          <ArticleRefusal
            error={error}
            fallbackKey="parts.merge.error"
            onReload={() => {
              setError(null)
              void other.refetch()
              onReload()
            }}
          />
        )}
      </Stack>
    </FormDialog>
  )
}
