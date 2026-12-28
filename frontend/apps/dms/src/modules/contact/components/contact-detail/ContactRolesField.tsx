import { useState } from 'react'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { MultiSelect, Text } from '@mantine/core'
import type { ContactRole } from '../../../../api/types'
import { FormDialog, KeyValueRow } from '@nexotec/ui-kit'
import { useTranslation } from 'react-i18next'
import { translatedRoleOptions } from '../../contactOptions'
import { FieldRefusal } from './FieldRefusal'
import { ReadOnlyBadges } from './ReadOnlyValue'
import { useRefusableSave, type SaveField } from './useRefusableSave'

/**
 * KAN-464 — the roles the contact holds (Kunde, Lieferant), edited inline
 * (full replace). KAN-1280: the last one may be taken away too — a contact
 * may hold none. Taking the customer role away closes the customer's status and
 * advisor in the same save (the API's rule; a credit block refuses it,
 * `customer_role_credit_blocked`), so the user confirms it first.
 *
 * Q3 (Anto, 2026-11-14, A): a user who may not give the customer role
 * (`contact_customer_role`, e.g. inventory) sees it but cannot add or remove
 * it — the option and its pill are fixed; the supplier role stays theirs.
 */
export function ContactRolesField({
  label,
  value,
  onSaveField,
  isConflict,
  onReload,
  disabled = false,
}: {
  label: string
  value: ContactRole[]
  onSaveField: SaveField
  isConflict?: (err: unknown) => boolean
  onReload?: () => void
  /** The user may not write the contact: the roles alone (KAN-1649). */
  disabled?: boolean
}) {
  const { t } = useTranslation()
  const mayWriteCustomerRole = useCanWrite('contact_customer_role')
  const options = translatedRoleOptions(t).map((option) =>
    option.value === 'customer' && !mayWriteCustomerRole ? { ...option, disabled: true } : option,
  )
  const [pending, setPending] = useState<ContactRole[] | null>(null)
  // KAN-1699: a refused change keeps the picked roles beside the refusal, as the groups and tags do;
  // once saved, or on «Neu laden», the field shows the stored roles again.
  const { save, saving, refusal, clearRefusal, reloadLabel } = useRefusableSave(onSaveField, isConflict)
  const [refused, setRefused] = useState<ContactRole[] | null>(null)
  const saveRoles = async (next: ContactRole[]) => {
    setRefused(next)
    if (await save({ roles: next })) setRefused(null)
  }
  const reload = () => {
    clearRefusal()
    setRefused(null)
    onReload?.()
  }

  const confirm = async () => {
    if (!pending) return
    await saveRoles(pending)
    setPending(null)
  }

  if (disabled) {
    return (
      <KeyValueRow label={label}>
        <ReadOnlyBadges labels={options.filter((option) => value.includes(option.value as ContactRole)).map((option) => option.label)} />
      </KeyValueRow>
    )
  }

  return (
    <KeyValueRow label={label}>
      <MultiSelect
        size="xs"
        aria-label={label}
        data={options}
        value={refusal && refused ? refused : value}
        onChange={(raw) => {
          const next = raw as ContactRole[]
          // The customer role stays as it is for a user who may not give it.
          if (!mayWriteCustomerRole && value.includes('customer') !== next.includes('customer')) return
          if (value.includes('customer') && !next.includes('customer')) setPending(next)
          else void saveRoles(next)
        }}
        comboboxProps={{ withinPortal: true }}
      />
      <FieldRefusal refusal={refusal} onReload={onReload && reload} reloadLabel={reloadLabel} />
      <FormDialog
        opened={pending !== null}
        onClose={() => setPending(null)}
        title={t('contactDetail.overview.removeCustomerRole.title')}
        onSubmit={confirm}
        submitLabel={t('contactDetail.overview.removeCustomerRole.confirm')}
        cancelLabel={t('common.cancel')}
        submitting={saving}
        destructive
      >
        <Text fz="sm">{t('contactDetail.overview.removeCustomerRole.body')}</Text>
      </FormDialog>
    </KeyValueRow>
  )
}
