import { useEffect, useState } from 'react'
import { Alert, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsArticleRead, PartsArticleUpdate } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { apiRefusalText } from '../../../utils/apiRefusal'

export type ArticleStateChange = 'check' | 'deactivate' | 'activate'

const BODY: Record<ArticleStateChange, PartsArticleUpdate> = {
  // Decision 122: «new, not checked» is taken away, never set here.
  check: { checked: true },
  deactivate: { isActive: false },
  activate: { isActive: true },
}

interface ArticleStateDialogProps {
  change: ArticleStateChange | null
  article: PartsArticleRead
  onClose: () => void
  onSaved: (article: PartsArticleRead) => void
}

/**
 * «Als geprüft markieren», «Deaktivieren» and «Aktivieren» on an article (KAN-963, T3; section
 * 3.1, decision 122): asked once, saved with the version shown. An inactive article keeps
 * everything and is active again with one click; «it asks first when the article has stock,
 * holds or an open purchase» comes with those (KAN-965 on).
 */
export function ArticleStateDialog({ change, article, onClose, onSaved }: ArticleStateDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (change) setError(null)
  }, [change])

  const submit = async () => {
    if (!change) return
    setSubmitting(true)
    setError(null)
    try {
      onSaved(
        await api.patch<PartsArticleRead>(`/dealerships/${activeDealership?.id ?? ''}/parts/articles/${article.id}`, BODY[change], {
          'If-Match': String(article.version),
        }),
      )
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={change !== null}
      onClose={onClose}
      title={change ? t(`parts.state.${change}.title`) : ''}
      onSubmit={submit}
      submitLabel={change ? t(`parts.articles.actions.${change}`) : ''}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      destructive={change === 'deactivate'}
    >
      <Stack gap="sm">
        <Text fz="sm">{change ? t(`parts.state.${change}.text`, { number: article.number, name: article.name }) : null}</Text>
        {error !== null && <Alert color="red">{apiRefusalText(t, error, 'parts.state.error')}</Alert>}
      </Stack>
    </FormDialog>
  )
}
