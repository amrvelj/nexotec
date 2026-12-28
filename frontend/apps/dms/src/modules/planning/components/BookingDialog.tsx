import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Group, List, MultiSelect, Select, SimpleGrid, Stack, Text } from '@mantine/core'
import { CircleAlert, RotateCcw, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import type { BookingOutcomeRead, BookingRead, ConfirmedWarningWrite, ResourceList } from '../../../api/types'
import { apiRefusalText, asksToReload, isStaleVersion, noAnswerText } from '../../../shared/apiRefusal'
import { wallClock, zurichDateTime, zurichInstant } from '../plannerTime'
import { bookedJobTitle } from '../bookedJob'
import { unconfirmedWarnings, warningText } from '../warningText'
import { DateField, TimeField } from '../../../shared/DateField'

export interface PlannerOption {
  value: string
  label: string
}

interface BookingDialogProps {
  booking: BookingRead | null
  /** `/dealerships/{id}/planning` */
  planningPath: string
  /** The page's query keys start with it, so its invalidations reach this read too. */
  dealershipId: string
  people: PlannerOption[]
  workplaces: PlannerOption[]
  resourceLabels: ReadonlyMap<string, string>
  onClose: () => void
  /** After a change or a release: the day is read again. */
  onSaved: () => void
}

/**
 * KAN-809 — PL2, the booking dialog: the one way in this ticket to change a
 * booking (Anto, 2026-11-26: change and release only; work and slots are made
 * from the order, KAN-812). People, workplace, from, to; release with a
 * confirmation. Every rule is the server's: a refusal is said in one
 * sentence; a warning is listed sentence by sentence and can be overruled —
 * the dialog says that each one is recorded with the name and the time, and
 * sends back exactly the warnings shown (per warning, never per code). A
 * change to any field after that withdraws the confirmation.
 */
export function BookingDialog({ booking, planningPath, dealershipId, people, workplaces, resourceLabels, onClose, onSaved }: BookingDialogProps) {
  const { t } = useTranslation()
  const isWork = booking?.kind === 'work'
  const isBlock = booking?.kind === 'block'
  const [fromDate, setFromDate] = useState('')
  const [fromTime, setFromTime] = useState('')
  const [toDate, setToDate] = useState('')
  const [toTime, setToTime] = useState('')
  const [personIds, setPersonIds] = useState<string[]>([])
  const [workplaceIds, setWorkplaceIds] = useState<string[]>([])
  const [warnings, setWarnings] = useState<ConfirmedWarningWrite[] | null>(null)
  const [refusal, setRefusal] = useState<{ text: string; title?: string; reload: boolean } | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [confirmRelease, setConfirmRelease] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!booking) return
    const from = wallClock(booking.startsAt)
    const to = wallClock(booking.endsAt)
    setFromDate(from.date)
    setFromTime(from.time)
    setToDate(to.date)
    setToTime(to.time)
    setPersonIds(booking.resources.filter((r) => r.kind === 'person').map((r) => r.resourceId))
    setWorkplaceIds(booking.resources.filter((r) => r.kind === 'workplace').map((r) => r.resourceId))
    setWarnings(null)
    setRefusal(null)
    setFormError(null)
    setConfirmRelease(false)
  }, [booking])

  // The booking's own resources stay visible, even one the page does not offer, named for what
  // it is (KAN-846), so the answer on saving is no surprise. Deactivated (or unknown): «nicht mehr
  // buchbar» — the server refuses it, planning_resource_inactive. Moved to another location and
  // still active: «anderer Standort» — kept beside this location's resources the server refuses
  // planning_resources_at_several_locations; kept alone it accepts it and the booking moves with
  // it. Which one is read from the Betrieb's resources, only when such a resource is held.
  const unoffered = (booking?.resources ?? []).filter(
    (r) => !(r.kind === 'person' ? people : workplaces).some((o) => o.value === r.resourceId),
  )
  const everyResource = useQuery({
    queryKey: ['planner', dealershipId, 'resources', 'all'],
    queryFn: () => api.get<ResourceList>(`${planningPath}/resources?includeInactive=true`),
    enabled: unoffered.length > 0,
  })
  const withOwn = (options: PlannerOption[], kind: 'person' | 'workplace') => {
    const own = unoffered
      .filter((r) => r.kind === kind)
      .map((r) => {
        const found = everyResource.data?.items.find((item) => item.id === r.resourceId)
        const key = found?.isActive ? 'planner.booking.otherLocation' : 'planner.booking.notBookable'
        return { value: r.resourceId, label: t(key, { name: r.label }) }
      })
    return [...options, ...own]
  }
  // A drop-off or pick-up slot is O7 long (planning.md): its end follows its start, server-side.
  const isSlot = booking?.kind === 'drop_off' || booking?.kind === 'pick_up'
  // KAN-846: the shown end follows an edited start by the slot's own length. The server sets the
  // end from O7 as it stands when saving (`bookings.py`), so after an O7 change the saved end may differ.
  const slotEnd = (() => {
    if (!isSlot || !booking || !/^\d{4}-\d{2}-\d{2}$/.test(fromDate) || !/^\d{2}:\d{2}$/.test(fromTime)) return null
    const length = new Date(booking.endsAt).getTime() - new Date(booking.startsAt).getTime()
    const start = new Date(zurichInstant(fromDate, fromTime)).getTime()
    return Number.isFinite(start) ? wallClock(new Date(start + length)) : null
  })()
  const shownToDate = slotEnd?.date ?? toDate
  const shownToTime = slotEnd?.time ?? toTime
  const peopleOptions = withOwn(people, 'person')
  const workplaceOptions = withOwn(workplaces, 'workplace')

  if (!booking) return null

  // Any change withdraws a confirmation given for what was shown before.
  const changed = <T,>(set: (value: T) => void) => (value: T) => {
    set(value)
    setWarnings(null)
    setRefusal(null)
    setFormError(null)
  }

  const failed = (err: unknown) => {
    const shown = err instanceof ApiError ? unconfirmedWarnings(err.details) : null
    if (shown) {
      setWarnings(shown)
      return
    }
    const text = isStaleVersion(err) ? t('planner.booking.conflict') : apiRefusalText(t, err, 'planner.booking.failed')
    // Without an answer nobody knows whether it was refused (KAN-1719).
    setRefusal({ text, title: noAnswerText(t, err) ? undefined : t('planner.booking.refusedTitle'), reload: asksToReload(err) })
  }

  const submit = async () => {
    const resourceIds = [...personIds, ...workplaceIds]
    if (resourceIds.length === 0) return setFormError(t('planner.booking.needsResource'))
    if (isWork && workplaceIds.length !== 1) return setFormError(t('planner.booking.workNeedsWorkplace'))
    if (!fromDate || !fromTime || (!isSlot && (!toDate || !toTime))) return setFormError(t('planner.booking.timeRequired'))
    const startsAt = zurichInstant(fromDate, fromTime)
    const endsAt = isSlot ? undefined : zurichInstant(toDate, toTime)
    if (endsAt && new Date(endsAt) <= new Date(startsAt)) return setFormError(t('planner.booking.endAfterStart'))
    setSubmitting(true)
    setRefusal(null)
    try {
      await api.patch<BookingOutcomeRead>(
        `${planningPath}/bookings/${booking.id}`,
        { startsAt, ...(endsAt ? { endsAt } : {}), resourceIds, confirmedWarnings: warnings ?? [] },
        { 'If-Match': String(booking.version) },
      )
      onSaved()
      onClose()
    } catch (err) {
      failed(err)
    } finally {
      setSubmitting(false)
    }
  }

  const release = async () => {
    setSubmitting(true)
    setRefusal(null)
    try {
      await api.post<BookingRead>(`${planningPath}/bookings/${booking.id}/release`, undefined, {
        'If-Match': String(booking.version),
      })
      onSaved()
      onClose()
    } catch (err) {
      setConfirmRelease(false)
      failed(err)
    } finally {
      setSubmitting(false)
    }
  }

  const facts = [
    booking.reference && `${t('planner.booking.order')}: ${booking.reference.label}`,
    booking.job && `${t('planner.booking.job')}: ${bookedJobTitle(t, booking.job)}`,
    booking.vehicle && `${t('planner.booking.vehicle')}: ${booking.vehicle.label}`,
  ].filter(Boolean) as string[]

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={isBlock ? t('planner.booking.blockTitle') : t('planner.booking.title')}
      onSubmit={submit}
      submitLabel={warnings ? t('planner.booking.saveAnyway') : t('planner.booking.save')}
      cancelLabel={t('planner.booking.cancel')}
      submitting={submitting}
      size="lg"
    >
      <Stack gap="sm">
        <Text size="sm" fw={600}>
          {t(`planner.kinds.${booking.kind}`)}
          {facts.length > 0 ? ` · ${facts.join(' · ')}` : ''}
        </Text>
        {booking.note && <Text size="sm">{`${t('planner.fields.note')}: ${booking.note}`}</Text>}
        {booking.replan && (
          <Alert color="red" variant="light" icon={<RotateCcw size={16} />}>
            {t('planner.booking.replanSince', {
              since: zurichDateTime(booking.replan.since),
              cause: t(`planner.booking.causes.${booking.replan.cause}`),
            })}
          </Alert>
        )}
        <SimpleGrid cols={2} spacing="sm">
          <DateField label={`${t('planner.fields.from')} – ${t('planner.fields.date')}`} value={fromDate} onChange={changed(setFromDate)} required />
          <TimeField label={`${t('planner.fields.from')} – ${t('planner.fields.time')}`} value={fromTime} onChange={changed(setFromTime)} required />
          <DateField label={`${t('planner.fields.to')} – ${t('planner.fields.date')}`} value={shownToDate} onChange={changed(setToDate)} required={!isSlot} readOnly={isSlot} />
          <TimeField label={`${t('planner.fields.to')} – ${t('planner.fields.time')}`} value={shownToTime} onChange={changed(setToTime)} required={!isSlot} readOnly={isSlot} />
        </SimpleGrid>
        {isSlot && (
          <Text size="xs" c="dimmed">
            {t('planner.booking.slotLength')}
          </Text>
        )}
        <MultiSelect
          label={t('planner.fields.people')}
          data={peopleOptions}
          value={personIds}
          onChange={changed(setPersonIds)}
          placeholder={personIds.length === 0 ? t('planner.fields.none') : undefined}
          searchable
        />
        {isWork ? (
          <Select
            label={t('planner.fields.workplace')}
            data={workplaceOptions}
            value={workplaceIds[0] ?? null}
            onChange={(value) => changed(setWorkplaceIds)(value ? [value] : [])}
            required
            allowDeselect={false}
          />
        ) : (
          <MultiSelect
            label={t('planner.fields.workplaces')}
            data={workplaceOptions}
            value={workplaceIds}
            onChange={changed(setWorkplaceIds)}
            placeholder={workplaceIds.length === 0 ? t('planner.fields.none') : undefined}
            searchable
          />
        )}
        {formError && (
          <Text size="sm" c="red" role="alert">
            {formError}
          </Text>
        )}
        {booking.overruledWarnings.length > 0 && (
          <List size="xs" c="dimmed">
            {booking.overruledWarnings.map((w, index) => (
              <List.Item key={index}>
                {t(w.basis === 'clock_start' ? 'planner.booking.overruledByClockStart' : 'planner.booking.overruled', {
                  warning: warningText(t, w, resourceLabels),
                  name: w.overruledByName,
                  at: zurichDateTime(w.overruledAt),
                })}
              </List.Item>
            ))}
          </List>
        )}
        {warnings && (
          <Alert color="yellow" variant="light" icon={<TriangleAlert size={16} />} title={t('planner.booking.warningsTitle')} role="alert">
            <Stack gap={4}>
              {warnings.map((w, index) => (
                <Text size="sm" key={index}>
                  {warningText(t, w, resourceLabels)}
                </Text>
              ))}
              <Text size="sm" fw={600}>
                {t('planner.booking.warningsNote')}
              </Text>
            </Stack>
          </Alert>
        )}
        {refusal && (
          <Alert color="red" variant="light" icon={<CircleAlert size={16} />} title={refusal.title} role="alert">
            <Stack gap={4}>
              <Text size="sm">{refusal.text}</Text>
              {refusal.reload && (
                <Group>
                  <Button size="xs" variant="light" onClick={() => { onSaved(); onClose() }}>
                    {t('planner.booking.reload')}
                  </Button>
                </Group>
              )}
            </Stack>
          </Alert>
        )}
        {confirmRelease ? (
          <Alert color="red" variant="light">
            <Stack gap="xs">
              <Text size="sm">{t('planner.booking.releaseConfirm')}</Text>
              <Group gap="xs">
                <Button size="xs" color="red" onClick={release} loading={submitting}>
                  {t('planner.booking.releaseConfirmButton')}
                </Button>
                <Button size="xs" variant="default" onClick={() => setConfirmRelease(false)}>
                  {t('planner.booking.releaseBack')}
                </Button>
              </Group>
            </Stack>
          </Alert>
        ) : (
          <Group>
            <Button size="xs" variant="outline" color="red" onClick={() => setConfirmRelease(true)}>
              {t('planner.booking.release')}
            </Button>
          </Group>
        )}
      </Stack>
    </FormDialog>
  )
}
