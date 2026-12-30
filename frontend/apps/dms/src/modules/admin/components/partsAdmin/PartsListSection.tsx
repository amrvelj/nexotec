import { useState, type ReactNode } from 'react'
import { Button, Group, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { PartsArticleGroupRead, PartsReasonKind, PartsUnitRead } from '../../../../api/types'
import { closeOnly } from '../../../../shared/closeOnly'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { formatNumber } from '../../../../shared/format'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { ConfirmDialog } from '../../../../shared/ConfirmDialog'
import { entryName } from '../../../../shared/displayNames'
import { OwnListSection, RowButtons } from '../listSection/OwnListSection'
import { PartsEntryDialog, type PartsEntry, type PartsList } from './PartsEntryDialog'

const LIST_PATHS: Record<PartsList, string> = {
  articleGroups: 'article-groups',
  units: 'units',
  reasons: 'reasons',
}

const partsAdminKey = (dealershipId: string) => ['parts-admin', dealershipId]

const tick = (on: boolean, label: string): ReactNode => (on ? <Badge tone="purple">{label}</Badge> : '–')

/**
 * One of Parts' lists in Verwaltung › Werkstatt (KAN-963; slice 2, section 5):
 * the article groups, the units, or the reasons of one kind. It reads its own
 * list, and — for who may write `parts_master_data` — adds, changes and deletes
 * an entry, every change of a row with If-Match; a refusal stays on
 * the dialog, and a stale version offers a reload there. Nexotec ships no
 * reason (ruling 202). A unit or an article group copied from Nexotec's
 * starting sets (rulings 196, 213, 219) is a sample until the manager changes
 * or confirms it (ruling 174; ADR-222, as the planner's types): it carries
 * «Muster» and «Bestätigen». One article group is the default a new article
 * proposes: it carries «Standard», every other group offers «Als Standard
 * festlegen»; the default is deleted only after another one is the default.
 */
export function PartsListSection({
  dealershipId,
  list,
  kind,
  canWrite,
  headingOrder = 4,
}: {
  dealershipId: string
  list: PartsList
  /** A reason list's kind; the title, the empty text and the query follow it. */
  kind?: PartsReasonKind
  canWrite: boolean
  /** The section's heading level: a reason list sits one level under the heading of the four. */
  headingOrder?: 4 | 5
}) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const words = kind ? `partsAdmin.reasons.${kind}` : `partsAdmin.${list}`
  const title = t(`${words}.title`)
  const path = `/dealerships/${dealershipId}/parts/${LIST_PATHS[list]}`
  const queryKey = [...partsAdminKey(dealershipId), list, kind ?? null]
  const query = useQuery({
    queryKey,
    queryFn: () => api.get<{ items: PartsEntry[] }>(kind ? `${path}?kind=${kind}` : path),
    enabled: dealershipId !== '',
  })
  const [dialog, setDialog] = useState<{ entry: PartsEntry | null } | null>(null)
  const [deleting, setDeleting] = useState<PartsEntry | null>(null)
  const [actionError, setActionError] = useState<{ error: unknown; fallbackKey: string } | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const createKey = useIdempotencyKey()

  const refresh = () => queryClient.invalidateQueries({ queryKey })
  // A stale version: the dialogs close and the list reads what is there now.
  const reload = () => {
    setDialog(null)
    setDeleting(null)
    void refresh()
  }
  const name = (entry: PartsEntry) => entryName(entry, i18n.language)
  const entries = query.data?.items ?? []
  const group = list === 'articleGroups'
  const unit = list === 'units'
  const isSample = (entry: PartsEntry) => 'isSample' in entry && entry.isSample
  const anySample = entries.some(isSample)
  const isDefault = (entry: PartsEntry) => 'isDefault' in entry && entry.isDefault
  // «Bestätigen» and «Als Standard festlegen» have no dialog: a refusal (someone changed the
  // entry meanwhile) is said above the list, which then shows what is there now.
  // One request at a time: a second click while the first is under way would send a stale
  // version and answer a success with a refusal.
  const act = async (entry: PartsEntry, action: 'confirmation' | 'default', fallbackKey: string) => {
    if (busy !== null) return
    setBusy(`${action}:${entry.id}`)
    setActionError(null)
    try {
      await api.post(`${path}/${entry.id}/${action}`, undefined, { 'If-Match': String(entry.version) })
    } catch (error) {
      setActionError({ error, fallbackKey })
    }
    await refresh()
    setBusy(null)
  }

  const cells = (entry: PartsEntry): ReactNode[] => {
    const nameCell = (
      <Group gap="xs">
        <Text fz="sm">{name(entry)}</Text>
        {isSample(entry) && <Badge tone="warning">{t('partsAdmin.samples.badge')}</Badge>}
        {isDefault(entry) && <Badge tone="purple">{t('partsAdmin.articleGroups.defaultBadge')}</Badge>}
      </Group>
    )
    if (group) {
      const { markupPercent, mayAddWithoutAsking, pairwise } = entry as PartsArticleGroupRead
      return [
        nameCell,
        markupPercent === null
          ? t('partsAdmin.articleGroups.noMarkup')
          : t('partsAdmin.articleGroups.markupValue', { percent: formatNumber(Number(markupPercent), 2) }),
        tick(mayAddWithoutAsking, t('partsAdmin.articleGroups.withoutAsking')),
        tick(pairwise, t('partsAdmin.articleGroups.pairwise')),
      ]
    }
    if (unit) {
      return [nameCell, t((entry as PartsUnitRead).takesDecimals ? 'partsAdmin.units.decimals' : 'partsAdmin.units.wholeOnly')]
    }
    return [nameCell]
  }

  const actions = (entry: PartsEntry): ReactNode => {
    const shown = name(entry)
    return (
      <>
        {group && !isDefault(entry) && (
          <Button
            size="compact-xs"
            variant="default"
            aria-label={t('partsAdmin.articleGroups.makeDefaultNamed', { name: shown })}
            loading={busy === `default:${entry.id}`}
            onClick={() => void act(entry, 'default', 'partsAdmin.articleGroups.makeDefaultError')}
          >
            {t('partsAdmin.articleGroups.makeDefault')}
          </Button>
        )}
        {isSample(entry) && (
          <Button
            size="compact-xs"
            variant="light"
            aria-label={t('partsAdmin.samples.confirmNamed', { name: shown })}
            loading={busy === `confirmation:${entry.id}`}
            onClick={() => void act(entry, 'confirmation', 'partsAdmin.samples.confirmError')}
          >
            {t('partsAdmin.samples.confirm')}
          </Button>
        )}
        <RowButtons
          edit={{
            label: t('partsAdmin.actions.edit'),
            named: t('partsAdmin.actions.editNamed', { name: shown }),
            onClick: () => setDialog({ entry }),
          }}
          remove={{
            label: t('partsAdmin.actions.delete'),
            named: t('partsAdmin.actions.deleteNamed', { name: shown }),
            onClick: () => setDeleting(entry),
          }}
        />
      </>
    )
  }

  return (
    <OwnListSection
      title={title}
      headingOrder={headingOrder}
      // The four reason lists share one note, shown once above them (PartsSettingsPage).
      notes={[kind ? null : t(`${words}.note`), anySample ? t('partsAdmin.samples.note') : null]}
      addLabel={t(`${words}.add`)}
      onAdd={canWrite && query.data ? () => setDialog({ entry: null }) : undefined}
      loadError={query.isError ? apiRefusalText(t, query.error, 'partsAdmin.loadError') : null}
      actionError={actionError && apiRefusalText(t, actionError.error, actionError.fallbackKey)}
      onDismissActionError={() => setActionError(null)}
      loading={query.isLoading}
      rows={query.data?.items}
      emptyText={t(`${words}.empty`)}
      columns={[
        t('partsAdmin.columns.name'),
        ...(group
          ? [t('partsAdmin.columns.markup'), t('partsAdmin.columns.withoutAsking'), t('partsAdmin.columns.pairwise')]
          : []),
        ...(unit ? [t('partsAdmin.columns.takesDecimals')] : []),
      ]}
      actionsLabel={t('partsAdmin.columns.actions')}
      cells={cells}
      actions={canWrite ? actions : undefined}
    >
      {dialog && (
        <PartsEntryDialog
          list={list}
          entry={dialog.entry}
          title={t(`${words}.${dialog.entry ? 'editTitle' : 'createTitle'}`)}
          onClose={() => setDialog(closeOnly(dialog))}
          onReload={reload}
          onSave={async (body) => {
            const entry = dialog.entry
            if (entry && body) {
              await api.patch(`${path}/${entry.id}`, body, { 'If-Match': String(entry.version) })
            } else if (!entry && body) {
              const created = kind ? { kind, ...body } : body
              await api.post(path, created, createKey.headers([path, created]))
              createKey.renew()
            }
            setDialog(closeOnly(dialog))
            await refresh()
          }}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t(`${words}.deleteTitle`)}
          body={t('partsAdmin.actions.deleteBody', { name: name(deleting) })}
          actionLabel={t('partsAdmin.actions.delete')}
          onClose={() => setDeleting(closeOnly(deleting))}
          onReload={reload}
          fallbackKey="partsAdmin.saveError"
          onConfirm={async () => {
            await api.delete(`${path}/${deleting.id}`, { 'If-Match': String(deleting.version) })
            setDeleting(closeOnly(deleting))
            await refresh()
          }}
        />
      )}
    </OwnListSection>
  )
}
