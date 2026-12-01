import { useEffect, useState } from 'react'
import { Button, Group, Paper, SegmentedControl, Stack, Text, Textarea } from '@mantine/core'
import { ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, FormDialog, slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { QualityCheckCreate, ServiceOrderRead } from '../../../../api/types'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateTime } from '../../../../utils/format'
import { RefusalAlert } from './RefusalAlert'

type Result = 'passed' | 'failed'

/**
 * D10 «Qualitätskontrolle» (KAN-815; the slice page, section 3.6): passed, or not
 * passed with a note — the note is required on a fail and said beside the field,
 * never a held-back button (`ui-forms.md`). Somebody who clocked on the order is
 * refused by the server (ruling 43, check 33), the refusal shown in the UI language.
 */
export function QualityCheckDialog({
  opened,
  order,
  onClose,
  onSaved,
  onReload,
}: {
  opened: boolean
  order: ServiceOrderRead
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const [result, setResult] = useState<Result>('passed')
  const [note, setNote] = useState('')
  const [missing, setMissing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (opened) {
      setResult('passed')
      setNote('')
      setMissing(false)
      setError(null)
    }
  }, [opened])

  const submit = async () => {
    if (result === 'failed' && note.trim() === '') {
      setMissing(true)
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const body: QualityCheckCreate = { passed: result === 'passed' }
      if (note.trim()) body.note = note.trim()
      const path = `/service-orders/${order.id}/quality-checks`
      const updated = await api.post<ServiceOrderRead>(path, body, {
        'If-Match': String(order.version),
        ...idempotency.headers([path, body]),
      })
      idempotency.renew()
      onSaved(updated)
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('serviceOrder.qualityCheck.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.qualityCheck.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <Stack gap="sm">
        <SegmentedControl
          value={result}
          onChange={(value) => {
            setResult(value as Result)
            setMissing(false)
          }}
          data={[
            { value: 'passed', label: t('serviceOrder.qualityCheck.passed') },
            { value: 'failed', label: t('serviceOrder.qualityCheck.failed') },
          ]}
          data-testid="quality-check-result"
        />
        <Textarea
          label={t('serviceOrder.qualityCheck.note')}
          value={note}
          onChange={(e) => {
            setNote(e.currentTarget.value)
            setMissing(false)
          }}
          maxLength={1000}
          autosize
          minRows={3}
          required={result === 'failed'}
          error={missing ? t('serviceOrder.qualityCheck.noteMissing') : undefined}
          data-testid="quality-check-note"
        />
        {error !== null && (
          <RefusalAlert
            error={error}
            fallbackKey="serviceOrder.saveError"
            onReload={() => {
              onReload()
              onClose()
            }}
          />
        )}
      </Stack>
    </FormDialog>
  )
}

/**
 * D3 «Arbeit & Zeit», below the clocks of KAN-814 part 4c (`WorkTimeTab`): D10, the quality check (KAN-815):
 * «Qualitätskontrolle» once the work is done and a position needs it, else why not;
 * every check, newest first, with who, when, the result and the note — a later pass
 * never hides an earlier fail (check 34). The rules are the server's
 * (`qualityCheckRefusal`).
 */
export function WorkTab({ order, onCheck }: { order: ServiceOrderRead; onCheck?: () => void }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const refusal = order.qualityCheckRefusal ?? null
  const checks = order.qualityChecks ?? []

  return (
    <Paper withBorder radius="md" p="lg">
      <Stack gap="sm">
        <Group justify="space-between">
          <Text fw={600} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldCheck size={18} />
            {t('serviceOrder.qualityCheck.title')}
          </Text>
          {onCheck && refusal === null && (
            <Button variant="default" leftSection={<ShieldCheck size={16} />} onClick={onCheck} data-testid="quality-check-open">
              {t('serviceOrder.qualityCheck.title')}
            </Button>
          )}
        </Group>
        {refusal !== null && (
          <Text size="sm" c="dimmed" data-testid="quality-check-refusal">
            {t(`serviceOrder.qualityCheck.refusal.${refusal}`)}
          </Text>
        )}
        {checks.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t('serviceOrder.qualityCheck.none')}
          </Text>
        ) : (
          checks.map((check) => (
            <div
              key={check.id}
              data-testid="quality-check-entry"
              style={{ display: 'grid', gridTemplateColumns: '150px auto 1fr auto', gap: 16, padding: '8px 0', borderBottom: `1px solid ${slate[1]}` }}
            >
              <Text size="sm" ff="monospace" c="dimmed">
                {formatDateTime(check.checkedAt, locale)}
              </Text>
              <Badge tone={check.passed ? 'success' : 'destructive'}>
                {t(check.passed ? 'serviceOrder.qualityCheck.passed' : 'serviceOrder.qualityCheck.failed')}
              </Badge>
              <Text size="sm">{check.note ?? '—'}</Text>
              <Text size="sm" c="dimmed">
                {check.checkedByLabel}
              </Text>
            </div>
          ))
        )}
      </Stack>
    </Paper>
  )
}
