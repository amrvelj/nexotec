import type { ReactNode } from 'react'
import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { RepeatableRowGroup } from '@nexotec/ui-kit'
import { translatedConsentScopeOptions, translatedConsentSourceOptions } from '../../contactOptions'
import { contactPointRowLabels } from './contactPointRowLabels'
import { refusalText } from '../../../../shared/fieldRefusal'

export interface ContactPointRow<TType extends string> {
  id: string
  type: TType
  value: string
  label?: string | null
  isPrimary: boolean
  validTo?: string | null
  doNotUse?: boolean
  doNotUseReason?: string | null
  consentGranted: boolean
  consentScope?: string | null
  consentSource?: string | null
  consentTimestamp?: string | null
}

/** The PATCH shape a caller's `onUpdate` receives — every ADR-067 field,
 * not just `type`/`value`/`isPrimary` (matches ContactPhoneUpdate/
 * ContactEmailUpdate in app/contact/schemas/contact.py). */
export interface ContactPointUpdatePatch<TType extends string> {
  type?: TType
  value?: string
  label?: string | null
  isPrimary?: boolean
  validTo?: string | null
  doNotUse?: boolean
  doNotUseReason?: string | null
  consentGranted?: boolean
  consentScope?: string | null
  consentSource?: string | null
}

interface ContactPointsEditorProps<TType extends string> {
  label: string
  addLabel: string
  typeOptions: { value: TType; label: string }[]
  rows: ContactPointRow<TType>[]
  newRowType: TType
  /** The user may not write the contact: the rows as text (KAN-1649). */
  readOnly?: boolean
  /** The value column's name — its header and the editor's accessible name (KAN-460). */
  valueLabel: string
  renderValueEditor: (value: string, onChange: (v: string) => void, autoFocus: boolean, accessibleName: string) => ReactNode
  /** Passed to RepeatableRowGroup: below it the row wraps (KAN-267). */
  valueEditorMinWidth?: number
  onCreate: (row: { type: TType; value: string }) => Promise<void>
  onUpdate: (id: string, patch: ContactPointUpdatePatch<TType>) => Promise<void>
  onDelete: (id: string) => Promise<void>
}

/**
 * FR-07: add/edit/delete phone numbers and email addresses independently
 * of the main record. WP-6c: this is now a thin, app-specific wrapper
 * (the section heading, the translated labels, the ApiError unwrapping)
 * around ui-kit's `RepeatableRowGroup` — the full ADR-067 contract (the
 * primary star, close-not-delete, consent-on-the-row, former-rows-behind-
 * a-toggle) lives there, once, shared with whatever module builds its own
 * repeatable field next.
 */
export function ContactPointsEditor<TType extends string>({
  label,
  valueLabel,
  addLabel,
  typeOptions,
  rows,
  newRowType,
  readOnly,
  renderValueEditor,
  valueEditorMinWidth,
  onCreate,
  onUpdate,
  onDelete,
}: ContactPointsEditorProps<TType>) {
  const { t } = useTranslation()

  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>
        {label}
      </Text>
      <RepeatableRowGroup
        mode="detail"
        readOnly={readOnly}
        label={label}
        valueLabel={valueLabel}
        addLabel={addLabel}
        formerLabel={t('contactDetail.contactPoints.former')}
        typeOptions={typeOptions}
        defaultType={newRowType}
        rows={rows}
        renderValueEditor={renderValueEditor}
        valueEditorMinWidth={valueEditorMinWidth}
        onCreate={(draft) => onCreate({ type: draft.type as TType, value: draft.value })}
        onUpdate={(id, patch) => onUpdate(id, { ...patch, type: patch.type as TType | undefined })}
        onDelete={onDelete}
        consentScopeOptions={translatedConsentScopeOptions(t)}
        consentSourceOptions={translatedConsentSourceOptions(t)}
        // KAN-951: a refused value says the field and the format it expects.
        describeError={(err) => refusalText(t, err, 'contactDetail.errors.somethingWentWrong')}
        labels={contactPointRowLabels(t)}
      />
    </Stack>
  )
}
