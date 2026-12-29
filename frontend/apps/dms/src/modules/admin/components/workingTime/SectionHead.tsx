import type { ReactNode } from 'react'
import { Group, Text } from '@mantine/core'

/** The line above each list (Z.08): which list, what it is for, its «hinzufügen». */
export function SectionHead({ switcher, text, action }: { switcher: ReactNode; text: string; action: ReactNode }) {
  return (
    <Group gap="md" wrap="wrap">
      {switcher}
      <Text c="dimmed" fz="sm" flex="1 1 260px">
        {text}
      </Text>
      {action}
    </Group>
  )
}
