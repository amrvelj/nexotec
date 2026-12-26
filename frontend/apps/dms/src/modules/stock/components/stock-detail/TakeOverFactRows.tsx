// KAN-1265 PR 12c (Anto, 25.12.2026, ruling dd; 26.12.2026, ruling ll): the take-over facts the booking recorded —
// «Anzahl Schlüssel», «Reifen dabei», «Zustand bei der Übernahme» — as rows of a bought car's «Einkauf» card,
// each changed in place on its own, as the page edits a car's facts (the kit's `InlineEditField`).
//
// A save sends only its own field to `PATCH …/take-over` (If-Match), which audits it as one «Verlauf» line; a
// value left as it stands is not sent. What the server refuses is said at the field first: keys outside 0–20 or
// left empty (they cannot be cleared), a condition above 2'000 characters. A blank condition clears it. A role
// that may not book the purchase (`stock_acquisition`, the endpoint's right) reads the rows without the pencil.
// Internal: never in present mode (ruling nn), which does not draw the Details tab.
import type { ReactNode } from 'react'
import { Select, Textarea, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { InlineEditField, KeyValueRow } from '@nexotec/ui-kit'
import { useInlineEditRefusal } from '../../../../hooks/useInlineEditRefusal'
import { isStaleVersion } from '../../../../utils/apiRefusal'
import { formatNumber } from '../../../../utils/format'
import type { StockItemRead, TakeOverTyres } from '../../../../api/types'
import { MAX_KEYS } from './usePurchaseTechnical'

/** The server's bound on «Zustand bei der Übernahme» (`StockItemTakeOverUpdate`). */
export const MAX_TAKE_OVER_CONDITION_LENGTH = 2000

const TYRES: TakeOverTyres[] = ['summer_mounted', 'summer_and_winter', 'winter_mounted']

export type TakeOverPatch = { keyCount?: number; tyres?: TakeOverTyres; takeOverCondition?: string | null }

/** An entry stopped on screen — its sentence is said at the field, nothing is sent. */
class TakeOverRefused extends Error {
  readonly text: string
  constructor(text: string) {
    super(text)
    this.text = text
  }
}

interface TakeOverFactsInput {
  item: StockItemRead
  /** Whether the user may change them (`stock_acquisition`) and the page passes a save. */
  canEdit: boolean
  onSave: (patch: TakeOverPatch) => Promise<void>
  onReload: () => void
}

/** «12» → 12; anything else, an empty entry included, is no count of keys. */
function keyCountOf(raw: string): number | null {
  const text = raw.trim()
  if (!/^\d+$/.test(text)) return null
  const count = Number(text)
  return count <= MAX_KEYS ? count : null
}

export function TakeOverFactRows({ item, canEdit, onSave, onReload }: TakeOverFactsInput): ReactNode {
  const { t } = useTranslation()
  const { describeError: describeRefusal, reloadLabel } = useInlineEditRefusal()
  const describeError = (err: unknown) => (err instanceof TakeOverRefused ? err.text : describeRefusal(err))
  const refuse = (text: string) => Promise.reject(new TakeOverRefused(text))
  const field = (label: string) => ({
    emptyLabel: t('common.notSet'),
    editLabel: t('common.editField', { field: label }),
    describeError,
    isConflict: isStaleVersion,
    onReload,
    reloadLabel,
    disabled: !canEdit,
  })

  const keysLabel = t('stockDetail.purchase.technical.keyCount')
  const tyresLabel = t('stockDetail.purchase.technical.tyres')
  const conditionLabel = t('stockDetail.purchase.takeOver.condition')
  const keyCount = item.keyCount ?? null
  const tyres = item.tyres ?? null
  const condition = item.takeOverCondition ?? null

  return (
    <>
      <KeyValueRow label={keysLabel}>
        <InlineEditField
          {...field(keysLabel)}
          value={keyCount != null ? formatNumber(keyCount) : ''}
          editValue={keyCount != null ? String(keyCount) : ''}
          isEmpty={keyCount == null}
          onSave={(raw) => {
            const count = keyCountOf(raw)
            if (count == null) return refuse(t('stockDetail.purchase.takeOver.keyCountInvalid', { max: MAX_KEYS }))
            return count === keyCount ? Promise.resolve() : onSave({ keyCount: count })
          }}
          renderEditor={({ value, onChange, autoFocus }) => (
            <TextInput
              size="xs"
              aria-label={keysLabel}
              value={value}
              onChange={(e) => onChange(e.currentTarget.value)}
              inputMode="numeric"
              autoComplete="off"
              autoFocus={autoFocus}
            />
          )}
        />
      </KeyValueRow>
      <KeyValueRow label={tyresLabel}>
        <InlineEditField
          {...field(tyresLabel)}
          value={tyres ? t(`stockDetail.tyres.${tyres}`) : ''}
          editValue={tyres ?? ''}
          isEmpty={tyres == null}
          onSave={(raw) => (raw === '' || raw === tyres ? Promise.resolve() : onSave({ tyres: raw as TakeOverTyres }))}
          renderEditor={({ value, onCommit, autoFocus }) => (
            <Select
              aria-label={tyresLabel}
              // The booking's three, as the purchase offers them; a set value is changed, not cleared.
              data={TYRES.map((value) => ({ value, label: t(`stockDetail.tyres.${value}`) }))}
              value={value || null}
              onChange={(next) => onCommit(next ?? '')}
              allowDeselect={false}
              autoFocus={autoFocus}
              size="xs"
              comboboxProps={{ withinPortal: true }}
            />
          )}
        />
      </KeyValueRow>
      <KeyValueRow label={conditionLabel}>
        {/* The condition keeps its lines. */}
        <div style={{ whiteSpace: 'pre-wrap' }} data-testid="take-over-condition">
          <InlineEditField
            {...field(conditionLabel)}
            value={condition ?? ''}
            isEmpty={!condition}
            onSave={(raw) => {
              const text = raw.trim()
              if (text.length > MAX_TAKE_OVER_CONDITION_LENGTH) {
                return refuse(t('stockDetail.purchase.takeOver.conditionTooLong', { max: MAX_TAKE_OVER_CONDITION_LENGTH }))
              }
              const next = text || null
              return next === condition ? Promise.resolve() : onSave({ takeOverCondition: next })
            }}
            renderEditor={({ value, onChange, autoFocus }) => (
              <Textarea
                size="xs"
                autosize
                minRows={2}
                maxRows={8}
                aria-label={conditionLabel}
                value={value}
                onChange={(e) => onChange(e.currentTarget.value)}
                autoFocus={autoFocus}
                // Enter is a new line here; ⌘↵ / Ctrl+↵ or leaving the field saves, Esc discards.
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) e.stopPropagation()
                }}
              />
            )}
          />
        </div>
      </KeyValueRow>
    </>
  )
}
