import { useState } from 'react'
import { Button, Chip, Group, Input, Select, Skeleton, Stack, Text, Textarea } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { category, FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type {
  WorktimeAbsenceChangeRequest,
  WorktimeAbsenceChoice,
  WorktimeAbsenceRead,
  WorktimeAbsenceWrite,
  WorktimeLedPerson,
} from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { entryName } from '../../../shared/displayNames'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useFocusRefused } from '../../../shared/useFocusRefused'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useSave } from '../../../shared/useSave'
import { absencePath, choicesQuery, personAbsencesPath, previewQuery } from '../absenceQueries'
import { EMPTY_PERIOD, formToPeriod, periodProblems, periodToForm, type PeriodForm } from '../period'
import { AbsencePreview } from './AbsencePreview'
import { PeriodFields } from './PeriodFields'

/** How many kinds stand as chips at once (Z.05), the first of the Betrieb's order; the rest: «Weitere». */
const CHIPS = 6
const NOTE_LENGTH = 500

export type AbsenceAsk =
  /** The person asks for, or reports, their own. */
  | { kind: 'request' }
  /** Entered for a person one leads, also for days that are past. */
  | { kind: 'enter'; people: WorktimeLedPerson[] }
  /** Changed at once: a request, or an absence that needs no decision. */
  | { kind: 'change'; absence: WorktimeAbsenceRead }
  /** Of an approved one: another period, which waits for a decision. */
  | { kind: 'askChange'; absence: WorktimeAbsenceRead }

/** «Absenz beantragen» (Z.05, FR-Z-15), and the same form to enter one for somebody and to change one. The
 * PUT replaces the whole absence, so every field is always sent. */
export function AbsenceDialog({
  dealershipId,
  ask,
  onClose,
  onSaved,
  onReload,
}: {
  dealershipId: string
  ask: AbsenceAsk
  onClose: () => void
  onSaved: (absence: WorktimeAbsenceRead) => void
  onReload: () => void
}) {
  const { t, i18n } = useTranslation()
  const { user } = useAuth()
  const absence = 'absence' in ask ? ask.absence : null
  const [personId, setPersonId] = useState<string | null>(ask.kind === 'enter' ? null : (absence?.userId ?? user?.id ?? null))
  const own = personId === user?.id
  const [picked, setPicked] = useState<string | null>(absence?.category.id ?? null)
  const [allKinds, setAllKinds] = useState(false)
  const [form, setForm] = useState<PeriodForm>(() => (absence ? periodToForm(absence) : EMPTY_PERIOD))
  const [note, setNote] = useState(absence?.note ?? '')
  const { refusal, reloadLabel, submitting, submit } = useSave('worktime.saveError')
  const { ref, focus } = useFocusRefused()
  const createKey = useIdempotencyKey()

  const choices = useQuery(choicesQuery(dealershipId))
  const offered: Pick<WorktimeAbsenceChoice, 'id' | 'name' | 'nameTranslations' | 'colour'>[] = choices.data?.items ?? []
  // One that is no longer offered stays with the absence that has it.
  const kinds = absence && !offered.some((kind) => kind.id === absence.category.id) ? [absence.category, ...offered] : offered
  const categoryId = picked ?? kinds[0]?.id ?? null
  const kind = choices.data?.items.find((choice) => choice.id === categoryId)
  // The person cancels an absence and enters another kind anew; another period is all they ask for.
  const kindFixed = ask.kind === 'askChange' || (ask.kind === 'change' && own)
  const shownKinds = allKinds ? kinds : kinds.filter((choice, index) => index < CHIPS || choice.id === categoryId)

  const problems = periodProblems(form)
  const sentence = (field: keyof typeof problems) => (problems[field] ? t(`worktime.missing.${problems[field]}`) : undefined)
  const missing = useMissingFields({
    person: personId === null ? t('worktime.missing.person') : undefined,
    category: categoryId === null ? t('worktime.missing.category') : undefined,
    firstDay: sentence('firstDay'),
    lastDay: sentence('lastDay'),
    startsAt: sentence('startsAt'),
    endsAt: sentence('endsAt'),
    weekdays: sentence('weekdays'),
  })

  const complete = personId !== null && categoryId !== null && Object.keys(problems).length === 0
  const [settled] = useDebouncedValue(form, 300)
  const asked = complete ? { userId: personId, categoryId, period: formToPeriod(settled), absenceId: absence?.id } : null
  const preview = useQuery({
    ...previewQuery(dealershipId, asked),
    // Until the typing pauses nothing is asked, and what was answered last stays in sight.
    enabled: complete && settled === form,
    placeholderData: keepPreviousData,
  })
  const answer = complete ? preview.data : undefined
  const waits = answer ? answer.resultingState === 'requested' : (kind?.needsApproval ?? true)

  const send = async () => {
    const period = formToPeriod(form)
    const ifMatch: Record<string, string> = absence ? { 'If-Match': String(absence.version) } : {}
    if (ask.kind === 'askChange') {
      const body: WorktimeAbsenceChangeRequest = { period }
      return api.post<WorktimeAbsenceRead>(`${absencePath(dealershipId, ask.absence.id)}/change-request`, body, ifMatch)
    }
    const body: WorktimeAbsenceWrite = { ...period, categoryId: categoryId!, note: note.trim() || null }
    if (absence) return api.put<WorktimeAbsenceRead>(absencePath(dealershipId, absence.id), body, ifMatch)
    const path = personAbsencesPath(dealershipId, personId!)
    const entered = await api.post<WorktimeAbsenceRead>(path, body, createKey.headers([path, body]))
    createKey.renew()
    return entered
  }

  const whatHappens = () => {
    if (!answer) return null
    if (answer.goesTo.length > 0) return t('worktime.dialog.goesTo', { names: answer.goesTo.join(', ') })
    if (waits) return t(own ? 'worktime.dialog.goesToNobody' : 'worktime.dialog.staysOpen')
    if (!own) return t('worktime.dialog.enteredForSomebody')
    return t('worktime.dialog.enteredAtOnce')
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t(`worktime.dialog.title.${ask.kind}`)}
      submitLabel={
        ask.kind === 'change' ? t('common.save') : t(ask.kind === 'askChange' || (own && waits) ? 'worktime.dialog.request' : 'worktime.dialog.enter')
      }
      cancelLabel={t('common.cancel')}
      size="lg"
      submitting={submitting}
      onSubmit={() => {
        if (!missing.guard()) return focus()
        return submit(async () => onSaved(await send()))
      }}
    >
      <Stack gap="md" ref={ref}>
        {ask.kind === 'enter' && (
          <Select
            label={t('worktime.dialog.person')}
            required
            searchable
            data={ask.people.map((person) => ({ value: person.userId, label: person.userLabel }))}
            value={personId}
            onChange={setPersonId}
            nothingFoundMessage={t('worktime.dialog.personNotFound')}
            error={missing.error('person')}
            data-autofocus
          />
        )}
        {kindFixed ? (
          <Input.Wrapper label={t('worktime.dialog.category')} labelElement="div">
            <Text fz="sm">{absence && entryName(absence.category, i18n.language)}</Text>
          </Input.Wrapper>
        ) : (
          <Input.Wrapper label={t('worktime.dialog.category')} labelElement="div" error={missing.error('category')}>
            {choices.isLoading && <Skeleton height={32} mt={4} />}
            {choices.isError && (
              <Text fz="sm" c="red" role="alert">
                {apiRefusalText(t, choices.error, 'worktime.loadError')}
              </Text>
            )}
            <Chip.Group value={categoryId ?? ''} onChange={(value) => setPicked(value as string)}>
              <Group gap="xs" mt={4} mb={4} role="radiogroup" aria-label={t('worktime.dialog.category')}>
                {shownKinds.map((choice) => (
                  <Chip key={choice.id} value={choice.id} size="sm" variant="outline">
                    <Group gap={6} wrap="nowrap" component="span" display="inline-flex">
                      <span aria-hidden="true" style={{ width: 8, height: 8, borderRadius: '50%', background: category[choice.colour] }} />
                      {entryName(choice, i18n.language)}
                    </Group>
                  </Chip>
                ))}
                {shownKinds.length < kinds.length && (
                  <Button variant="subtle" size="compact-sm" onClick={() => setAllKinds(true)}>
                    {t('worktime.dialog.more')}
                  </Button>
                )}
              </Group>
            </Chip.Group>
          </Input.Wrapper>
        )}
        <PeriodFields form={form} onChange={setForm} error={missing.error} />
        <AbsencePreview preview={answer} error={complete ? preview.error : null} holidays={kind?.takesHolidayDays ?? false} />
        {ask.kind !== 'askChange' && (
          <Textarea
            label={t('worktime.dialog.note')}
            placeholder={t('worktime.dialog.notePlaceholder')}
            // Said in full beside the field, not behind an icon: nothing about health belongs in it (PRD, revDSG).
            description={t('worktime.dialog.noteHint')}
            inputWrapperOrder={['label', 'input', 'description', 'error']}
            autosize
            minRows={1}
            maxLength={NOTE_LENGTH}
            value={note}
            onChange={(event) => setNote(event.currentTarget.value)}
          />
        )}
        <Text fz="sm" c="dimmed" role="status">
          {whatHappens()}
        </Text>
        {/* Beside the button: the dialog can be longer than the window. */}
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
      </Stack>
    </FormDialog>
  )
}
