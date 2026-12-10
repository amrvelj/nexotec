import { useState } from 'react'
import { Button, Paper, Stack, Text } from '@mantine/core'
import { Archive, ChevronDown, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { ServiceOrderRead } from '../../../../api/types'
import { clockDateTime } from '../../phone/workshopTime'
import { AnsweredLinesTable } from './AnsweredLines'
import { jobTitle } from '../../jobTitle'

type RemovedJob = NonNullable<ServiceOrderRead['removedJobs']>[number]

/**
 * KAN-1005, D1 = A (Anto, 2026-12-06; ADR-278 (2)): «Entfernte Gruppen» — a job that had an
 * answer is never deleted, only removed, and stays readable here: who removed it and when,
 * each answer as recorded, and the lines as the customer answered them. Read-only, at the end
 * of «Positionen», closed by default; absent when the order has none.
 */
export function RemovedJobs({ jobs, locale }: { jobs: RemovedJob[]; locale: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  if (jobs.length === 0) return null

  const answerLine = (answer: RemovedJob['answers'][number]) =>
    t('serviceOrder.answer.last', {
      result: t(`serviceOrder.answer.result.${answer.result}`),
      channel: t(`serviceOrder.answer.channel.${answer.channel}`),
      who: answer.recordedByLabel ?? t('serviceOrder.history.unknownUser'),
      when: clockDateTime(answer.recordedAt, locale),
    })

  return (
    <Stack gap="xs" data-testid="removed-jobs">
      <Button
        variant="subtle"
        color="gray"
        size="compact-sm"
        leftSection={open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        style={{ alignSelf: 'flex-start' }}
      >
        {t('serviceOrder.removedJobs.toggle', { count: jobs.length })}
      </Button>
      {open &&
        jobs.map((job) => (
          <Paper key={job.id} withBorder radius="md" p="md" data-testid={`removed-job-${job.id}`} style={{ opacity: 0.9 }}>
            <Stack gap="xs">
              <Stack gap={2}>
                <Text fw={600}>
                  <Archive size={14} style={{ marginRight: 6, verticalAlign: '-2px' }} />
                  {jobTitle(t, job)}
                </Text>
                <Text size="xs" c="dimmed">
                  {t('serviceOrder.removedJobs.removedBy', {
                    who: job.removedByLabel ?? t('serviceOrder.history.unknownUser'),
                    when: clockDateTime(job.removedAt, locale),
                  })}
                </Text>
              </Stack>
              {job.answers.map((answer) => (
                <Stack key={answer.id} gap={4}>
                  <Text size="sm">{answerLine(answer)}</Text>
                  {answer.note && (
                    <Text size="xs" c="dimmed">
                      {answer.note}
                    </Text>
                  )}
                  {(answer.lines ?? []).length > 0 && (
                    <AnsweredLinesTable lines={answer.lines ?? []} testId={`removed-answer-lines-${answer.id}`} />
                  )}
                </Stack>
              ))}
            </Stack>
          </Paper>
        ))}
    </Stack>
  )
}
