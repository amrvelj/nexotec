import type { ReactNode } from 'react'
import { Alert, Button, Group, Paper, Skeleton, Stack, Table, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'

/** «Bearbeiten» or «Löschen» of one row: `label` on the button, `named` for a screen reader. */
export interface RowButton {
  label: string
  named: string
  onClick: () => void
}

/** The two buttons every row of such a list ends with. */
export function RowButtons({ edit, remove }: { edit: RowButton; remove: RowButton }) {
  return (
    <>
      <Button size="compact-xs" variant="default" aria-label={edit.named} onClick={edit.onClick}>
        {edit.label}
      </Button>
      <Button size="compact-xs" variant="subtle" color="red" aria-label={remove.named} onClick={remove.onClick}>
        {remove.label}
      </Button>
    </>
  )
}

/**
 * The frame of a Betrieb's own list in Verwaltung: the heading with its note and «hinzufügen», what went
 * wrong, the empty text, and the table whose rows end with their buttons. The parts lists (KAN-963) and the
 * deductions for valuations (KAN-1435) render through it, so that such a list is edited one way everywhere.
 * What a row holds, and the dialogs, belong to the list.
 */
export function OwnListSection<Row extends { id: string }>({
  title,
  headingOrder = 4,
  notes,
  addLabel,
  onAdd,
  loadError,
  actionError,
  onDismissActionError,
  loading,
  rows,
  emptyText,
  columns,
  actionsLabel,
  cells,
  actions,
  children,
}: {
  title: string
  headingOrder?: 4 | 5
  /** The lines under the heading. */
  notes: (string | null)[]
  addLabel: string
  /** Absent for who may not write, and while the list is not read. */
  onAdd?: () => void
  loadError: string | null
  actionError: string | null
  onDismissActionError: () => void
  loading: boolean
  /** Undefined until the list is read. */
  rows: Row[] | undefined
  emptyText: string
  columns: string[]
  actionsLabel: string
  /** The row's cells, one per column. */
  cells: (row: Row, index: number) => ReactNode[]
  /** The row's buttons; absent for who may not write. */
  actions?: (row: Row, index: number) => ReactNode
  /** The list's dialogs. */
  children?: ReactNode
}) {
  const { t } = useTranslation()
  return (
    <Stack gap="xs" component="section" aria-label={title}>
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <div>
          <Title order={headingOrder}>{title}</Title>
          {notes.map(
            (note) =>
              note && (
                <Text key={note} c="dimmed" fz="sm">
                  {note}
                </Text>
              ),
          )}
        </div>
        {onAdd && (
          <Button size="xs" style={{ flexShrink: 0 }} onClick={onAdd}>
            {addLabel}
          </Button>
        )}
      </Group>
      {loadError !== null && (
        <Alert color="red" role="alert">
          {loadError}
        </Alert>
      )}
      {actionError !== null && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={onDismissActionError}>
          {actionError}
        </Alert>
      )}
      {loading && <Skeleton height={80} radius="md" />}
      {rows?.length === 0 && (
        <Text c="dimmed" fz="sm">
          {emptyText}
        </Text>
      )}
      {rows && rows.length > 0 && (
        <Paper withBorder radius="md">
          <Table aria-label={title} verticalSpacing="xs">
            <Table.Thead>
              <Table.Tr>
                {columns.map((column) => (
                  <Table.Th key={column}>{column}</Table.Th>
                ))}
                <Table.Th aria-label={actionsLabel} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((row, index) => (
                <Table.Tr key={row.id}>
                  {cells(row, index).map((cell, place) => (
                    <Table.Td key={columns[place]}>{cell}</Table.Td>
                  ))}
                  <Table.Td>
                    {actions && (
                      <Group gap="xs" justify="flex-end" wrap="nowrap">
                        {actions(row, index)}
                      </Group>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Paper>
      )}
      {children}
    </Stack>
  )
}
