import { Button, Text } from '@mantine/core'
import { Star } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { purple } from '@nexotec/ui-kit'

/**
 * The Servicekatalog's column «Schnellwahl» (KAN-1667): «☆ Aufnehmen» puts the package at the end of the
 * list, «★ Platz 3» takes it out. An inactive package, or one outside a full list, has no pill; neither has
 * a reader, who sees the place.
 */
export function QuickChoiceCell({
  name,
  isActive,
  packageId,
  packageIds,
  maximum,
  onChange,
  held = false,
}: {
  name: string
  isActive: boolean
  packageId: string
  packageIds: readonly string[]
  maximum: number
  /** Without it the column is only read. */
  onChange?: (packageIds: readonly string[]) => void
  /** The catalogue is being saved or read again: no change now. */
  held?: boolean
}) {
  const { t } = useTranslation()
  const place = packageIds.indexOf(packageId) + 1
  const plain = (text: string) => (
    <Text fz="xs" c="dimmed">
      {text}
    </Text>
  )
  if (!isActive) return plain(t('serviceCatalogue.quickChoice.inactive'))
  if (!onChange) return place > 0 ? <Text fz="sm">{t('serviceCatalogue.quickChoice.place', { place })}</Text> : plain('–')
  if (place > 0) {
    return (
      <Button
        size="compact-xs"
        radius="xl"
        variant="default"
        aria-pressed
        aria-label={t('serviceCatalogue.quickChoice.takeOut', { name })}
        disabled={held}
        leftSection={<Star size={13} fill="currentColor" aria-hidden="true" />}
        onClick={() => onChange(packageIds.filter((id) => id !== packageId))}
        style={{ borderColor: purple[6], backgroundColor: purple[0], color: purple[9] }}
      >
        {t('serviceCatalogue.quickChoice.place', { place })}
      </Button>
    )
  }
  if (packageIds.length >= maximum) return plain(t('serviceCatalogue.quickChoice.full', { maximum }))
  return (
    <Button
      size="compact-xs"
      radius="xl"
      variant="default"
      aria-pressed={false}
      aria-label={t('serviceCatalogue.quickChoice.takeIn', { name })}
      disabled={held}
      leftSection={<Star size={13} aria-hidden="true" />}
      onClick={() => onChange([...packageIds, packageId])}
    >
      {t('serviceCatalogue.quickChoice.add')}
    </Button>
  )
}
