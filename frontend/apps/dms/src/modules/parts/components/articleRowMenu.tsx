import { Archive, ArchiveRestore, BadgeCheck, CircleOff, CirclePlay, ExternalLink, GitFork, Merge, Pencil, Replace } from 'lucide-react'
import type { RowMenuAction, RowMenuGroups } from '@nexotec/ui-kit'

type Translate = (key: string, options?: Record<string, unknown>) => string

/** What a row of the list and the article itself both carry. */
export interface ArticleMenuFacts {
  readonly id: string
  readonly isActive: boolean
  readonly isUnchecked: boolean
  readonly kind: 'stock' | 'without_stock'
  readonly inHouse: boolean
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
  /** «Ins Lager nehmen» and «Aus dem Lager nehmen»: given only where the Betrieb holds the module Parts (ADR-258). */
  onKeepOnShelf?: () => void
  onTakeOffShelf?: () => void
  /** «Zusammenführen» (ruling 205). */
  onMerge?: () => void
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
  if (handlers.onEdit) edit.push({ ...change(t('parts.articles.actions.edit'), <Pencil size={16} />, handlers.onEdit), shortcut: 'edit' })
  if (handlers.onSuccessor) edit.push(change(t('parts.articles.actions.successor'), <Replace size={16} />, handlers.onSuccessor))
  if (handlers.onAlternative) edit.push(change(t('parts.articles.actions.alternative'), <GitFork size={16} />, handlers.onAlternative))
  if (handlers.onCheck && article.isUnchecked) edit.push(change(t('parts.articles.actions.check'), <BadgeCheck size={16} />, handlers.onCheck))
  if (handlers.onActivate && !article.isActive) edit.push(change(t('parts.articles.actions.activate'), <CirclePlay size={16} />, handlers.onActivate))
  if (handlers.onKeepOnShelf) {
    const keep = change(t('parts.articles.actions.keep'), <ArchiveRestore size={16} />, handlers.onKeepOnShelf)
    // Ruling 192: an article «in the house» is not kept on a shelf — its state, said with the reason.
    edit.push(!merged && article.inHouse ? { ...keep, disabled: true, disabledReason: t('parts.shelf.inHouse') } : keep)
  }
  if (edit.length > 0) groups.edit = edit
  const destructive: RowMenuAction[] = []
  if (handlers.onTakeOffShelf && article.kind === 'stock') {
    destructive.push(change(t('parts.articles.actions.takeOff'), <Archive size={16} />, handlers.onTakeOffShelf))
  }
  if (handlers.onDeactivate && article.isActive) destructive.push(change(t('parts.articles.actions.deactivate'), <CircleOff size={16} />, handlers.onDeactivate))
  if (handlers.onMerge) destructive.push(change(t('parts.articles.actions.merge'), <Merge size={16} />, handlers.onMerge))
  if (destructive.length > 0) groups.destructive = destructive
  return groups
}
