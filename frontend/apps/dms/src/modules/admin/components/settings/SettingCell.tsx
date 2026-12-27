import { useState } from 'react'
import type { TFunction } from 'i18next'
import { ActionIcon, Button, Group, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core'
import { Pencil } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, ChfInput, FormDialog, InlineEditField, NumberInput, VISUALLY_HIDDEN, type EditorRenderProps } from '@nexotec/ui-kit'
import type { SettingDeclarationRead, SettingSlotRead, SettingValueBody } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'
import { LANGUAGE_ENDONYMS, LANGUAGE_ORDER } from '../../../../i18n/languageEndonyms'
import { apiRefusalText, isStaleVersion } from '../../../../shared/apiRefusal'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { entryText } from '../../../../shared/numberEntry'
import { useOptionalNumberEntry } from '../../../../shared/useOptionalNumberEntry'
import { formatNumber } from '../../../../shared/format'
import { allowedDivisors, declarationDivisorViolation, type NumberRule, type RuleViolation } from './numberRules'
import { SWITCH_OFF, SWITCH_ON, formatSettingValue, fromDraft, settingLabel, toDraft, type SettingKind } from './settingValue'

const CLEAR = '__clear__'

/** A value the screen refuses before the write, as the store would (KAN-808): its
 * sentence is already in the UI language. */
class SettingRuleRefusal extends Error {
  readonly text: string
  constructor(text: string) {
    super(text)
    this.text = text
  }
}

export interface SettingCellProps {
  declaration: SettingDeclarationRead
  /** This cell's own slot: the Betrieb's, or a location's. */
  slot: SettingSlotRead
  /** For a location's cell, the Betrieb's slot it inherits while it holds no value of its own. */
  inherited?: SettingSlotRead
  /** The location's name, for a location's cell. */
  locationName?: string
  canWrite: boolean
  /** Choices that need another setting not in force here (`choiceRequires`, KAN-806 check 49):
   * offered disabled, as the API would refuse them. */
  unavailableChoices?: readonly string[]
  /** The number rules in force in this column (`divides`, `multipleOf`; KAN-808): shown as
   * the field's hint, offered or checked before the write. */
  numberRule?: NumberRule
  /** KAN-842: the store's multiple rule for a write to this cell (null: a clear) —
   * `numberRules.multipleRuleViolation` bound to the column. */
  multipleViolation?: (proposed: number | null) => RuleViolation | null
  onSave: (value: SettingValueBody | null, version: number) => Promise<void>
  onReload: () => void
}

/**
 * KAN-805 — one value of the settings screen (the ticket's Design section):
 * «not set» is a state of its own, never an empty field, zero or «off»; a
 * location without a value of its own shows the Betrieb's value, marked as
 * inherited. The manager edits inline (a text, with its translations, in a
 * dialog); every other role reads.
 */
export function SettingCell({
  declaration,
  slot,
  inherited,
  locationName,
  canWrite,
  unavailableChoices = [],
  numberRule,
  multipleViolation,
  onSave,
  onReload,
}: SettingCellProps) {
  const { t, i18n } = useTranslation()
  const hint = useFieldHint()
  const refusal = useInlineEditRefusal('settings.saveError')
  const { reloadLabel } = refusal
  const describeError = (err: unknown) => (err instanceof SettingRuleRefusal ? err.text : refusal.describeError(err))
  const kind = declaration.kind as SettingKind
  const language = i18n.language
  const own = slot.isSet && slot.value ? formatSettingValue(t, language, declaration, slot.value) : null
  const isLocation = inherited !== undefined
  const label = settingLabel(t, declaration.key)

  // What an empty cell says: a location inherits the Betrieb's value (or its
  // «not set»); the Betrieb's own slot is «not set», with what that does.
  const betriebShown =
    inherited && inherited.isSet && inherited.value ? formatSettingValue(t, language, declaration, inherited.value) : null
  const emptyLabel = isLocation
    ? t('settings.inherited', { value: betriebShown ?? t('settings.notSet.label') })
    : t('settings.notSet.label')
  const notSetNote =
    !isLocation && !slot.isSet
      ? declaration.whenNotSet === 'acts_as' && declaration.actsAs
        ? t('settings.notSet.actsAs', { value: formatSettingValue(t, language, declaration, declaration.actsAs) })
        : declaration.whenNotSet === 'refuses'
          ? t('settings.notSet.refuses')
          : null
      : null
  const initialDraft = toDraft(declaration, slot.isSet ? slot.value : null)
  const ariaScope = locationName ?? t('settings.columns.dealership')
  const [clearing, setClearing] = useState(false)
  const [clearError, setClearError] = useState<{ text: string; stale: boolean } | null>(null)
  // A stored value that no longer fits reads as «not set»; the manager removes
  // it explicitly (an empty draft is never taken as a clear — it is also what a
  // click and blur leave behind).
  const clearStale = async () => {
    setClearing(true)
    setClearError(null)
    try {
      await onSave(null, slot.version)
    } catch (err) {
      setClearError({ text: describeError(err), stale: isStaleVersion(err) })
    } finally {
      setClearing(false)
    }
  }
  const stale = !slot.fitsDeclaration ? (
    <Group gap="xs">
      <Badge tone="warning">{t('settings.stale')}</Badge>
      {canWrite && (
        <Button variant="subtle" size="compact-xs" loading={clearing} onClick={() => void clearStale()}>
          {t('settings.staleClear')}
        </Button>
      )}
    </Group>
  ) : null

  // ADR-220 (Anto, 2026-11-25): «not set» is a badge of its own, never the
  // empty-field italic; an inherited value is readable, marked «vom Betrieb».
  const notSetBadge = <Badge tone="slate">{t('settings.notSet.label')}</Badge>
  const emptyDisplay = isLocation ? (
    <Group gap={6} wrap="nowrap">
      {betriebShown !== null ? (
        <Text span size="sm" c="dimmed">
          {betriebShown}
        </Text>
      ) : (
        notSetBadge
      )}
      <Badge tone="informational">{t('settings.inheritedMarker')}</Badge>
    </Group>
  ) : (
    notSetBadge
  )
  const display = own !== null ? <Text span size="sm">{own}</Text> : emptyDisplay

  // KAN-808: the number rules as the field's hint (an info icon, never a description line).
  const formatted = (value: number) => formatSettingValue(t, language, declaration, { number: String(value) })
  const ruleHint = numberRule ? numberRuleHint(t, declaration, numberRule) : null
  const violationText = (violation: RuleViolation, value: number) =>
    t(`settings.rule.refused.${violation.kind}`, {
      value: formatted(violation.value ?? value),
      // Another setting's number may have another unit: the bound reads as a number.
      bound: formatNumber(violation.bound.value),
      setting: violation.bound.key === null ? '' : settingLabel(t, violation.bound.key),
    })
  // The declaration's own divisor, then the store's multiple rule for exactly this write — a
  // clear included (KAN-842).
  const violationOf = (value: number | null): RuleViolation | null =>
    (value !== null && numberRule ? declarationDivisorViolation(numberRule, value) : null) ??
    (multipleViolation ? multipleViolation(value) : null)
  const checkRule = (body: SettingValueBody | null) => {
    if (kind !== 'number') return
    const value = body?.number == null ? null : Number(body.number)
    if (value !== null && !Number.isFinite(value)) return
    const violation = violationOf(value)
    if (violation) throw new SettingRuleRefusal(violationText(violation, value ?? 0))
  }
  const divisorOptions = allowedDivisors(declaration)?.map((value) => ({
    value: String(value),
    label: formatted(value),
    disabled: violationOf(value) !== null,
  }))

  let field: React.ReactNode
  if (!canWrite) {
    field = display
  } else if (kind === 'text') {
    field = (
      <Group gap={4} wrap="nowrap">
        {display}
        <TextSettingEditor
          slot={slot}
          title={`${label} · ${ariaScope}`}
          clearLabel={isLocation ? t('settings.clear.location') : t('settings.clear.dealership')}
          onSave={onSave}
        />
      </Group>
    )
  } else {
    field = (
      <InlineEditField
        value={own ?? ''}
        isEmpty={own === null}
        emptyLabel={emptyLabel}
        // KAN-1113: the value is a button named for the setting and the column it edits.
        editLabel={t('common.editField', { field: `${label} · ${ariaScope}` })}
        emptyDisplay={emptyDisplay}
        editValue={initialDraft}
        describeError={describeError}
        isConflict={isStaleVersion}
        onReload={onReload}
        reloadLabel={reloadLabel}
        renderEditor={editorFor(declaration, {
          t,
          placeholder: emptyLabel,
          ariaLabel: `${label} · ${ariaScope}`,
          clearLabel: isLocation ? t('settings.clear.location') : t('settings.clear.dealership'),
          unavailableChoices,
          divisorOptions,
          hintText: ruleHint,
        })}
        // A click and blur with nothing changed writes nothing. A clear is the
        // choice's explicit option (CLEAR) or an emptied number, never an
        // untouched empty draft. A number that breaks a rule in force here is
        // refused before the write, in the store's words (KAN-808).
        onSave={async (raw) => {
          if (raw === initialDraft) return
          const body = raw === CLEAR ? null : fromDraft(declaration, raw)
          checkRule(body)
          await onSave(body, slot.version)
        }}
      />
    )
  }
  if (ruleHint) {
    const hinted = hint(field, ruleHint)
    field = (
      <>
        {hinted.label}
        {hinted.description}
      </>
    )
  }

  return (
    <Stack gap={2} align="flex-start">
      {field}
      {stale}
      {clearError && (
        <Group gap={6} role="alert">
          <Text size="xs" c="red">
            {clearError.text}
          </Text>
          {/* As the inline field offers it: only a stale If-Match reloads (ui-forms.md). */}
          {clearError.stale && (
            <Button variant="subtle" size="compact-xs" onClick={onReload}>
              {reloadLabel}
            </Button>
          )}
        </Group>
      )}
      {notSetNote && (
        <Text size="xs" c="dimmed">
          {notSetNote}
        </Text>
      )}
    </Stack>
  )
}

function editorFor(
  declaration: SettingDeclarationRead,
  {
    t,
    placeholder,
    ariaLabel,
    clearLabel,
    unavailableChoices = [],
    divisorOptions,
    hintText,
  }: {
    t: (key: string) => string
    placeholder: string
    ariaLabel: string
    clearLabel: string
    unavailableChoices?: readonly string[]
    /** A `divides` number (KAN-808): only its divisors within the bounds are offered,
     * one breaking another rule here disabled. */
    divisorOptions?: { value: string; label: string; disabled: boolean }[]
    /** The rule hint, linked to the editor for assistive technology. */
    hintText?: string | null
  },
): ((editor: EditorRenderProps) => React.ReactNode) | undefined {
  const kind = declaration.kind as SettingKind
  const description = hintText ? <span style={VISUALLY_HIDDEN}>{hintText}</span> : undefined
  if (kind === 'switch' || kind === 'choice' || (kind === 'number' && divisorOptions)) {
    // A stored value reads as «20», an option as «20» — never «20.0».
    const optionValue = (value: string) => (kind === 'number' && value !== '' ? String(Number(value)) : value)
    const options = divisorOptions
      ? divisorOptions
      : kind === 'switch'
        ? [
            { value: SWITCH_ON, label: t('settings.value.on') },
            { value: SWITCH_OFF, label: t('settings.value.off') },
          ]
        : declaration.choices.map((code) => ({
            value: code,
            label: t(`settings.keys.${declaration.key}.options.${code}`),
            disabled: unavailableChoices.includes(code),
          }))
    return function ChoiceEditor({ value, onKeyDown, onBlur, onCommit }: EditorRenderProps) {
      return (
        <Select
          size="xs"
          aria-label={ariaLabel}
          description={description}
          placeholder={placeholder}
          data={[...options, { value: CLEAR, label: clearLabel }]}
          value={value === '' ? null : optionValue(value)}
          autoFocus
          defaultDropdownOpened
          allowDeselect={false}
          onKeyDown={onKeyDown}
          onBlur={onBlur}
          onChange={(next) => onCommit(next === null ? '' : next)}
        />
      )
    }
  }
  if (kind === 'number' || kind === 'amount') {
    return function FigureEditor(editor: EditorRenderProps) {
      return <SettingFigureEditor declaration={declaration} editor={editor} label={ariaLabel} placeholder={placeholder} description={description} />
    }
  }
  return undefined
}

/**
 * A number or an amount in its cell (KAN-1712). The draft holds the entry as typed, and one that is no
 * figure for this setting is refused here: a fraction of a whole number («0.5» was saved as 5), a lone
 * «-» or «.» (the input takes it out as it is left, and an emptied cell clears the setting). A figure
 * outside the setting's bounds stays as typed too, and the store says so.
 */
function SettingFigureEditor({
  declaration,
  editor,
  label: settingNumberLabel,
  placeholder,
  description,
}: {
  declaration: SettingDeclarationRead
  editor: EditorRenderProps
  label: string
  placeholder: string
  description?: React.ReactNode
}) {
  const { t } = useTranslation()
  const isAmount = declaration.kind === 'amount'
  const entry = useOptionalNumberEntry(editor.value, (next) => editor.onChange(entryText(next)), {
    whole: !isAmount && declaration.decimals === 0,
  }).field()
  const shared = {
    ...entry,
    size: 'xs',
    autoFocus: true,
    // A refused entry ends neither with Enter nor by leaving the cell: the editor stays open with it.
    onKeyDown: (event: React.KeyboardEvent<HTMLInputElement>) => {
      entry.onKeyDown(event)
      if (!event.isPropagationStopped()) editor.onKeyDown(event)
    },
    onBlur: (event: React.FocusEvent) => {
      if (entry.onBlur()) event.stopPropagation()
      else editor.onBlur()
    },
  } as const
  if (isAmount) return <ChfInput aria-label={settingNumberLabel} {...shared} />
  return (
    <NumberInput
      aria-label={settingNumberLabel}
      description={description}
      placeholder={placeholder}
      {...shared}
      decimalScale={declaration.decimals > 0 ? declaration.decimals : undefined}
      thousandSeparator="'"
      min={declaration.minimum !== null ? Number(declaration.minimum) : undefined}
      max={declaration.maximum !== null ? Number(declaration.maximum) : undefined}
      // Both: with a text for its value, as a draft is, Mantine moves the figure to the bound in the second.
      clampBehavior="none"
      trimLeadingZeroesOnBlur={false}
      rightSection={declaration.unit ? <Text size="xs">{t(`settings.units.${declaration.unit}`)}</Text> : undefined}
      rightSectionWidth={declaration.unit ? 'auto' : undefined}
    />
  )
}

/** The rules in force in a column, in one sentence each (KAN-808). */
function numberRuleHint(
  t: TFunction,
  declaration: SettingDeclarationRead,
  rule: NumberRule,
): string | null {
  const list = (values: number[]) => values.map((value) => formatNumber(value)).join(', ')
  const sentences: string[] = []
  const own = allowedDivisors(declaration)
  if (declaration.divides != null) {
    sentences.push(
      t('settings.rule.divides', {
        number: formatNumber(Number(declaration.divides)),
        values: own ? list(own) : '',
      }),
    )
  }
  if (rule.multipleOf.length > 0) {
    const key = rule.multipleOf[0].key ?? ''
    sentences.push(
      t('settings.rule.multipleOf', { setting: settingLabel(t, key), values: list(rule.multipleOf.map((b) => b.value)) }),
    )
  } else if (rule.multipleOfNotInForce) {
    sentences.push(t('settings.rule.multipleOfNotSet', { setting: settingLabel(t, rule.multipleOfNotInForce) }))
  }
  for (const key of new Set(rule.divides.filter((b) => b.key !== null).map((b) => b.key as string))) {
    const values = rule.divides.filter((b) => b.key === key).map((b) => b.value)
    sentences.push(t('settings.rule.dividesSetting', { setting: settingLabel(t, key), values: list(values) }))
  }
  return sentences.length > 0 ? sentences.join(' ') : null
}

/** A text setting: one name and an optional translation per language
 * (ruling 176) — several fields, so a dialog rather than an inline field. */
function TextSettingEditor({
  slot,
  title,
  clearLabel,
  onSave,
}: {
  slot: SettingSlotRead
  title: string
  clearLabel: string
  onSave: (value: SettingValueBody | null, version: number) => Promise<void>
}) {
  const { t } = useTranslation()
  const [opened, setOpened] = useState(false)
  const [name, setName] = useState('')
  const [translations, setTranslations] = useState<Record<string, string>>({})
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-847: the submit says the name is missing and sends nothing.
  const missing = useMissingFields({ name: name.trim() === '' ? t('settings.text.missing.name') : undefined })

  const open = () => {
    const current = slot.isSet ? slot.value?.text : null
    setName(current?.name ?? '')
    setTranslations({ ...(current?.translations ?? {}) })
    setError(null)
    missing.reset()
    setOpened(true)
  }
  const save = async (value: SettingValueBody | null) => {
    setSubmitting(true)
    setError(null)
    try {
      await onSave(value, slot.version)
      setOpened(false)
    } catch (err) {
      setError(apiRefusalText(t, err, 'settings.saveError'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <>
      <Tooltip label={t('settings.edit')} withArrow>
        <ActionIcon variant="subtle" size="sm" aria-label={`${t('settings.edit')}: ${title}`} onClick={open}>
          <Pencil size={14} />
        </ActionIcon>
      </Tooltip>
      <FormDialog
        opened={opened}
        onClose={() => setOpened(false)}
        title={title}
        submitLabel={t('common.save')}
        cancelLabel={t('common.cancel')}
        submitting={submitting}
        onSubmit={() => {
          if (!missing.guard()) return
          const given = Object.fromEntries(Object.entries(translations).filter(([, text]) => text.trim() !== ''))
          void save({ text: { name: name.trim(), translations: given } })
        }}
      >
        <Stack gap="sm">
          <TextInput
            label={t('settings.text.name')}
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
            error={missing.error('name')}
            required
          />
          <Text size="xs" c="dimmed">
            {t('settings.text.translationsNote')}
          </Text>
          {LANGUAGE_ORDER.map((language) => (
            <TextInput
              key={language}
              label={LANGUAGE_ENDONYMS[language]}
              value={translations[language] ?? ''}
              onChange={(e) => {
                const text = e.currentTarget.value
                setTranslations((current) => ({ ...current, [language]: text }))
              }}
            />
          ))}
          {slot.isSet && (
            <Group justify="flex-start">
              <Button variant="subtle" color="red" size="xs" px={0} disabled={submitting} onClick={() => void save(null)}>
                {clearLabel}
              </Button>
            </Group>
          )}
          {error && (
            <Text size="sm" c="red" role="alert">
              {error}
            </Text>
          )}
        </Stack>
      </FormDialog>
    </>
  )
}
