import { useId, useState } from 'react'
import { Checkbox, Stack, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog, NumberInput } from '@nexotec/ui-kit'
import type { PartsArticleGroupRead, PartsReasonRead, PartsUnitRead } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { RefusalAlert } from '../plannerResources/RefusalAlert'
import { useRefusal } from '../plannerResources/refusal'

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const

export type PartsList = 'articleGroups' | 'units' | 'reasons'
export type PartsEntry = PartsArticleGroupRead | PartsUnitRead | PartsReasonRead

/** The fields the dialog sends; on an edit only those that changed. */
export interface PartsEntryBody {
  name?: string
  nameTranslations?: Record<string, string>
  markupPercent?: string | null
  mayAddWithoutAsking?: boolean
  pairwise?: boolean
  takesDecimals?: boolean
}

const isArticleGroup = (entry: PartsEntry | null): entry is PartsArticleGroupRead => entry !== null && 'pairwise' in entry
const isUnit = (entry: PartsEntry | null): entry is PartsUnitRead => entry !== null && 'takesDecimals' in entry

/** A JS number from NumberInput as the decimal string the API takes (ADR-217); null when empty. */
function percentString(value: number | string): string | null {
  if (value === '') return null
  const number = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(number) ? number.toFixed(2) : null
}

const sameTranslations = (a: Record<string, string>, b: Record<string, string>) =>
  JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort())

/**
 * An article group, a unit or a reason of Parts (KAN-963; slice 2, section 5):
 * a name with optional translations (ruling 176). An article group also its
 * markup in percent — empty means none, and that source of a price is skipped —
 * and the ticks «ohne Rückfrage» (ruling 85) and «paarweise» (decision 215); a
 * unit whether it takes decimals. An edit sends only what changed; one that
 * changed nothing sends nothing.
 */
export function PartsEntryDialog({
  list,
  entry,
  title,
  onClose,
  onSave,
  onReload,
}: {
  list: PartsList
  entry: PartsEntry | null
  title: string
  onClose: () => void
  /** Null on an edit that changed nothing: the dialog only closes. */
  onSave: (body: PartsEntryBody | null) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const withoutAskingHintId = useId()
  const pairwiseHintId = useId()
  const decimalsHintId = useId()
  const group = list === 'articleGroups'
  const unit = list === 'units'
  const [name, setName] = useState(entry?.name ?? '')
  const [translations, setTranslations] = useState<Record<string, string>>({ ...(entry?.nameTranslations ?? {}) })
  const [markup, setMarkup] = useState<number | string>(
    isArticleGroup(entry) && entry.markupPercent !== null ? Number(entry.markupPercent) : '',
  )
  const [withoutAsking, setWithoutAsking] = useState(isArticleGroup(entry) ? entry.mayAddWithoutAsking : false)
  const [pairwise, setPairwise] = useState(isArticleGroup(entry) ? entry.pairwise : false)
  const [decimals, setDecimals] = useState(isUnit(entry) ? entry.takesDecimals : false)
  const { refusal, refuse, clear, reloadLabel } = useRefusal('partsAdmin.saveError')
  const [submitting, setSubmitting] = useState(false)

  const markupValue = percentString(markup)
  const markupValid = markupValue === null || (Number(markupValue) >= 0 && Number(markupValue) <= 9999.99)
  // The submit says what is missing or wrong and sends nothing (ui-forms.md).
  const missing = useMissingFields({
    name: name.trim() === '' ? t('partsAdmin.missing.name') : undefined,
    markup: markupValid ? undefined : t('partsAdmin.entryDialog.markupInvalid'),
  })
  const given = Object.fromEntries(
    Object.entries(translations)
      .map(([language, text]) => [language, text.trim()])
      .filter(([, text]) => text !== ''),
  )

  const body = (): PartsEntryBody | null => {
    const full: PartsEntryBody = { name: name.trim(), nameTranslations: given }
    if (group) Object.assign(full, { markupPercent: markupValue, mayAddWithoutAsking: withoutAsking, pairwise })
    if (unit) full.takesDecimals = decimals
    if (!entry) return full
    const changed: PartsEntryBody = {}
    if (full.name !== entry.name) changed.name = full.name
    if (!sameTranslations(given, entry.nameTranslations)) changed.nameTranslations = given
    if (isArticleGroup(entry)) {
      const before = entry.markupPercent === null ? null : Number(entry.markupPercent).toFixed(2)
      if (markupValue !== before) changed.markupPercent = markupValue
      if (withoutAsking !== entry.mayAddWithoutAsking) changed.mayAddWithoutAsking = withoutAsking
      if (pairwise !== entry.pairwise) changed.pairwise = pairwise
    }
    if (isUnit(entry) && decimals !== entry.takesDecimals) changed.takesDecimals = decimals
    return Object.keys(changed).length === 0 ? null : changed
  }

  const submit = async () => {
    if (!missing.guard()) return
    setSubmitting(true)
    clear()
    try {
      await onSave(body())
    } catch (err) {
      refuse(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={title}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => void submit()}
    >
      <Stack gap="sm">
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        <TextInput
          {...hint(t('partsAdmin.entryDialog.name'), t('partsAdmin.entryDialog.nameHint'))}
          required
          maxLength={100}
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
          error={missing.error('name')}
          data-autofocus
        />
        {LANGUAGES.map((language) => (
          <TextInput
            key={language}
            label={t('partsAdmin.entryDialog.translation', { language: t(`partsAdmin.languages.${language}`) })}
            maxLength={100}
            value={translations[language] ?? ''}
            onChange={(event) => {
              const text = event.currentTarget.value
              setTranslations((current) => ({ ...current, [language]: text }))
            }}
          />
        ))}
        {group && (
          <>
            <NumberInput
              {...hint(t('partsAdmin.entryDialog.markup'), t('partsAdmin.entryDialog.markupHint'))}
              min={0}
              max={9999.99}
              decimalScale={2}
              allowNegative={false}
              suffix=" %"
              value={markup}
              onChange={setMarkup}
              error={markupValid ? undefined : t('partsAdmin.entryDialog.markupInvalid')}
            />
            <Checkbox
              {...hint(t('partsAdmin.entryDialog.withoutAsking'), t('partsAdmin.entryDialog.withoutAskingHint'), {
                descriptionId: withoutAskingHintId,
              })}
              checked={withoutAsking}
              onChange={(event) => setWithoutAsking(event.currentTarget.checked)}
            />
            <Checkbox
              {...hint(t('partsAdmin.entryDialog.pairwise'), t('partsAdmin.entryDialog.pairwiseHint'), {
                descriptionId: pairwiseHintId,
              })}
              checked={pairwise}
              onChange={(event) => setPairwise(event.currentTarget.checked)}
            />
          </>
        )}
        {unit && (
          <Checkbox
            {...hint(t('partsAdmin.entryDialog.takesDecimals'), t('partsAdmin.entryDialog.takesDecimalsHint'), {
              descriptionId: decimalsHintId,
            })}
            checked={decimals}
            onChange={(event) => setDecimals(event.currentTarget.checked)}
          />
        )}
      </Stack>
    </FormDialog>
  )
}
