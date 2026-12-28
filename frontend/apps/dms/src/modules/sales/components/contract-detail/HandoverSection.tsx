import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Checkbox, Group, Loader, Stack, Text } from '@mantine/core'
import { CalendarClock } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, focusRefusedEntry } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { SalesContractHandoverRead, SalesContractRead } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { formatDateOnly } from '../../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { DateField, TimeField } from '../../../../shared/DateField'
import { useTypedEntries } from '../../../../shared/typedEntries'
import { useDealSaveQueue } from '../../../../shared/useSaveQueue'
import { HandoverDeposit, type PutHandover } from './HandoverDeposit'
import { HandoverRegistration } from './HandoverRegistration'

export interface HandoverSectionProps {
  contract: SalesContractRead
  /** The signed-in user may write contracts; otherwise the region only shows. */
  canWrite: boolean
}

/** The handover as the save queue tells records apart: its contract names it, 0 before the first save. */
type QueuedHandover = SalesContractHandoverRead & { id: string; version: number }
const queuedHandover = (read: SalesContractHandoverRead): QueuedHandover => ({
  ...read,
  id: read.contractId,
  version: read.version ?? 0,
})

interface Draft {
  date: string
  time: string
  tentative: boolean
}

function draftOf(handover: SalesContractHandoverRead | undefined): Draft {
  return {
    date: handover?.deliveryDate ?? '',
    time: handover?.deliveryTime ?? '',
    tentative: handover?.deliveryTentative ?? false,
  }
}

/**
 * KAN-1375 (HO-01; slice H-11, A-10): the region «Übergabe» of a signed contract — a section
 * of its own, not a stage of the progress line. «Übergabe am», an optional time and the mark
 * «voraussichtlich», saved through the handover's own row (`PUT …/handover`, its own
 * `If-Match`, ADR-408 (1)), so the contract's version and «Rechnung anfordern» are untouched.
 * The deposit is its own block below (KAN-1376, `HandoverDeposit`), under the same `If-Match`, then
 * the registration (KAN-1378, `HandoverRegistration`), under versions of its own; the later parts of
 * the slice (protocol) are added to this region.
 */
export function HandoverSection({ contract, canWrite }: HandoverSectionProps) {
  const contractId = contract.id
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const queryClient = useQueryClient()
  const queryKey = ['sales-contract-handover', contractId]
  const handoverQuery = useQuery({
    queryKey,
    queryFn: () => api.get<SalesContractHandoverRead>(`/sales/contracts/${contractId}/handover`),
  })
  const handover = handoverQuery.data
  // The appointment and the deposit share the row's version: one queue, so that a second quick save
  // goes out with the version the first one left, and only somebody else's change is refused.
  const { save: queued } = useDealSaveQueue<QueuedHandover>(
    () => {
      const read = queryClient.getQueryData<SalesContractHandoverRead>(queryKey)
      return read && queuedHandover(read)
    },
    (read) => queryClient.setQueryData(queryKey, read),
  )
  const put: PutHandover = (path, body) =>
    queued(async (current) =>
      queuedHandover(
        await api.put<SalesContractHandoverRead>(`/sales/contracts/${contractId}/${path}`, body, {
          'If-Match': String(current.version),
        }),
      ),
    )
  const [draft, setDraft] = useState<Draft>(() => draftOf(handover))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [noChanges, setNoChanges] = useState(false)
  const [pressedBlocked, setPressedBlocked] = useState(false)
  // This appointment's fields only: the deposit and the registration below have a save of their own.
  const fieldsRef = useRef<HTMLDivElement>(null)
  const original = draftOf(handover)
  // Taken over when the appointment itself changed: a deposit saved below keeps one being typed.
  useEffect(() => {
    setDraft({ date: original.date, time: original.time, tentative: original.tentative })
  }, [original.date, original.time, original.tentative])

  const dirty = draft.date !== original.date || draft.time !== original.time || draft.tentative !== original.tentative
  useTypedEntries(dirty)
  // A time or «voraussichtlich» needs a day (the server says so too): said beside the field.
  const needsDay = draft.date === '' && (draft.time !== '' || draft.tentative)

  // KAN-868 (UI/UX Specification, Forms): Save is disabled only while in flight — with nothing
  // changed it says «Keine Änderungen», with a time but no day it says why; neither sends.
  const press = () => {
    if (focusRefusedEntry(fieldsRef.current)) return
    setNoChanges(!dirty)
    setPressedBlocked(dirty && needsDay)
    if (!dirty || needsDay) return
    void save()
  }

  const save = async () => {
    if (!handover) return
    setSaving(true)
    setError(null)
    try {
      await put('handover', {
        deliveryDate: draft.date || null,
        deliveryTime: draft.time || null,
        deliveryTentative: draft.date ? draft.tentative : false,
      })
      setSaved(true)
    } catch (err) {
      setError(apiRefusalText(t, err, 'contractDetail.handover.saveFailed'))
      if (err instanceof ApiError && err.status === 409) void handoverQuery.refetch()
    } finally {
      setSaving(false)
    }
  }

  const summary = handover?.deliveryDate
    ? handover.deliveryTime
      ? t('contractDetail.handover.summaryWithTime', { date: formatDateOnly(handover.deliveryDate, locale), time: handover.deliveryTime })
      : t('contractDetail.handover.summary', { date: formatDateOnly(handover.deliveryDate, locale) })
    : t('contractDetail.handover.noDate')

  return (
    <Card withBorder radius="md" padding="lg" component="section" aria-label={t('contractDetail.handover.title')}>
      <Group gap="sm" mb="md">
        <CalendarClock size={20} />
        <Text component="h3" fw={600} fz="lg" m={0}>
          {t('contractDetail.handover.title')}
        </Text>
      </Group>
      {handoverQuery.isLoading ? (
        <Loader size="sm" />
      ) : handoverQuery.isError || !handover ? (
        // A failed read is said, never shown as «no date agreed» (KAN-848).
        <Alert color="red" role="alert">
          {t('contractDetail.handover.loadFailed')}
        </Alert>
      ) : (
        <Stack gap="sm">
          <Group gap="xs" data-testid="handover-summary">
            <Text>{summary}</Text>
            {handover?.deliveryDate && handover.deliveryTentative && (
              <Badge tone="warning">{t('contractDetail.handover.tentative')}</Badge>
            )}
          </Group>
          {canWrite && (
            <Group ref={fieldsRef} align="flex-end" gap="md">
              <DateField
                label={t('contractDetail.handover.date')}
                value={draft.date}
                error={needsDay && pressedBlocked ? t('contractDetail.handover.needsDate') : undefined}
                onChange={(date) => {
                  setSaved(false)
                  setDraft((d) => ({ ...d, date }))
                }}
              />
              <TimeField
                label={t('contractDetail.handover.time')}
                value={draft.time}
                onChange={(time) => {
                  setSaved(false)
                  setDraft((d) => ({ ...d, time }))
                }}
              />
              <Checkbox
                label={t('contractDetail.handover.tentative')}
                checked={draft.tentative}
                onChange={(e) => {
                  const tentative = e.currentTarget.checked
                  setSaved(false)
                  setDraft((d) => ({ ...d, tentative }))
                }}
                mb={8}
              />
            </Group>
          )}
        </Stack>
      )}
      {error && (
        <Alert color="red" role="alert" mt="md" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {canWrite && handover && (
        <Group justify="flex-end" mt="md" gap="sm">
          {noChanges && !dirty && (
            <Text c="dimmed" fz="sm" role="status">
              {t('common.noChanges')}
            </Text>
          )}
          {saved && !dirty && !noChanges && (
            <Text c="dimmed" fz="sm" role="status">
              {t('contractDetail.handover.saved')}
            </Text>
          )}
          <Button onClick={press} loading={saving}>
            {t('common.save')}
          </Button>
        </Group>
      )}
      {handover && <HandoverDeposit contract={contract} handover={handover} queryKey={queryKey} put={put} canWrite={canWrite} />}
      <HandoverRegistration key={contractId} contractId={contractId} canWrite={canWrite} />
    </Card>
  )
}
