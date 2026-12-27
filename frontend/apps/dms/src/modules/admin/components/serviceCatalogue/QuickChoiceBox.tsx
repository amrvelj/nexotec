import { useEffect, useRef } from 'react'
import { ActionIcon, Group, Paper, Text, Title } from '@mantine/core'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { purple, radius, slate } from '@nexotec/ui-kit'

type Control = 'forward' | 'back' | 'out'

/**
 * «Schnellwahl im Werkstattauftrag» above the Servicekatalog's table (KAN-1667, picture 7): the packages a
 * workshop order offers as buttons, in their order, four in a row. The arrows move a package one place, the
 * cross takes it out; the star in the table puts one in. A reader sees the list without any of them.
 */
export function QuickChoiceBox({
  packageIds,
  maximum,
  nameOf,
  onChange,
  held = false,
}: {
  packageIds: readonly string[]
  maximum: number
  nameOf: (packageId: string) => string
  /** Without it the list is only read. */
  onChange?: (packageIds: readonly string[]) => void
  /** The catalogue is being saved or read again: no change now. */
  held?: boolean
}) {
  const { t } = useTranslation()
  const list = useRef<HTMLOListElement>(null)
  // A moved entry is put elsewhere in the page, and one taken out is gone: both would lose the focus. The
  // keyboard goes on from the same arrow (the other one where the entry reached an end), or from the cross
  // of the entry that took the place.
  const focusNext = useRef<[entry: string, control: Control][]>([])
  useEffect(() => {
    const buttons = focusNext.current.map(([entry, control]) =>
      list.current?.querySelector<HTMLButtonElement>(`[data-entry="${entry}"] [data-control="${control}"]`),
    )
    focusNext.current = []
    buttons.find((button) => button && !button.disabled)?.focus()
  }, [packageIds])

  const move = (from: number, arrow: 'forward' | 'back') => {
    const to = arrow === 'forward' ? from - 1 : from + 1
    const next = [...packageIds]
    ;[next[from], next[to]] = [next[to], next[from]]
    focusNext.current = [[packageIds[from], arrow], [packageIds[from], arrow === 'forward' ? 'back' : 'forward']]
    onChange?.(next)
  }
  const takeOut = (index: number) => {
    const next = packageIds.filter((_, place) => place !== index)
    const neighbour = next[index] ?? next[index - 1]
    focusNext.current = neighbour ? [[neighbour, 'out']] : []
    onChange?.(next)
  }

  return (
    <Paper
      component="section"
      aria-label={t('serviceCatalogue.quickChoice.title')}
      p="md"
      style={{ border: `2px solid ${purple[6]}`, borderRadius: radius.lg }}
      data-testid="quick-choice-box"
    >
      <Group gap="xs" align="baseline">
        <Title order={2} fz="md">
          {t('serviceCatalogue.quickChoice.title')}
        </Title>
        <Text fz="sm" c="dimmed">
          {t('serviceCatalogue.quickChoice.count', { count: packageIds.length, maximum })}
        </Text>
      </Group>
      <Text fz="sm" mt={4} mb="sm" style={{ color: slate[6] }}>
        {t('serviceCatalogue.quickChoice.body')}
      </Text>
      {packageIds.length === 0 ? (
        <Text fz="sm" c="dimmed" px="md" py="sm" style={{ border: `1px dashed ${slate[3]}`, borderRadius: radius.lg }}>
          {[t('serviceCatalogue.quickChoice.empty'), onChange ? t('serviceCatalogue.quickChoice.emptyHint') : null].filter(Boolean).join(' ')}
        </Text>
      ) : (
        <ol
          ref={list}
          // Four in a row; fewer where a name would no longer fit beside its buttons.
          style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: 10, gridTemplateColumns: 'repeat(auto-fill, minmax(max(210px, calc((100% - 30px) / 4)), 1fr))' }}
          aria-label={t('serviceCatalogue.quickChoice.order')}
        >
          {packageIds.map((id, index) => {
            const name = nameOf(id)
            return (
              <Group
                key={id}
                component="li"
                gap={6}
                wrap="nowrap"
                pl="sm"
                pr={8}
                py={8}
                mih={58}
                style={{ border: `1px solid ${slate[3]}`, borderRadius: radius.lg }}
                data-entry={id}
              >
                <Text component="span" fz="xs" fw={700} c="dimmed">
                  {index + 1}
                </Text>
                <Text component="span" fz="sm" fw={600} lh={1.25} style={{ flex: '1 1 auto', minWidth: 0, overflowWrap: 'anywhere' }}>
                  {name}
                </Text>
                {onChange && (
                  <Group gap={2} wrap="nowrap" style={{ flexShrink: 0 }}>
                    <ActionIcon
                      variant="default"
                      size={26}
                      aria-label={t('serviceCatalogue.quickChoice.forward', { name })}
                      disabled={held || index === 0}
                      onClick={() => move(index, 'forward')}
                      data-control="forward"
                    >
                      <ChevronLeft size={15} aria-hidden="true" />
                    </ActionIcon>
                    <ActionIcon
                      variant="default"
                      size={26}
                      aria-label={t('serviceCatalogue.quickChoice.back', { name })}
                      disabled={held || index === packageIds.length - 1}
                      onClick={() => move(index, 'back')}
                      data-control="back"
                    >
                      <ChevronRight size={15} aria-hidden="true" />
                    </ActionIcon>
                    <ActionIcon
                      variant="subtle"
                      color="gray"
                      size={26}
                      aria-label={t('serviceCatalogue.quickChoice.takeOut', { name })}
                      disabled={held}
                      onClick={() => takeOut(index)}
                      data-control="out"
                    >
                      <X size={15} aria-hidden="true" />
                    </ActionIcon>
                  </Group>
                )}
              </Group>
            )
          })}
        </ol>
      )}
    </Paper>
  )
}
