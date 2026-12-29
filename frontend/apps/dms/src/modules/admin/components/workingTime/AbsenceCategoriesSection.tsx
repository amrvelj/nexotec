import { useRef, useState, type ReactNode } from 'react'
import { Alert, Group, Paper, Skeleton, Stack, Switch, Table, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Check, CircleCheck, CircleSlash, Pencil, Trash2 } from 'lucide-react'
import { Badge, PrimaryActionButton, RowMenu, slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { WorktimeAbsenceCategoryList, WorktimeAbsenceCategoryRead, WorktimeAbsenceCategoryWrite } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { closeOnly } from '../../../../shared/closeOnly'
import { entryName } from '../../../../shared/displayNames'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { ConfirmDialog } from '../plannerResources/PlannerDialogs'
import { RefusalAlert } from '../plannerResources/RefusalAlert'
import { useRefusal } from '../plannerResources/refusal'
import { AbsenceCategoryDialog } from './AbsenceCategoryDialog'
import { CATEGORY_SWITCHES, categoryAsSent, nextPlace } from './absenceCategoryForm'
import { ColourSwatch } from './ColourSwatch'
import { SectionHead } from './SectionHead'
import { absenceCategoriesPath, absenceCategoriesQuery, workingTimeKey } from './workingTimeQueries'

type Change = Partial<WorktimeAbsenceCategoryWrite>

/**
 * «Absenzarten» (Z.09, FR-Z-15): the Betrieb's own list of what an absence can be. The four switches
 * are set in the row; name, colour and place in the dialog. A category an absence names is
 * deactivated, never deleted. Without «Für alle sichtbar» colleagues read «Abwesend»: the row says so.
 */
export function AbsenceCategoriesSection({ dealershipId, canWrite, switcher }: { dealershipId: string; canWrite: boolean; switcher: ReactNode }) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const query = absenceCategoriesQuery(dealershipId)
  const categories = useQuery(query)
  const { refusal, refuse, clear, reloadLabel } = useRefusal('workingTime.saveError')
  const [dialog, setDialog] = useState<{ entry: WorktimeAbsenceCategoryRead | null } | null>(null)
  const [deleting, setDeleting] = useState<WorktimeAbsenceCategoryRead | null>(null)
  // What was asked of a row and is not answered yet. The ref is what the sending reads, the state
  // what the row shows.
  const waiting = useRef(new Map<string, Change>())
  const [asked, setAsked] = useState<Readonly<Record<string, Change>>>({})
  const createKey = useIdempotencyKey()

  const path = absenceCategoriesPath(dealershipId)
  const refresh = () => queryClient.invalidateQueries({ queryKey: workingTimeKey(dealershipId) })
  const reload = () => {
    clear()
    setDialog(null)
    setDeleting(null)
    void refresh()
  }
  // The answer holds the version the next change of this row needs.
  const keep = (saved: WorktimeAbsenceCategoryRead) =>
    queryClient.setQueryData<WorktimeAbsenceCategoryList>(query.queryKey, (list) =>
      list && { ...list, items: list.items.map((row) => (row.id === saved.id ? saved : row)) },
    )
  const wait = (id: string, change: Change | null) => {
    if (change) waiting.current.set(id, change)
    else waiting.current.delete(id)
    setAsked(Object.fromEntries(waiting.current))
  }

  /** Two switches of one row are often set one right after the other: the second waits for the first
   * one's answer and is sent with its version. */
  const change = async (row: WorktimeAbsenceCategoryRead, wanted: Change, confirms = false) => {
    const before = waiting.current.get(row.id)
    wait(row.id, { ...before, ...wanted })
    if (before) return
    clear()
    try {
      let current = row
      let sent: Change | undefined
      while (sent !== waiting.current.get(row.id)) {
        const first = sent === undefined
        sent = waiting.current.get(row.id)
        const version = { 'If-Match': String(current.version) }
        current =
          confirms && first
            ? await api.post<WorktimeAbsenceCategoryRead>(`${path}/${row.id}/confirmation`, undefined, version)
            : await api.put<WorktimeAbsenceCategoryRead>(`${path}/${row.id}`, { ...categoryAsSent(current), ...sent }, version)
        keep(current)
      }
    } catch (err) {
      refuse(err)
    } finally {
      wait(row.id, null)
      void refresh()
    }
  }

  const items = categories.data?.items ?? []
  const title = t('workingTime.categories.title')

  return (
    <Stack gap="md" component="section" aria-label={title}>
      <SectionHead
        switcher={switcher}
        text={t('workingTime.categories.intro')}
        action={
          canWrite &&
          categories.data && (
            <PrimaryActionButton onClick={() => setDialog({ entry: null })}>{t('workingTime.categories.add')}</PrimaryActionButton>
          )
        }
      />
      {categories.isError && (
        <Alert color="red" role="alert">
          {apiRefusalText(t, categories.error, 'workingTime.loadError')}
        </Alert>
      )}
      <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={reload} onClose={clear} />
      {categories.isLoading && <Skeleton height={320} radius="md" />}
      {categories.data && items.length === 0 && (
        <Paper withBorder radius="md" p="lg">
          <Text c="dimmed" fz="sm" ta="center">
            {t('workingTime.categories.empty')}
          </Text>
        </Paper>
      )}
      {items.length > 0 && (
        <Paper withBorder radius="md">
          <Table.ScrollContainer minWidth={1080}>
            <Table aria-label={title} verticalSpacing="sm" horizontalSpacing="md">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t('workingTime.categories.column')}</Table.Th>
                  <Table.Th>{t('workingTime.categories.colour')}</Table.Th>
                  {CATEGORY_SWITCHES.map((field) => (
                    <Table.Th key={field}>{t(`workingTime.categories.${field}`)}</Table.Th>
                  ))}
                  {canWrite && <Table.Th aria-label={t('workingTime.actions')} w={44} />}
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {items.map((stored) => {
                  const row = { ...stored, ...asked[stored.id] }
                  const name = entryName(row, i18n.language)
                  return (
                    <Table.Tr key={row.id} aria-busy={row.id in asked || undefined}>
                      <Table.Td miw={200} maw={360} style={{ overflowWrap: 'break-word' }}>
                        <Group gap="xs">
                          <Text fz="sm" fw={600} c={row.isActive ? undefined : slate[5]}>
                            {name}
                          </Text>
                          {row.isSample && <Badge tone="slate">{t('workingTime.categories.sample')}</Badge>}
                          {!row.isActive && <Badge tone="slate">{t('workingTime.categories.inactive')}</Badge>}
                        </Group>
                      </Table.Td>
                      <Table.Td>
                        <ColourSwatch colour={row.colour} label={t(`workingTime.categories.colours.${row.colour}`)} />
                      </Table.Td>
                      {CATEGORY_SWITCHES.map((field) => {
                        // What colleagues read instead.
                        const effect = field === 'visibleToAll' && !row.visibleToAll ? t('workingTime.categories.othersSee') : undefined
                        return (
                          <Table.Td key={field}>
                            {canWrite ? (
                              <Switch
                                checked={row[field]}
                                onChange={(event) => void change(stored, { [field]: event.currentTarget.checked })}
                                aria-label={t('workingTime.categories.switchNamed', { switch: t(`workingTime.categories.${field}`), name })}
                                label={effect}
                                styles={{ label: { color: slate[5], whiteSpace: 'nowrap' } }}
                              />
                            ) : (
                              [t(row[field] ? 'common.yes' : 'common.no'), effect].filter(Boolean).join(', ')
                            )}
                          </Table.Td>
                        )
                      })}
                      {canWrite && (
                        <Table.Td>
                          <RowMenu
                            ariaLabel={t('workingTime.actionsNamed', { name })}
                            groups={{
                              edit: [
                                { label: t('workingTime.edit'), icon: <Pencil size={16} />, onClick: () => setDialog({ entry: stored }), shortcut: 'edit' },
                                ...(row.isSample
                                  ? [{ label: t('workingTime.categories.confirm'), icon: <Check size={16} />, onClick: () => void change(stored, {}, true) }]
                                  : []),
                                row.isActive
                                  ? {
                                      label: t('workingTime.categories.deactivate'),
                                      icon: <CircleSlash size={16} />,
                                      onClick: () => void change(stored, { isActive: false }),
                                    }
                                  : {
                                      label: t('workingTime.categories.activate'),
                                      icon: <CircleCheck size={16} />,
                                      onClick: () => void change(stored, { isActive: true }),
                                    },
                              ],
                              destructive: [
                                {
                                  label: t('workingTime.delete'),
                                  icon: <Trash2 size={16} />,
                                  onClick: () => setDeleting(stored),
                                  disabled: row.inUse,
                                  disabledReason: row.inUse ? t('workingTime.categories.inUse') : undefined,
                                },
                              ],
                            }}
                          />
                        </Table.Td>
                      )}
                    </Table.Tr>
                  )
                })}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Paper>
      )}
      {categories.data && (
        <Text c="dimmed" fz="sm">
          {[
            items.some((row) => row.isSample) && t('workingTime.categories.sampleNote'),
            items.some((row) => !row.isActive) && t('workingTime.categories.inactiveNote'),
            t('workingTime.categories.whoSees'),
          ]
            .filter(Boolean)
            .join(' ')}
        </Text>
      )}

      {dialog && (
        <AbsenceCategoryDialog
          entry={dialog.entry}
          newPlace={nextPlace(items)}
          onClose={() => setDialog(closeOnly(dialog))}
          onReload={reload}
          onSave={async (body) => {
            if (dialog.entry) await api.put(`${path}/${dialog.entry.id}`, body, { 'If-Match': String(dialog.entry.version) })
            else {
              await api.post(path, body, createKey.headers([path, body]))
              createKey.renew()
            }
            setDialog(closeOnly(dialog))
            await refresh()
          }}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t('workingTime.categories.deleteTitle')}
          body={t('workingTime.categories.deleteBody', { name: entryName(deleting, i18n.language) })}
          actionLabel={t('workingTime.delete')}
          fallbackKey="workingTime.saveError"
          onClose={() => setDeleting(closeOnly(deleting))}
          onReload={reload}
          onConfirm={async () => {
            await api.delete(`${path}/${deleting.id}`, { 'If-Match': String(deleting.version) })
            setDeleting(closeOnly(deleting))
            await refresh()
          }}
        />
      )}
    </Stack>
  )
}
