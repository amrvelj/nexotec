import { useEffect, useRef, useState } from 'react'
import { ActionIcon, VisuallyHidden } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { DeductionPresetList, DeductionPresetRead } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { closeOnly } from '../../../../shared/closeOnly'
import { formatCurrencyChf } from '../../../../shared/format'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { OwnListSection, RowButtons } from '../listSection/OwnListSection'
import { ConfirmDialog } from '../plannerResources/PlannerDialogs'
import { DeductionPresetDialog, type DeductionPresetBody } from './DeductionPresetDialog'

type Direction = 'up' | 'down'

/**
 * The Betrieb's own deductions («Abzüge») in Verwaltung › Verkauf › Bewertungen (KAN-1435; FR-V-19,
 * FR-A-67): offered to tap while a car is valued, each with the Betrieb's usual amount or none. Nexotec
 * ships no row. The arrows move a row by one; every change of a row goes out with its If-Match.
 */
export function DeductionPresetsSection({ dealershipId, canWrite }: { dealershipId: string; canWrite: boolean }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  // By the Betrieb in the path, as every Verwaltung screen: Nexotec's staff keep it too (D-A-52).
  const path = `/dealerships/${dealershipId}/valuations/deduction-presets`
  const queryKey = ['valuation-deduction-presets', dealershipId]
  const query = useQuery({
    queryKey,
    queryFn: () => api.get<DeductionPresetList>(path),
    enabled: dealershipId !== '',
  })
  const [dialog, setDialog] = useState<{ preset: DeductionPresetRead | null } | null>(null)
  const [removing, setRemoving] = useState<DeductionPresetRead | null>(null)
  const [moveError, setMoveError] = useState<unknown>(null)
  const [moved, setMoved] = useState<{ id: string; direction: Direction; text: string } | null>(null)
  const moving = useRef(false)
  const arrows = useRef(new Map<string, HTMLButtonElement>())
  const createKey = useIdempotencyKey()

  // The focus stays on the arrow pressed, and goes to the row's other one when the row reached the end.
  useEffect(() => {
    if (!moved) return
    const other = moved.direction === 'up' ? 'down' : 'up'
    const arrow = arrows.current.get(`${moved.id}:${moved.direction}`) ?? arrows.current.get(`${moved.id}:${other}`)
    arrow?.focus()
  }, [moved])

  const refresh = () => queryClient.invalidateQueries({ queryKey })
  const reload = () => {
    setDialog(null)
    setRemoving(null)
    void refresh()
  }
  const rows = query.data?.items

  // One move at a time: a second press while the first is under way would send a stale version.
  const move = async (row: DeductionPresetRead, direction: Direction) => {
    if (moving.current) return
    moving.current = true
    setMoveError(null)
    const place = row.sortIndex + (direction === 'up' ? -1 : 1)
    try {
      await api.patch(`${path}/${row.id}`, { sortIndex: place }, { 'If-Match': String(row.version) })
      await refresh()
      const text = t('valuationSettings.moved', { label: row.label, place: place + 1, count: rows?.length ?? 0 })
      setMoved({ id: row.id, direction, text })
    } catch (error) {
      setMoveError(error)
      await refresh()
    } finally {
      moving.current = false
    }
  }

  const arrow = (row: DeductionPresetRead, direction: Direction) => {
    const Icon = direction === 'up' ? ArrowUp : ArrowDown
    return (
      <ActionIcon
        ref={(element) => {
          const key = `${row.id}:${direction}`
          if (element) arrows.current.set(key, element)
          else arrows.current.delete(key)
        }}
        variant="subtle"
        aria-label={t(direction === 'up' ? 'valuationSettings.moveUp' : 'valuationSettings.moveDown', { label: row.label })}
        onClick={() => void move(row, direction)}
      >
        <Icon size={16} />
      </ActionIcon>
    )
  }

  const save = async (body: DeductionPresetBody) => {
    const preset = dialog?.preset
    if (preset) {
      await api.patch(`${path}/${preset.id}`, body, { 'If-Match': String(preset.version) })
    } else {
      await api.post(path, body, createKey.headers([path, body]))
      createKey.renew()
    }
    await refresh()
  }

  return (
    <OwnListSection
      title={t('valuationSettings.title')}
      notes={[t('valuationSettings.note')]}
      addLabel={t('valuationSettings.add')}
      onAdd={canWrite && rows ? () => setDialog({ preset: null }) : undefined}
      loadError={query.isError ? apiRefusalText(t, query.error, 'valuationSettings.loadError') : null}
      actionError={moveError !== null ? apiRefusalText(t, moveError, 'valuationSettings.saveError') : null}
      onDismissActionError={() => setMoveError(null)}
      loading={query.isLoading}
      rows={rows}
      emptyText={t('valuationSettings.empty')}
      columns={[t('valuationSettings.label'), t('valuationSettings.amount')]}
      actionsLabel={t('valuationSettings.actions')}
      cells={(row) => [
        row.label,
        row.amount === null ? t('valuationSettings.noAmount') : formatCurrencyChf(Number(row.amount)),
      ]}
      actions={
        canWrite
          ? (row, index) => (
              <>
                {index > 0 && arrow(row, 'up')}
                {index < rows!.length - 1 && arrow(row, 'down')}
                <RowButtons
                  edit={{
                    label: t('valuationSettings.edit'),
                    named: t('valuationSettings.editNamed', { label: row.label }),
                    onClick: () => setDialog({ preset: row }),
                  }}
                  remove={{
                    label: t('valuationSettings.remove'),
                    named: t('valuationSettings.removeNamed', { label: row.label }),
                    onClick: () => setRemoving(row),
                  }}
                />
              </>
            )
          : undefined
      }
    >
      <VisuallyHidden role="status">{moved?.text}</VisuallyHidden>
      {dialog && (
        <DeductionPresetDialog
          preset={dialog.preset}
          onClose={() => setDialog(closeOnly(dialog))}
          onSave={save}
          onReload={reload}
        />
      )}
      {removing && (
        <ConfirmDialog
          title={t('valuationSettings.removeTitle')}
          body={t('valuationSettings.removeBody', { label: removing.label })}
          actionLabel={t('valuationSettings.remove')}
          onClose={() => setRemoving(closeOnly(removing))}
          onReload={reload}
          fallbackKey="valuationSettings.saveError"
          onConfirm={async () => {
            await api.delete(`${path}/${removing.id}`, { 'If-Match': String(removing.version) })
            setRemoving(closeOnly(removing))
            await refresh()
          }}
        />
      )}
    </OwnListSection>
  )
}
