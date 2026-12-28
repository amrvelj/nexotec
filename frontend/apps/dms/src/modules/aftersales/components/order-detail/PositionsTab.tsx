import { useState, type ReactNode } from 'react'
import { ActionIcon, Button, Group, Paper, Stack, Table, Text, Tooltip } from '@mantine/core'
import { CircleStop, History, Pencil, Plus, Tag, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, RowMenu, type BadgeTone, type RowMenuGroups } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type {
  JobAnswerState,
  ServiceOrderJobRead,
  ServiceOrderPositionRead,
  ServiceOrderRead,
} from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { closeOnly } from '../../../../shared/closeOnly'
import { formatCurrencyChf, formatNumber } from '../../../../shared/format'
import { clockDateTime } from '../../phone/workshopTime'
import { decimal, formatLabourTime } from '../../serviceOrderOptions'
import { ConfirmDeleteDialog, JobNameDialog } from './OrderDialogs'
import { AnsweredLines } from './AnsweredLines'
import { jobTitle } from '../../jobTitle'
import { ReplacesNote, TakenOverNote } from './Additions'
import { RemovedJobs } from './RemovedJobs'
import { OrderTotalsCard } from './OrderTotalsCard'
import { PositionDialog } from './PositionDialog'
import { formatBillMinutes } from './billingTime'
import { PositionKindIcon } from './PositionKindIcon'
import { PackageQuickChoice } from '../quick-choice/PackageQuickChoice'

const ANSWER_TONE: Record<JobAnswerState, BadgeTone> = {
  draft: 'slate',
  waiting: 'warning',
  accepted: 'success',
  declined: 'destructive',
}

// Table 3.2: a job may be deleted while draft, waiting or declined — mirrored to disable the
// action with its reason; the server decides (`service_order_job_accepted`).
const DELETABLE_JOB_STATES: ReadonlySet<JobAnswerState> = new Set(['draft', 'waiting', 'declined'])

type Pending =
  | { kind: 'renameJob'; job: ServiceOrderJobRead }
  | { kind: 'deleteJob'; job: ServiceOrderJobRead }
  | { kind: 'position'; jobId: string; position: ServiceOrderPositionRead | null }
  | { kind: 'deletePosition'; position: ServiceOrderPositionRead }

interface PositionsTabProps {
  order: ServiceOrderRead
  /** The role may write `service_orders`; without it every change is hidden (ADR-104). */
  canWrite: boolean
  /** Ready for billing or cancelled (table 3.1): changes are disabled with the reason. */
  frozen: boolean
  onOrder: (order: ServiceOrderRead) => void
  onReload: () => void
  /** Opens the dialog «Gruppe hinzufügen» («Eigene Gruppe» of the «Schnellwahl», KAN-1667). */
  onAddJob: () => void
}

function IconAction({ label, disabledReason, onClick, children }: { label: string; disabledReason: string | null; onClick: () => void; children: ReactNode }) {
  return (
    // A disabled button fires no hover event: the Tooltip sits on a span around it, so the
    // reason shows (ADR-061: disabled with its explanation).
    <Tooltip label={disabledReason ?? label}>
      <span>
        <ActionIcon variant="subtle" color="gray" aria-label={label} disabled={disabledReason !== null} onClick={onClick}>
          {children}
        </ActionIcon>
      </span>
    </Tooltip>
  )
}

/**
 * D3 «Positionen» (KAN-810 criteria 2–4): each job as a card — its name, the
 * billing category «Kunde» as a badge, its answer state — with its positions
 * (kind · description · quantity with its unit · price net · net · incl. VAT,
 * every figure the server's), then «Auftragstotal je Zahler».
 */
export function PositionsTab({ order, canWrite, frozen, onOrder, onReload, onAddJob }: PositionsTabProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [pending, setPending] = useState<Pending | null>(null)
  const frozenReason = frozen ? t('serviceOrder.actions.frozen') : null
  const ifMatch = { 'If-Match': String(order.version) }

  const done = (updated: ServiceOrderRead) => {
    onOrder(updated)
    setPending(closeOnly(pending))
  }

  const quantity = (position: ServiceOrderPositionRead) => {
    if (position.kind === 'text') return ''
    if (position.kind === 'labour_fixed') return '1'
    // KAN-964 PR-4: an article's quantity in its unit.
    if (position.kind === 'article') {
      if (position.quantity == null) return '—'
      const shown = formatNumber(decimal(position.quantity))
      return position.article ? `${shown} ${position.article.unit}` : shown
    }
    return position.time ? formatLabourTime(t, position.time.quantity, position.time.unit) : '—'
  }

  const money = (value: string | null | undefined) => (value == null ? '' : formatCurrencyChf(decimal(value)))

  // The last answer, as recorded (check 4: who, how and when) — never a sentence nobody typed.
  const lastAnswer = (job: ServiceOrderJobRead) => {
    const answers = job.answers ?? []
    const answer = answers[answers.length - 1]
    if (!answer) return null
    return t('serviceOrder.answer.last', {
      result: t(`serviceOrder.answer.result.${answer.result}`),
      channel: t(`serviceOrder.answer.channel.${answer.channel}`),
      who: answer.recordedByLabel ?? t('serviceOrder.history.unknownUser'),
      when: clockDateTime(answer.recordedAt, locale),
    })
  }

  // Section 3.2: the order says who entered each price and when.
  const pricedBy = (position: ServiceOrderPositionRead) =>
    position.pricedAt
      ? t('serviceOrder.answer.pricedBy', {
          who: position.pricedByLabel ?? t('serviceOrder.history.unknownUser'),
          when: clockDateTime(position.pricedAt, locale),
        })
      : null

  // Decision 54: a stopped job is not changed — mirrored with its reason; the server decides.
  const reasonFor = (job: ServiceOrderJobRead) =>
    frozenReason ?? (job.stopped ? t('apiRefusal.reasons.service_order_job_stopped') : null)
  // KAN-891: work holding a failed check open is not deleted until a pass or the customer's no or
  // stop — mirrored with its reason; the server decides (`service_order_check_failed_open`).
  const heldReason = t('apiRefusal.reasons.service_order_check_failed_open')
  const jobHoldsFail = (job: ServiceOrderJobRead) => job.positions.some((position) => position.holdsFailedCheck)

  const positionMenu = (job: ServiceOrderJobRead, position: ServiceOrderPositionRead): RowMenuGroups => {
    const editReason = reasonFor(job)
    const deleteReason = editReason ?? (position.holdsFailedCheck ? heldReason : null)
    // KAN-964 PR-5: an article line is changed in D13's «Artikel», as every other line.
    return {
      edit: [
        {
          label: t('serviceOrder.positions.edit'),
          icon: <Pencil size={14} />,
          onClick: () => setPending({ kind: 'position', jobId: job.id, position }),
          disabled: editReason !== null,
          disabledReason: editReason ?? undefined,
          shortcut: 'edit',
        },
      ],
      destructive: [
        {
          label: t('serviceOrder.positions.delete'),
          icon: <Trash2 size={14} />,
          onClick: () => setPending({ kind: 'deletePosition', position }),
          disabled: deleteReason !== null,
          disabledReason: deleteReason ?? undefined,
        },
      ],
    }
  }

  const jobCard = (job: ServiceOrderJobRead) => (
    <Paper key={job.id} withBorder radius="md" data-testid={`job-${job.id}`}>
      <Group justify="space-between" p="md" wrap="nowrap">
        <Stack gap={2}>
          <Text fw={600}>{jobTitle(t, job)}</Text>
          {lastAnswer(job) && (
            <Text size="xs" c="dimmed" data-testid={`last-answer-${job.id}`}>
              {lastAnswer(job)}
            </Text>
          )}
        </Stack>
        <Group gap="xs" wrap="nowrap">
          <Badge tone="purple" icon={<Tag size={12} />}>
            {t(`serviceOrder.billingCategory.${job.billingCategory}`)}
          </Badge>
          <Badge tone={ANSWER_TONE[job.answerState]} dot>
            {t(`serviceOrder.answerState.${job.answerState}`)}
          </Badge>
          {job.acceptedBefore && (
            <Badge tone="slate" icon={<History size={12} />}>
              {t('serviceOrder.answer.acceptedBefore', { amount: money(job.acceptedBefore.gross) })}
            </Badge>
          )}
          {job.stopped && (
            <Badge tone="destructive" icon={<CircleStop size={12} />}>
              {t(job.hoursBilled ? 'serviceOrder.answer.stoppedBilled' : 'serviceOrder.answer.stoppedNotBilled')}
            </Badge>
          )}
          {canWrite && (
            <>
              <IconAction label={t('serviceOrder.jobs.rename')} disabledReason={reasonFor(job)} onClick={() => setPending({ kind: 'renameJob', job })}>
                <Pencil size={16} />
              </IconAction>
              <IconAction
                label={t('serviceOrder.jobs.delete')}
                disabledReason={
                  frozenReason ??
                  (DELETABLE_JOB_STATES.has(job.answerState)
                    ? jobHoldsFail(job) ? heldReason : null
                    : t('apiRefusal.reasons.service_order_job_accepted'))
                }
                onClick={() => setPending({ kind: 'deleteJob', job })}
              >
                <Trash2 size={16} />
              </IconAction>
              <Tooltip label={reasonFor(job)} disabled={reasonFor(job) === null}>
                <span>
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<Plus size={14} />}
                    disabled={reasonFor(job) !== null}
                    onClick={() => setPending({ kind: 'position', jobId: job.id, position: null })}
                  >
                    {t('serviceOrder.jobs.addPosition')}
                  </Button>
                </span>
              </Tooltip>
            </>
          )}
        </Group>
      </Group>
      {job.positions.length === 0 ? (
        job.additionNumber != null && job.answerState === 'accepted' ? (
          <TakenOverNote job={job} of={order.jobs.find((other) => other.id === job.additionOfJobId)} />
        ) : (
          <Text size="sm" c="dimmed" px="md" pb="md">
            {t('serviceOrder.jobs.noPositions')}
          </Text>
        )
      ) : (
        <>
        <TakenOverNote job={job} of={order.jobs.find((other) => other.id === job.additionOfJobId)} />
        <Table verticalSpacing="xs" horizontalSpacing="md" withTableBorder={false}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('serviceOrder.positions.columns.kind')}</Table.Th>
              <Table.Th>{t('serviceOrder.positions.columns.text')}</Table.Th>
              <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.quantity')}</Table.Th>
              <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.unitPriceNet')}</Table.Th>
              <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.net')}</Table.Th>
              <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.gross')}</Table.Th>
              {canWrite && <Table.Th />}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {job.positions.map((position) => (
              <Table.Tr key={position.id} data-testid={`position-${position.id}`}>
                <Table.Td>
                  <Group gap={6} wrap="nowrap">
                    <PositionKindIcon kind={position.kind} />
                    <Text size="sm">{t(`serviceOrder.kind.${position.kind}`)}</Text>
                  </Group>
                </Table.Td>
                <Table.Td>
                  <Group gap={6} wrap="wrap">
                    <Text size="sm">{position.text}</Text>
                    {/* KAN-1175: «Prüfung nötig» on the row, as the catalogue shows it (ServicePackagesPage). */}
                    {position.checkNeeded && (
                      <Badge tone="purple">
                        {t('serviceOrder.positions.checkBadge')}
                      </Badge>
                    )}
                  </Group>
                  {position.kind !== 'text' && (
                    <Text size="xs" c="dimmed">
                      {[
                        position.kind === 'article'
                          ? t('serviceOrder.kindDetail.article', { number: position.article?.number ?? '' })
                          : t(`serviceOrder.kindDetail.${position.kind}`),
                        position.labourCategoryLabel,
                        position.kind === 'labour_fixed' && position.time
                          ? formatLabourTime(t, position.time.quantity, position.time.unit)
                          : null,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </Text>
                  )}
                  {pricedBy(position) && (
                    <Text size="xs" c="dimmed" data-testid={`priced-by-${position.id}`}>
                      {pricedBy(position)}
                    </Text>
                  )}
                  <ReplacesNote position={position} />
                </Table.Td>
                <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                  {quantity(position)}
                  {position.timeToBillMinutes != null && (
                    <Text size="xs" c="dimmed" data-testid={`time-to-bill-${position.id}`}>
                      {t('serviceOrderBilling.position.toBill', { time: formatBillMinutes(t, position.timeToBillMinutes) })}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{money(position.unitPrice?.net)}</Table.Td>
                <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{money(position.lineNet)}</Table.Td>
                <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap', fontWeight: 600 }}>{money(position.lineGross)}</Table.Td>
                {canWrite && (
                  <Table.Td style={{ whiteSpace: 'nowrap', textAlign: 'right' }}>
                    {/* KAN-950 (ADR-061): a position's actions are its row menu, not a pencil and a bin. */}
                    <RowMenu groups={positionMenu(job, position)} ariaLabel={t('common.rowActionsLabel')} />
                  </Table.Td>
                )}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        </>
      )}
      <AnsweredLines job={job} locale={locale} />
    </Paper>
  )

  return (
    <Stack gap="md">
      {/* KAN-1667: the «Schnellwahl» stands above the groups while the order takes new ones, and «Eigene
          Gruppe» in it opens the dialog this button opened. Frozen, the button says why it does nothing. */}
      {canWrite && !frozen && (
        <PackageQuickChoice form="chips" order={order} onOrder={onOrder} onReload={onReload} onOwnWork={onAddJob} />
      )}
      {canWrite && frozen && (
        <Group>
          <Tooltip label={frozenReason}>
            <span>
              <Button variant="default" leftSection={<Plus size={16} />} disabled data-testid="jobs-add">
                {t('serviceOrder.actions.addJob')}
              </Button>
            </span>
          </Tooltip>
        </Group>
      )}
      {order.jobs.length === 0 && (
        <Text size="sm" c="dimmed" data-testid="jobs-empty">
          {/* KAN-1247: a frozen order cannot take a group, so it is not invited to add one. */}
          {t(frozen ? 'serviceOrder.jobs.emptyFrozen' : 'serviceOrder.jobs.empty')}
        </Text>
      )}
      {order.jobs.map(jobCard)}
      <OrderTotalsCard totals={order.totals} payerLabel={order.invoiceRecipient.label} />
      {/* KAN-1005, D1 = A: removed jobs with what the customer answered, read-only, at the end. */}
      <RemovedJobs jobs={order.removedJobs ?? []} locale={locale} />

      <JobNameDialog
        opened={pending?.kind === 'renameJob'}
        title={t('serviceOrder.jobs.dialog.renameTitle')}
        submitLabel={t('common.save')}
        initialName={pending?.kind === 'renameJob' ? pending.job.name : ''}
        onClose={() => setPending(closeOnly(pending))}
        onSave={async (name) => {
          if (pending?.kind !== 'renameJob') return
          done(await api.patch<ServiceOrderRead>(`/service-orders/${order.id}/jobs/${pending.job.id}`, { name }, ifMatch))
        }}
        onReload={onReload}
      />
      <ConfirmDeleteDialog
        opened={pending?.kind === 'deleteJob'}
        title={t('serviceOrder.jobs.delete')}
        body={
          pending?.kind === 'deleteJob'
            ? // KAN-1005 (ADR-278 (2)): a job with an answer is removed, kept under «Entfernte Gruppen».
              t((pending.job.answers ?? []).length > 0 ? 'serviceOrder.jobs.deleteBodyKept' : 'serviceOrder.jobs.deleteBody', {
                name: jobTitle(t, pending.job),
              })
            : ''
        }
        onClose={() => setPending(closeOnly(pending))}
        onConfirm={async () => {
          if (pending?.kind !== 'deleteJob') return
          done(await api.delete<ServiceOrderRead>(`/service-orders/${order.id}/jobs/${pending.job.id}`, ifMatch))
        }}
        onReload={onReload}
      />
      <ConfirmDeleteDialog
        opened={pending?.kind === 'deletePosition'}
        title={t('serviceOrder.positions.delete')}
        body={pending?.kind === 'deletePosition' ? t('serviceOrder.positions.deleteBody', { text: pending.position.text }) : ''}
        onClose={() => setPending(closeOnly(pending))}
        onConfirm={async (confirmed) => {
          if (pending?.kind !== 'deletePosition') return
          const confirm = confirmed ? '?confirmWhileClocked=true' : ''
          done(await api.delete<ServiceOrderRead>(`/service-orders/${order.id}/positions/${pending.position.id}${confirm}`, ifMatch))
        }}
        onReload={onReload}
      />
      {pending?.kind === 'position' && (
        <PositionDialog
          opened
          order={order}
          jobId={pending.jobId}
          position={pending.position}
          onClose={() => setPending(closeOnly(pending))}
          onSaved={done}
          onReload={onReload}
        />
      )}
    </Stack>
  )
}
