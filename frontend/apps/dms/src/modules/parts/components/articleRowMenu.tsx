import { BadgeCheck, CircleOff, CirclePlay, ExternalLink, GitFork, Pencil, Replace } from 'lucide-react'
import type { RowMenuAction, RowMenuGroups } from '@nexotec/ui-kit'

type Translate = (key: string, options?: Record<string, unknown>) => string

/** What a row of the list and the article itself both carry. */
export interface ArticleMenuFacts {
  readonly id: string
  readonly isActive: boolean
  readonly isUnchecked: boolean
  readonly mergedInto?: unknown
}

export interface ArticleRowMenuHandlers {
  onOpen?: () => void
  /** The changes below are omitted when the role may not write `parts_articles` (hidden, ADR-104). */
  onEdit?: () => void
  /** «Nachfolger festlegen» (decision 121). */
  onSuccessor?: () => void
  /** «Alternative hinzufügen» (decision 121). */
  onAlternative?: () => void
  /** «Als geprüft markieren» (decision 122): offered while the article is «new, not checked». */
  onCheck?: () => void
  /** «Deaktivieren» or, on an inactive article, «Aktivieren». */
  onDeactivate?: () => void
  onActivate?: () => void
}

/**
 * What can be done to an article (ADR-061): the list's row menu and the article page's overflow
 * render from this one definition. A merged article is changed no more (ruling 205): on its page
 * every change is shown disabled with the reason. The list does not show merged articles, and its
 * rows carry no `mergedInto`.
 */
export function buildArticleRowMenu(t: Translate, article: ArticleMenuFacts, handlers: ArticleRowMenuHandlers): RowMenuGroups {
  const merged = article.mergedInto != null
  const change = (label: string, icon: RowMenuAction['icon'], onClick: () => void): RowMenuAction => ({
    label,
    icon,
    onClick,
    disabled: merged,
    disabledReason: merged ? t('parts.article.merged.noChanges') : undefined,
  })
  const groups: RowMenuGroups = {}
  if (handlers.onOpen) {
    groups.navigate = [{ label: t('parts.articles.actions.open'), icon: <ExternalLink size={16} />, onClick: handlers.onOpen }]
  }
  const edit: RowMenuAction[] = []
  if (handlers.onEdit) edit.push(change(t('parts.articles.actions.edit'), <Pencil size={16} />, handlers.onEdit))
  if (handlers.onSuccessor) edit.push(change(t('parts.articles.actions.successor'), <Replace size={16} />, handlers.onSuccessor))
  if (handlers.onAlternative) edit.push(change(t('parts.articles.actions.alternative'), <GitFork size={16} />, handlers.onAlternative))
  if (handlers.onCheck && article.isUnchecked) edit.push(change(t('parts.articles.actions.check'), <BadgeCheck size={16} />, handlers.onCheck))
  if (handlers.onActivate && !article.isActive) edit.push(change(t('parts.articles.actions.activate'), <CirclePlay size={16} />, handlers.onActivate))
  if (edit.length > 0) groups.edit = edit
  if (handlers.onDeactivate && article.isActive) {
    groups.destructive = [change(t('parts.articles.actions.deactivate'), <CircleOff size={16} />, handlers.onDeactivate)]
  }
  return groups
}
