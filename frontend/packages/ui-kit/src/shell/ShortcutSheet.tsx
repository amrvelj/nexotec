import { Kbd, Modal, Table } from "@mantine/core";
import { slate } from "../tokens";

/** One line of the sheet: the keys as the user presses them, and what they do. */
export interface ShortcutSheetRow {
  keys: string[];
  action: string;
}

export interface ShortcutSheetLabels {
  title: string;
  keyColumn: string;
  actionColumn: string;
  rows: ShortcutSheetRow[];
}

/**
 * § Keyboard (KAN-946): «Shortcuts are global across modules. A discoverability sheet opens
 * with `?`.» The rows are the app's (the kit ships no string), in the spec's order.
 */
export function ShortcutSheet({
  opened,
  onClose,
  labels,
}: {
  opened: boolean;
  onClose: () => void;
  labels: ShortcutSheetLabels;
}) {
  return (
    <Modal opened={opened} onClose={onClose} title={labels.title} size="lg">
      <Table verticalSpacing="xs">
        <Table.Thead>
          <Table.Tr>
            <Table.Th style={{ width: 180 }}>{labels.keyColumn}</Table.Th>
            <Table.Th>{labels.actionColumn}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {labels.rows.map((row) => (
            <Table.Tr key={row.keys.join("+") + row.action}>
              <Table.Td>
                {row.keys.map((key, index) => (
                  <span key={key}>
                    {index > 0 && <span style={{ color: slate[5] }}> </span>}
                    <Kbd>{key}</Kbd>
                  </span>
                ))}
              </Table.Td>
              <Table.Td>{row.action}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Modal>
  );
}
