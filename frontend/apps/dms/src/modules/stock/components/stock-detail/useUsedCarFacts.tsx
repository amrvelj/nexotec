// KAN-1263 (Anto's rulings of 22.12.2026): the facts a used car is sold with — «Letzte MFK»,
// «Vorbesitzer», «Serviceheft lückenlos» — and the car's «Interne Bemerkung», shown on the car
// page and corrected in place. The first three exist only for an Occasion (condition `used`; Anto, 23.12.2026)
// (Occasion, Vorführwagen, Tageszulassung): a new car has had no MFK, no previous owner and no
// service book, so they are neither shown nor editable there. The remark is every car's.
//
// Edited as the page edits a stock item's own facts (the mileage, the prices): the kit's
// `InlineEditField`, saved through the stock PATCH with If-Match. What the server refuses is said
// at the field before anything is sent (a future MFK date, a count outside 0–99, a remark above
// 1'000 characters); an empty value is sent as null. A role that may not write the stock item
// (`stock_items`) reads the values without the pencil.
import type { ReactNode } from 'react'
import { Select, Textarea, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { InlineEditField, SpecValue, radius, slate, typography, type SpecGridItem } from '@nexotec/ui-kit'
import { useInlineEditRefusal } from '../../../../hooks/useInlineEditRefusal'
import { isStaleVersion } from '../../../../utils/apiRefusal'
import { formatDateOnly, formatNumber, todayLocalIsoDate } from '../../../../utils/format'
import type { StockItemRead } from '../../../../api/types'

/** The server's bounds (`app/inventory/schemas/stock_item.py`). */
export const MAX_PREVIOUS_OWNERS = 99
export const MAX_INTERNAL_NOTE_LENGTH = 1000

/** An entry stopped on screen — its sentence is said at the field, nothing is sent. */
class FactRefused extends Error {
  readonly text: string
  constructor(text: string) {
    super(text)
    this.text = text
  }
}

interface UsedCarFactsInput {
  item: StockItemRead
  locale: string
  /** Whether the user's role may write the stock item (`stock_items`). */
  canEdit: boolean
  onSaveField: (patch: Record<string, unknown>) => Promise<void>
  onReload: () => void
}

interface UsedCarFacts {
  /** The cells that join the Details tab's spec grid; none unless the car is an Occasion. */
  items: SpecGridItem[]
  /** «Interne Bemerkung», the section's own last block, for every car. */
  internalNote: ReactNode
}

export function useUsedCarFacts({ item, locale, canEdit, onSaveField, onReload }: UsedCarFactsInput): UsedCarFacts {
  const { t } = useTranslation()
  const { describeError: describeRefusal, reloadLabel } = useInlineEditRefusal()
  const describeError = (err: unknown) => (err instanceof FactRefused ? err.text : describeRefusal(err))
  const refuse = (text: string) => Promise.reject(new FactRefused(text))
  /** A value left as it stands is not written again. */
  const save = (field: string, next: unknown, current: unknown) =>
    next === current ? Promise.resolve() : onSaveField({ [field]: next })
  const field = (label: string) => ({
    emptyLabel: t('common.notSet'),
    editLabel: t('common.editField', { field: label }),
    describeError,
    isConflict: isStaleVersion,
    onReload,
    reloadLabel,
    disabled: !canEdit,
  })

  const lastMfk = t('stockDetail.usedCar.lastMfk')
  const previousOwners = t('stockDetail.usedCar.previousOwners')
  const serviceBook = t('stockDetail.usedCar.serviceBook')
  const internalNoteLabel = t('stockDetail.usedCar.internalNote')

  const lastMfkDate = item.lastMfkDate ?? null
  const previousOwnerCount = item.previousOwnerCount ?? null
  const serviceBookComplete = item.serviceBookComplete ?? null
  const note = item.internalNote ?? null

  const items: SpecGridItem[] =
    item.condition !== 'used'
      ? []
      : [
          {
            label: lastMfk,
            value: (
              <InlineEditField
                {...field(lastMfk)}
                value={lastMfkDate ? formatDateOnly(lastMfkDate, locale) : ''}
                editValue={lastMfkDate ?? ''}
                isEmpty={lastMfkDate == null}
                onSave={(raw) => {
                  // The server's rule, by the Swiss day: an inspection is recorded once it has happened.
                  if (raw && raw > todayLocalIsoDate()) return refuse(t('apiRefusal.reasons.last_mfk_date_in_future'))
                  return save('lastMfkDate', raw || null, lastMfkDate)
                }}
                renderEditor={({ value, onChange, onKeyDown, onBlur, autoFocus }) => (
                  <input
                    type="date"
                    aria-label={lastMfk}
                    value={value}
                    max={todayLocalIsoDate()}
                    autoFocus={autoFocus}
                    // Staged into the draft; Enter or leaving the field saves (the contact's date field).
                    onChange={(e) => onChange(e.currentTarget.value)}
                    onKeyDown={onKeyDown}
                    onBlur={onBlur}
                    style={{ font: 'inherit', border: `1px solid ${slate[3]}`, borderRadius: radius.sm, padding: '2px 6px' }}
                  />
                )}
              />
            ),
          },
          {
            label: previousOwners,
            value: (
              <InlineEditField
                {...field(previousOwners)}
                value={previousOwnerCount != null ? formatNumber(previousOwnerCount) : ''}
                editValue={previousOwnerCount != null ? String(previousOwnerCount) : ''}
                isEmpty={previousOwnerCount == null}
                onSave={(raw) => {
                  const text = raw.trim()
                  // Digits only, 0–99: the text stays as typed, never stripped.
                  if (text && !/^\d{1,2}$/.test(text)) return refuse(t('stockDetail.usedCar.previousOwnersInvalid'))
                  return save('previousOwnerCount', text ? Number(text) : null, previousOwnerCount)
                }}
                renderEditor={({ value, onChange, autoFocus }) => (
                  <TextInput
                    size="xs"
                    aria-label={previousOwners}
                    value={value}
                    onChange={(e) => onChange(e.currentTarget.value)}
                    inputMode="numeric"
                    autoComplete="off"
                    autoFocus={autoFocus}
                  />
                )}
              />
            ),
          },
          {
            label: serviceBook,
            value: (
              <InlineEditField
                {...field(serviceBook)}
                // Not known is its own answer: neither «Ja» nor «Nein».
                value={serviceBookComplete == null ? '' : t(serviceBookComplete ? 'common.yes' : 'common.no')}
                editValue={serviceBookComplete == null ? '' : serviceBookComplete ? 'yes' : 'no'}
                isEmpty={serviceBookComplete == null}
                onSave={(raw) => save('serviceBookComplete', raw === 'yes' ? true : raw === 'no' ? false : null, serviceBookComplete)}
                renderEditor={({ value, onCommit, autoFocus }) => (
                  <Select
                    aria-label={serviceBook}
                    data={[
                      { value: 'yes', label: t('common.yes') },
                      { value: 'no', label: t('common.no') },
                    ]}
                    value={value || null}
                    onChange={(next) => onCommit(next ?? '')}
                    autoFocus={autoFocus}
                    clearable
                    size="xs"
                    comboboxProps={{ withinPortal: true }}
                  />
                )}
              />
            ),
          },
        ]

  const internalNote = (
    <div data-testid="stock-detail-internal-note">
      <SpecValue
        label={internalNoteLabel}
        value={
          // The remark keeps its lines.
          <div style={{ whiteSpace: 'pre-wrap' }}>
            <InlineEditField
              {...field(internalNoteLabel)}
              value={note ?? ''}
              isEmpty={!note}
              onSave={(raw) => {
                const text = raw.trim()
                if (text.length > MAX_INTERNAL_NOTE_LENGTH) {
                  return refuse(t('stockDetail.usedCar.internalNoteTooLong', { max: MAX_INTERNAL_NOTE_LENGTH }))
                }
                return save('internalNote', text || null, note)
              }}
              renderEditor={({ value, onChange, autoFocus }) => (
                <Textarea
                  size="xs"
                  autosize
                  minRows={2}
                  maxRows={10}
                  aria-label={internalNoteLabel}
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
        }
      />
      {/* Marked as the page marks its internal figures (the hero's cost basis and margin). */}
      <div style={{ marginTop: 2, fontSize: typography.meta.size, color: slate[4] }}>{t('stockDetail.hero.price.internal')}</div>
    </div>
  )

  return { items, internalNote }
}
