import { ExternalLink, Pencil } from 'lucide-react'
import type { RowMenuGroups } from '@nexotec/ui-kit'

type Translate = (key: string, options?: Record<string, unknown>) => string

export interface ArticleRowMenuHandlers {
  onOpen?: () => void
  /** T4 «Bearbeiten». Omitted when the role may not write `parts_articles` (hidden, ADR-104). */
  onEdit?: () => void
}

/**
 * What can be done to an article (ADR-061): the list's row menu and the article page's overflow
 * render from this one definition. A merged article is changed no more (ruling 205): on its page
 * the edit is shown disabled with the reason. The list does not show merged articles, and its
 * rows carry no `mergedInto`.
 */
export function buildArticleRowMenu(t: Translate, article: { readonly id: string; readonly mergedInto?: unknown }, handlers: ArticleRowMenuHandlers): RowMenuGroups {
  const groups: RowMenuGroups = {}
  if (handlers.onOpen) {
    groups.navigate = [{ label: t('parts.articles.actions.open'), icon: <ExternalLink size={16} />, onClick: handlers.onOpen }]
  }
  if (handlers.onEdit) {
    const merged = article.mergedInto != null
    groups.edit = [
      {
        label: t('parts.articles.actions.edit'),
        icon: <Pencil size={16} />,
        onClick: handlers.onEdit,
        disabled: merged,
        disabledReason: merged ? t('parts.article.merged.noChanges') : undefined,
      },
    ]
  }
  return groups
}
