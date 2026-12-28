import { Group } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge, EmptyFieldLabel } from '@nexotec/ui-kit'

// KAN-1649: what a contact's box or picker shows a user who may not write the contact — its value,
// no control. A field with the kit's `InlineEditField` says it itself (`disabled`).

/** A box, in words. */
export function YesNo({ value }: { value: boolean }) {
  const { t } = useTranslation()
  return <>{t(value ? 'common.yes' : 'common.no')}</>
}

/** A picker's chosen entries. */
export function ReadOnlyBadges({ labels }: { labels: string[] }) {
  const { t } = useTranslation()
  if (labels.length === 0) return <EmptyFieldLabel>{t('common.notSet')}</EmptyFieldLabel>
  return (
    <Group gap={4} justify="flex-end">
      {labels.map((label) => (
        <Badge key={label} tone="slate">
          {label}
        </Badge>
      ))}
    </Group>
  )
}
