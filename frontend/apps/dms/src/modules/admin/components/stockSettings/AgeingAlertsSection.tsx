import { useCallback, useEffect } from 'react'
import { Radio, Stack, Text, TextInput } from '@mantine/core'
import { Hourglass } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { DealershipRead } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { SectionCard } from '../business/SectionCard'
import { useDealershipPatch } from '../business/useDealershipPatch'
import { useRecordForm } from '../business/useRecordForm'

/** The nightly check's default when the Betrieb set none (`DEFAULT_AGEING_ALERT_THRESHOLDS`). */
export const DEFAULT_AGEING_ALERT_DAYS = [30, 60, 90] as const

type Mode = 'default' | 'own' | 'none'

interface Form {
  mode: Mode
  days: string
}

const toForm = (d: DealershipRead): Form => {
  const own = d.ageingAlertThresholds
  if (own == null) return { mode: 'default', days: DEFAULT_AGEING_ALERT_DAYS.join(', ') }
  if (own.length === 0) return { mode: 'none', days: '' }
  return { mode: 'own', days: own.join(', ') }
}

/** «14, 45 90» → [14, 45, 90]; a word that is no whole number of days, or a day named twice, is the reason it is not. */
export function parseAgeingDays(text: string): { days: number[] } | { problem: 'empty' | 'invalid' | 'repeated' } {
  const words = text.split(/[\s,;]+/).filter((w) => w !== '')
  if (words.length === 0) return { problem: 'empty' }
  if (!words.every((w) => /^\d+$/.test(w) && Number(w) >= 1)) return { problem: 'invalid' }
  const days = words.map(Number)
  if (new Set(days).size !== days.length) return { problem: 'repeated' }
  return { days: [...days].sort((a, b) => a - b) }
}

/**
 * Verwaltung › Verkauf › Bestand › «Standzeit-Hinweise» (KAN-1628; PRD-Stock FR-I-14, A-RULE-0):
 * after how many days on the lot the managers are told a car stands long. The Betrieb keeps the
 * default (30, 60 and 90 days), names its own days, or switches the hints off. It drives the
 * nightly notice only (ADR-440), never the list's fixed colour cue. One PATCH of the dealership,
 * If-Match from the record the form was loaded from; the writes are the manager's (a 403 is said
 * beneath the section).
 */
export function AgeingAlertsSection({ dealership }: { dealership: DealershipRead }) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const { form, set, dirty, markSaved, loaded } = useRecordForm(dealership, useCallback(toForm, []))
  const patch = useDealershipPatch(dealership.id)
  const { resetSaved } = patch

  const parsed = form.mode === 'own' ? parseAgeingDays(form.days) : null
  const problem = parsed && 'problem' in parsed ? parsed.problem : null
  const wanted: number[] | null = form.mode === 'default' ? null : form.mode === 'none' ? [] : parsed && 'days' in parsed ? parsed.days : null
  const stored = loaded.ageingAlertThresholds ?? null
  const changed = problem === null && JSON.stringify(wanted) !== JSON.stringify(stored)

  useEffect(() => {
    if (dirty) resetSaved()
  }, [dirty, resetSaved])

  const save = () =>
    patch.save(
      { changes: { ageingAlertThresholds: wanted }, version: loaded.version },
      { onSuccess: (updated: DealershipRead) => markSaved(updated) },
    )

  const choose = (mode: Mode) => {
    set('mode', mode)
    if (mode === 'own' && form.days.trim() === '') set('days', DEFAULT_AGEING_ALERT_DAYS.join(', '))
  }

  return (
    <SectionCard
      title={t('business.ageingAlerts.title')}
      icon={<Hourglass size={20} />}
      onSave={save}
      dirty={dirty && (changed || problem !== null)}
      saveBlocked={problem !== null}
      saveBlockedReason={problem ? t(`business.ageingAlerts.problems.${problem}`) : null}
      saving={patch.saving}
      error={patch.error}
      onDismissError={patch.clearError}
      saved={patch.saved}
    >
      <Stack gap="md">
        <Text c="dimmed" fz="sm">
          {t('business.ageingAlerts.hint')}
        </Text>
        <Radio.Group value={form.mode} onChange={(v) => choose(v as Mode)} label={t('business.ageingAlerts.choice')}>
          <Stack gap="xs" mt="xs">
            <Radio value="default" label={t('business.ageingAlerts.default', { list: DEFAULT_AGEING_ALERT_DAYS.join(', ') })} />
            <Radio value="own" label={t('business.ageingAlerts.own')} />
            <Radio value="none" label={t('business.ageingAlerts.none')} />
          </Stack>
        </Radio.Group>
        {form.mode === 'own' && (
          <TextInput
            {...hint(t('business.ageingAlerts.days'), t('business.ageingAlerts.daysHint'))}
            value={form.days}
            onChange={(e) => set('days', e.currentTarget.value)}
            error={problem ? t(`business.ageingAlerts.problems.${problem}`) : undefined}
            inputMode="numeric"
            maw={360}
          />
        )}
        {form.mode === 'none' && (
          <Text fz="sm" role="note">
            {t('business.ageingAlerts.noneNote')}
          </Text>
        )}
      </Stack>
    </SectionCard>
  )
}
