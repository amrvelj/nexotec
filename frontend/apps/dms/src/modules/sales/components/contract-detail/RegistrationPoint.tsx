import { useEffect, useRef, useState } from 'react'
import { Button, Checkbox, Group, Radio, Stack, Text, TextInput } from '@mantine/core'
import { Square, SquareCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, focusRefusedEntry, purple, slate } from '@nexotec/ui-kit'
import type { SalesContractRegistrationPointRead, SalesContractRegistrationPointUpdate, SalesContractRegistrationRead } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { DateField } from '../../../../shared/DateField'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { formatDate, formatDateOnly, todayLocalIsoDate } from '../../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { SaveRefusal } from './SaveRefusal'
import { useRegistrationSave } from './useContractRegistration'

type Code = SalesContractRegistrationPointRead['code']
type PlateKind = NonNullable<SalesContractRegistrationPointRead['plateKind']>

const PLATE_KINDS: PlateKind[] = ['own', 'new', 'none']
/** Their day says when they were done, so an open one has none and a tick fills in today. */
const DAY_OF_DONE: Code[] = ['new_registration_doc', 'buyer_papers_given']
const WITH_DATE: Code[] = [...DAY_OF_DONE, 'insurance', 'mfk']

export interface RegistrationPointProps {
  point: SalesContractRegistrationPointRead
  /** Which paper «Fahrzeugpapier zur Einlösung» is, by the car. */
  paper: SalesContractRegistrationRead['paper']
  canWrite: boolean
  /** The id of the note saying why no point can be saved yet; undefined when they can. */
  blockedBy?: string
  onSave: (code: Code, version: number, body: SalesContractRegistrationPointUpdate) => Promise<void>
}

/**
 * KAN-1378 (HO-04; H-7): one point of the registration — ticked, «entfällt» or taken back, saved on
 * its own with who and when. What a point carries (a date, the insurer, the kind of the plates) is
 * saved with the tick or by its own «Speichern». A tick or a choice shows what was pressed and is
 * never disabled while it is being saved: the keyboard keeps its place, and a second press goes too.
 */
export function RegistrationPoint({ point, paper, canWrite, blockedBy, onSave }: RegistrationPointProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const hint = useFieldHint()
  const { saving, chosen, error, run, dismiss } = useRegistrationSave<SalesContractRegistrationPointUpdate>()
  const [noChanges, setNoChanges] = useState(false)
  const rowRef = useRef<HTMLDivElement>(null)

  const { code } = point
  const { state, plateKind = null, previousDocumentReceived = false } = { ...point, ...chosen }
  const done = state === 'done'
  const isDayOfDone = DAY_OF_DONE.includes(code)
  const savedDate = point.date ?? (isDayOfDone && point.state !== 'done' ? todayLocalIsoDate() : '')
  const savedInsurer = point.insurer ?? ''
  const [date, setDate] = useState(savedDate)
  const [insurer, setInsurer] = useState(savedInsurer)
  useEffect(() => {
    setDate(savedDate)
    setInsurer(savedInsurer)
  }, [savedDate, savedInsurer])
  const missing = useMissingFields({ date: isDayOfDone && !date ? t('contractDetail.registration.dayMissing') : undefined })

  const label = code === 'papers_in' && paper ? t(`contractDetail.registration.paper.${paper}`) : t(`contractDetail.registration.point.${code}`)
  const editable = canWrite && blockedBy === undefined && state !== 'not_applicable'

  const save = async (change: SalesContractRegistrationPointUpdate) => {
    setNoChanges(false)
    dismiss()
    // Every save carries the date, so one that cannot be read holds them all (KAN-1045).
    if (focusRefusedEntry(rowRef.current)) return
    const next = change.state ?? state
    if (next === 'done' && !missing.guard()) return
    const body: SalesContractRegistrationPointUpdate = {
      state,
      ...(WITH_DATE.includes(code) ? { date: isDayOfDone && next !== 'done' ? null : date || null } : {}),
      ...(code === 'insurance' ? { insurer: insurer.trim() || null } : {}),
      ...(code === 'plates' ? { plateKind, previousDocumentReceived } : {}),
      ...change,
    }
    await run(() => onSave(code, point.version ?? 0, body), body)
  }
  const saveFields = () => {
    dismiss()
    if (focusRefusedEntry(rowRef.current)) return
    if (date === savedDate && insurer.trim() === savedInsurer) return setNoChanges(true)
    void save({})
  }

  const closedOn = point.closedAt
    ? t(point.closedByLabel ? 'contractDetail.registration.closedBy' : 'contractDetail.registration.closed', {
        date: formatDate(point.closedAt, locale),
        name: point.closedByLabel ?? '',
      })
    : null
  // What a reader sees in place of the fields.
  const facts = [
    point.date && `${t(`contractDetail.registration.date.${code}`)}: ${formatDateOnly(point.date, locale)}`,
    point.insurer,
    point.plateKind && t(`contractDetail.registration.plate.${point.plateKind}`),
    point.previousDocumentReceived && t('contractDetail.registration.previousDocument'),
  ].filter(Boolean)

  return (
    <Stack ref={rowRef} gap={6} data-testid={`registration-point-${code}`}>
      <Group justify="space-between" gap="sm">
        <Group gap="xs">
          {canWrite ? (
            <Checkbox
              label={label}
              checked={done}
              disabled={!editable}
              aria-describedby={blockedBy}
              onChange={(e) => void save({ state: e.currentTarget.checked ? 'done' : 'open' })}
            />
          ) : (
            // KAN-1649: for a role that may not write contracts a mark, never a disabled box (ADR-104).
            <Group gap="sm" wrap="nowrap">
              {done ? (
                <SquareCheck size={20} color={purple[6]} role="img" aria-label={t('common.yes')} />
              ) : (
                <Square size={20} color={slate[4]} role="img" aria-label={t('common.no')} />
              )}
              <Text size="sm">{label}</Text>
            </Group>
          )}
          {point.optional && (
            <Text size="sm" c="dimmed">
              {t('contractDetail.registration.optional')}
            </Text>
          )}
          {state === 'not_applicable' && <Badge tone="slate">{t('contractDetail.registration.notApplicable')}</Badge>}
          {point.expired && <Badge tone="warning">{t('contractDetail.registration.expired')}</Badge>}
          {closedOn && (
            <Text size="sm" c="dimmed">
              {closedOn}
            </Text>
          )}
        </Group>
        {canWrite && blockedBy === undefined && !done && (
          <Button
            variant="subtle"
            size="xs"
            loading={saving}
            aria-label={t(state === 'open' ? 'contractDetail.registration.notApplicableFor' : 'contractDetail.registration.takeBackFor', { point: label })}
            onClick={() => void save({ state: state === 'open' ? 'not_applicable' : 'open' })}
          >
            {t(state === 'open' ? 'contractDetail.registration.setNotApplicable' : 'contractDetail.registration.takeBack')}
          </Button>
        )}
      </Group>

      {!editable && facts.length > 0 && (
        <Text size="sm" c="dimmed" pl={32}>
          {facts.join(' · ')}
        </Text>
      )}
      {editable && WITH_DATE.includes(code) && (
        <Group align="flex-end" gap="md" pl={32}>
          <DateField
            {...(code === 'insurance'
              ? hint(t('contractDetail.registration.date.insurance'), t('contractDetail.registration.insuranceHint'))
              : { label: t(`contractDetail.registration.date.${code}`) })}
            value={date}
            error={missing.error('date')}
            onChange={(next) => {
              setNoChanges(false)
              setDate(next)
            }}
          />
          {code === 'insurance' && (
            <TextInput
              label={t('contractDetail.registration.insurer')}
              value={insurer}
              maxLength={120}
              onChange={(e) => {
                setNoChanges(false)
                setInsurer(e.currentTarget.value)
              }}
            />
          )}
          {(!isDayOfDone || done) && (
            <Button
              variant="default"
              loading={saving}
              aria-label={t('contractDetail.registration.saveFor', { point: label })}
              onClick={saveFields}
            >
              {t('common.save')}
            </Button>
          )}
          {noChanges && (
            <Text c="dimmed" fz="sm" role="status">
              {t('common.noChanges')}
            </Text>
          )}
        </Group>
      )}
      {editable && code === 'plates' && (
        <Stack gap="xs" pl={32}>
          <Radio.Group
            label={t('contractDetail.registration.plateKind')}
            value={plateKind}
            onChange={(value) => void save({ plateKind: value as PlateKind, previousDocumentReceived: false })}
          >
            <Group gap="md" mt={4}>
              {PLATE_KINDS.map((kind) => (
                <Radio key={kind} value={kind} label={t(`contractDetail.registration.plate.${kind}`)} />
              ))}
            </Group>
          </Radio.Group>
          {plateKind === 'own' && (
            <Checkbox
              label={t('contractDetail.registration.previousDocument')}
              checked={previousDocumentReceived}
              onChange={(e) => void save({ previousDocumentReceived: e.currentTarget.checked })}
            />
          )}
        </Stack>
      )}
      <SaveRefusal text={error} onDismiss={dismiss} />
    </Stack>
  )
}
