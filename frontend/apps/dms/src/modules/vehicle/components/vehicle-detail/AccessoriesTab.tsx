import { useEffect, useRef, useState } from 'react'
import { ActionIcon, Alert, Button, Group, Loader, Stack, Table, TextInput } from '@mantine/core'
import { Plus, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly, todayLocalIsoDate } from '../../../../shared/format'
import type { VehicleAccessoryRead } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { useMissingFields } from '../../../../shared/useMissingFields'

interface AccessoriesTabProps {
  accessories: VehicleAccessoryRead[]
  loading: boolean
  /** Both absent for a role that may not write the vehicle: the list alone (KAN-1649). */
  onAdd?: (accessoryType: string, description: string, validFrom: string) => Promise<void>
  onRemove?: (accessoryId: string) => Promise<void>
  /** KAN-468 — the header's «record …» action asks for the form: the first
   * input takes the focus, then the request is handed back. */
  focusRequested?: boolean
  onFocusHandled?: () => void
}

/** FR-V-13: append-only — removing sets validTo, the row is never
 * deleted, and stays visible (struck through) rather than disappearing.
 */
export function AccessoriesTab({
  accessories,
  loading,
  onAdd,
  onRemove,
  focusRequested = false,
  onFocusHandled,
}: AccessoriesTabProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [type, setType] = useState('')
  const typeInput = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (!focusRequested) return
    typeInput.current?.focus()
    onFocusHandled?.()
  }, [focusRequested, onFocusHandled])
  const [description, setDescription] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-868: «Hinzufügen» without a type says so beside the field and sends nothing.
  const missing = useMissingFields({ type: type ? undefined : t('vehicleDetail.accessories.missing.type') })

  // KAN-269 (ADR-035): a failed add or remove says so; a failed add keeps
  // what was typed, so the retry — under the same Idempotency-Key — is one
  // click away.
  const submit = async () => {
    if (!onAdd || !missing.guard()) return
    setSubmitting(true)
    setError(null)
    try {
      await onAdd(type, description, todayLocalIsoDate())
      setType('')
      setDescription('')
      missing.reset()
    } catch (err) {
      setError(apiRefusalText(t, err, 'vehicleDetail.accessories.saveError'))
    } finally {
      setSubmitting(false)
    }
  }

  const remove = async (accessoryId: string) => {
    if (!onRemove) return
    setError(null)
    try {
      await onRemove(accessoryId)
    } catch (err) {
      setError(apiRefusalText(t, err, 'vehicleDetail.accessories.removeError'))
    }
  }

  return (
    <Stack gap="md">
      {onAdd && (
        <Group align="flex-end">
          <TextInput ref={typeInput} label={t('vehicleDetail.accessories.type')} value={type} onChange={(e) => setType(e.currentTarget.value)} error={missing.error('type')} />
          <TextInput label={t('vehicleDetail.accessories.description')} value={description} onChange={(e) => setDescription(e.currentTarget.value)} />
          <Button leftSection={<Plus size={14} />} onClick={() => void submit()} loading={submitting}>
            {t('vehicleDetail.accessories.add')}
          </Button>
        </Group>
      )}

      {error && (
        <Alert color="red" role="alert">
          {error}
        </Alert>
      )}

      {loading ? (
        <Loader size="sm" />
      ) : (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('vehicleDetail.accessories.type')}</Table.Th>
              <Table.Th>{t('vehicleDetail.accessories.description')}</Table.Th>
              <Table.Th>{t('vehicleDetail.accessories.validFrom')}</Table.Th>
              <Table.Th>{t('vehicleDetail.accessories.validTo')}</Table.Th>
              <Table.Th></Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {accessories.length === 0 && (
              <Table.Tr>
                <Table.Td colSpan={5} style={{ fontStyle: 'italic', color: 'var(--mantine-color-gray-5)' }}>
                  {t('vehicleDetail.accessories.none')}
                </Table.Td>
              </Table.Tr>
            )}
            {accessories.map((a) => {
              const closed = a.validTo !== null
              return (
                <Table.Tr key={a.id} style={closed ? { opacity: 0.5, textDecoration: 'line-through' } : undefined}>
                  <Table.Td>{a.accessoryType}</Table.Td>
                  <Table.Td>{a.description ?? ''}</Table.Td>
                  <Table.Td>{formatDateOnly(a.validFrom, locale)}</Table.Td>
                  <Table.Td>{a.validTo ? formatDateOnly(a.validTo, locale) : ''}</Table.Td>
                  <Table.Td>
                    {onRemove && !closed && (
                      <ActionIcon variant="subtle" color="red" size="sm" onClick={() => void remove(a.id)} aria-label={t('vehicleDetail.accessories.remove')}>
                        <X size={14} />
                      </ActionIcon>
                    )}
                  </Table.Td>
                </Table.Tr>
              )
            })}
          </Table.Tbody>
        </Table>
      )}
    </Stack>
  )
}
