import { Button, Group, Modal } from "@mantine/core";

export interface DiscardQuestionProps {
  opened: boolean;
  /** e.g. «Eingaben verwerfen?» — the caller's words; the kit ships no string of its own. */
  title: string;
  /** e.g. «Verwerfen»: leaves, and what was typed is lost. */
  discardLabel: string;
  /** e.g. «Weiter bearbeiten»: stays, nothing is lost. */
  keepLabel: string;
  onDiscard: () => void;
  onKeep: () => void;
}

/**
 * KAN-1286 (ADR-401; Anto, 21.12.2026) — the one question a process asks before its way out discards what was
 * typed: «Eingaben verwerfen?» · «Verwerfen» / «Weiter bearbeiten». Asked only when something was
 * typed; the caller decides that. Staying is the safe answer, so it takes the focus and Escape or a
 * click outside keeps the user where they were. Neither button is filled: the question is not the
 * process's act.
 */
export function DiscardQuestion({
  opened,
  title,
  discardLabel,
  keepLabel,
  onDiscard,
  onKeep,
}: DiscardQuestionProps) {
  return (
    <Modal
      opened={opened}
      onClose={onKeep}
      title={title}
      centered
      withCloseButton={false}
      size="sm"
    >
      <Group justify="flex-end" gap="sm">
        <Button variant="light" color="red" onClick={onDiscard}>
          {discardLabel}
        </Button>
        <Button variant="outline" onClick={onKeep} data-autofocus>
          {keepLabel}
        </Button>
      </Group>
    </Modal>
  );
}
