import { useRef, useState, type ReactNode } from 'react'
import { Alert, Card, Group, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { BusyButton, focusRefusedEntry } from '@nexotec/ui-kit'
import { useTypedEntries } from '../../../../shared/typedEntries'

export interface SectionCardProps {
  title: string
  icon: ReactNode
  /** The section's `<h3>` id, so a test and a screen reader find the section by name. */
  children: ReactNode
  /** Omitted for a section that saves through its own dialogs (banking). */
  onSave?: () => void
  dirty?: boolean
  saving?: boolean
  /** A changed form the section will not send yet (an invalid or missing value); Save says
   * `saveBlockedReason` (or the field says it) and sends nothing. Never disables the button. */
  saveBlocked?: boolean
  saveBlockedReason?: string | null
  error?: string | null
  onDismissError?: () => void
  saved?: boolean
}

/**
 * One section of the Betrieb's own screens (KAN-203): a card with its own Save,
 * its refusal said in the UI language beneath the fields, never a modal.
 * KAN-868 (UI/UX Specification, Forms; Anto, 29.11.2026): Save is held only
 * while its request is in flight, and keeps the focus then (KAN-1655) — with
 * nothing changed it says «Keine Änderungen» and sends nothing; a blocked one
 * says why and sends nothing.
 */
export function SectionCard({
  title,
  icon,
  children,
  onSave,
  dirty = false,
  saving = false,
  saveBlocked = false,
  saveBlockedReason = null,
  error = null,
  onDismissError,
  saved = false,
}: SectionCardProps) {
  const { t } = useTranslation()
  const [noChanges, setNoChanges] = useState(false)
  const cardRef = useRef<HTMLDivElement>(null)
  useTypedEntries(dirty)
  const save = () => {
    // KAN-1045: a date the field could not read is no change, and not the value from before either.
    if (focusRefusedEntry(cardRef.current)) return
    if (!dirty) {
      setNoChanges(true)
      return
    }
    setNoChanges(false)
    if (saveBlocked) return
    onSave?.()
  }
  return (
    <Card ref={cardRef} withBorder radius="md" padding="lg" component="section" aria-label={title}>
      <Group gap="sm" mb="md">
        {icon}
        <Text component="h3" fw={600} fz="lg" m={0}>
          {title}
        </Text>
      </Group>
      {children}
      {error && (
        <Alert color="red" role="alert" mt="md" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={onDismissError}>
          {error}
        </Alert>
      )}
      {onSave && (
        <Group justify="flex-end" mt="md" gap="sm">
          {noChanges && !dirty && (
            <Text c="dimmed" fz="sm" role="status">
              {t('common.noChanges')}
            </Text>
          )}
          {saved && !dirty && !noChanges && (
            <Text c="dimmed" fz="sm" role="status">
              {t('business.saved')}
            </Text>
          )}
          {saveBlockedReason && dirty && (
            <Text c="dimmed" fz="sm">
              {saveBlockedReason}
            </Text>
          )}
          <BusyButton onClick={save} busy={saving}>
            {t('common.save')}
          </BusyButton>
        </Group>
      )}
    </Card>
  )
}
