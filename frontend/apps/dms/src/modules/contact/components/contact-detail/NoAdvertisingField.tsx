import { useState } from 'react'
import { Checkbox, Stack, Text } from '@mantine/core'
import { KeyValueRow } from '@nexotec/ui-kit'
import { useTranslation } from 'react-i18next'
import type { ContactRead, ContactUpdateInput } from '../../../../api/types'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'
import { formatDate } from '../../../../shared/format'
import { YesNo } from './ReadOnlyValue'

/**
 * KAN-1683 — «Keine Werbung»: the person objected to advertising. Set and
 * removed by hand; the day and who set it are the server's and shown here,
 * never entered. A colleague of a sister Betrieb the group may not name
 * (ADR-093) reads as an unknown user. A refused save says so under the box:
 * an objection must not look recorded when it is not.
 */
export function NoAdvertisingField({
  contact,
  locale,
  onSaveField,
  disabled = false,
}: {
  contact: Pick<ContactRead, 'noAdvertising' | 'noAdvertisingAt' | 'noAdvertisingByLabel'>
  locale: string
  onSaveField: (patch: Partial<ContactUpdateInput>) => Promise<unknown> | void
  /** The user may not write the contact: the answer, its day and who set it (KAN-1649). */
  disabled?: boolean
}) {
  const { t } = useTranslation()
  const { describeError } = useInlineEditRefusal()
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)
  const label = t('contactDetail.overview.fields.noAdvertising')

  const save = async (noAdvertising: boolean) => {
    setSaving(true)
    setRefusal(null)
    try {
      await onSaveField({ noAdvertising })
    } catch (err) {
      setRefusal(describeError(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <KeyValueRow label={label}>
      <Stack gap={2} align="flex-end">
        {disabled ? (
          <YesNo value={contact.noAdvertising} />
        ) : (
          <Checkbox
            aria-label={label}
            checked={contact.noAdvertising}
            disabled={saving}
            onChange={(e) => void save(e.currentTarget.checked)}
            styles={{ root: { display: 'inline-flex' } }}
          />
        )}
        {contact.noAdvertisingAt && (
          <Text fz="xs" c="dimmed">
            {t('contactDetail.overview.noAdvertisingSet', {
              date: formatDate(contact.noAdvertisingAt, locale),
              name: contact.noAdvertisingByLabel ?? t('contactDetail.history.unknownUser'),
            })}
          </Text>
        )}
        {refusal && (
          <Text fz="xs" c="red" role="alert">
            {refusal}
          </Text>
        )}
      </Stack>
    </KeyValueRow>
  )
}
